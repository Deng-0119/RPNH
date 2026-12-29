"""Run at most one explicitly selected, immutable AgentTask schedule slot."""
import argparse
from bisect import bisect_right
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
import tomllib

from cpn.llm_adapters import load_llm_execution_selection

from .agent_tasks import AgentStage, AgentTaskSpec
from .independent_agent_profile import IndependentAgentProfile
from .main_session import MainSession
from .session_access import MainSessionOwnerLease, inspect_main_session_root
from .task_control import (
    TaskControl, _read_task_document, inspect_task_inventory, owner_socket_path,
)


def second(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        raise ValueError("Use an exact UTC slot: YYYY-MM-DDTHH:MM:SSZ")
    return int(datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc).timestamp())


@dataclass(frozen=True, slots=True)
class Schedule:
    name: str
    slots: tuple[int, ...]
    grace: int

    @classmethod
    def from_document(cls, raw):
        if (not isinstance(raw, dict)
                or set(raw) != {"name", "transition", "slots", "grace_seconds"}
                or raw["transition"] != "agent_task"):
            raise ValueError("select the agent_task transition in the finite schedule")
        name, slots, grace = raw["name"], raw["slots"], raw["grace_seconds"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,48}", name):
            raise ValueError("invalid schedule name")
        if not isinstance(slots, list) or not 1 <= len(slots) <= 64:
            raise ValueError("declare 1–64 UTC slots")
        times = tuple(second(slot) for slot in slots)
        if times[0] < 0 or times != tuple(sorted(set(times))):
            raise ValueError("UTC slots must be strictly increasing, not before Unix epoch")
        if type(grace) is not int or not 0 <= grace <= 3600:
            raise ValueError("grace_seconds must be 0–3600")
        return cls(name, times, grace)

    def due(self, now):
        i = bisect_right(self.slots, now) - 1
        return self.slots[i] if i >= 0 and now - self.slots[i] <= self.grace else None

    def eligible(self, slot, now):
        """Validate the chosen slot, not a newer slot from the same plan."""
        return slot in self.slots and slot <= now <= slot + self.grace


@dataclass(frozen=True, slots=True)
class ScheduledRole:
    name: str
    stage: AgentStage

    @classmethod
    def load(cls, path):
        with path.open("rb") as stream:
            raw = tomllib.load(stream)
        if (set(raw) != {"name", "instruction", "managed_tools"}
                or not isinstance(raw["name"], str)
                or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", raw["name"])
                or raw["managed_tools"] != []
                or not isinstance(raw["instruction"], str)
                or not raw["instruction"].strip()):
            raise ValueError("scheduled role needs name, instruction and managed_tools = []")
        return cls(raw["name"], AgentStage("worker", raw["instruction"]))


ORDINARY_SELECTED_PROFILE = "ordinary-selected-profile-v1"


@dataclass(frozen=True, slots=True)
class SelectedOrdinaryRole:
    name: str
    profile_path: Path

    def load(self):
        # The manifest selects one canonical member, not whatever a later
        # symlink might name. Reading the role/Skill is deferred until use.
        if self.profile_path.resolve(strict=True) != self.profile_path:
            raise ValueError("selected AgentTask profile path changed before use")
        return IndependentAgentProfile.load(self.profile_path, expected_name=self.name)


def read_plan(path):
    with path.open("rb") as stream:
        plan = tomllib.load(stream)
    if set(plan) != {"schedule", "agent"} or not isinstance(plan["agent"], dict):
        raise ValueError("plan needs [schedule] and [agent]")
    schedule = Schedule.from_document(plan["schedule"])
    agent = plan["agent"]
    fields = {"profile", "name", "prompt"}
    selected = set(agent) == fields | {"capability_contract"}
    if set(agent) != fields and (
            not selected or agent["capability_contract"] != ORDINARY_SELECTED_PROFILE):
        raise ValueError("select a named AgentTask profile and prompt")
    if not isinstance(agent["profile"], str) or not isinstance(agent["prompt"], str) or not agent["prompt"].strip():
        raise ValueError("plan needs a profile path and nonempty prompt")
    relative = Path(agent["profile"])
    profile_path = (path.parent / relative).resolve(strict=True)
    if relative.is_absolute() or not profile_path.is_relative_to(path.parent):
        raise ValueError("profile must stay inside the manifest directory")
    if selected:
        name = agent["name"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name):
            raise ValueError("profile name must be a lowercase identifier")
        return schedule, SelectedOrdinaryRole(name, profile_path), agent["prompt"]
    profile = ScheduledRole.load(profile_path)
    if profile.name != agent["name"]:
        raise ValueError("Agent name does not match selected profile")
    return schedule, profile, agent["prompt"]


def wait_for_slot(schedule, explicit, budget):
    now = time.time()
    if explicit is not None:
        slot = second(explicit)
        if slot not in schedule.slots:
            raise ValueError("--slot must be in this plan")
    elif budget:
        i = bisect_right(schedule.slots, int(now))
        if i == len(schedule.slots):
            return None
        slot = schedule.slots[i]
    else:
        raise ValueError("external timer needs --slot, or arm once with --wait-seconds")
    if slot - now > budget:
        return None
    deadline = time.monotonic() + budget
    while slot > time.time():
        if (left := deadline - time.monotonic()) <= 0:
            return None
        time.sleep(min(0.2, left))
    return slot


def _scheduled_spec(session, role, prompt, run, schedule, slot, socket):
    selection = load_llm_execution_selection(session.execution_config_path)
    settings, _ = session._plugin_settings(
        {"user_input": session._selected_task_capabilities(selection)}, scope="child_task")
    runtime = selection.runtime_policy
    if any(settings.get(key) is not None for key in
           ("managed_accounts", "managed_account_provider", "tool_program_policy")):
        raise ValueError("scheduled role does not support account or tool-program settings")
    skill_options = {}
    if isinstance(role, SelectedOrdinaryRole):
        role = role.load()
        settings = role.narrow_settings(settings)
        skill_options["selected_skill_text"] = role.skill_text
    else:
        # The default retains the original explicit zero-managed-tool role.
        settings.pop("managed_bindings", None)
        settings.pop("managed_tool_policy", None)
    spec = AgentTaskSpec(
        **settings, **skill_options, run_dir=run, prompt=prompt, stages=(role.stage,),
        execution_config_path=session.execution_config_path, owner_socket_path=socket,
        max_attempts_per_stage=runtime.max_turns_per_node,
        max_parallel_nodes=runtime.max_parallel_nodes,
        owner_statement=f"RPNH main-session authorized agent profile {role.name}\n"
                        f"[RPNH scheduled AgentTask/v1 name={schedule.name} slot_utc={slot} "
                        f"grace_seconds={schedule.grace}]")
    if skill_options and "external_write" in spec.managed_bindings.get(
            "worker", {}).get("admitted_effects", ()):
        raise ValueError("scheduled selected profiles do not admit external-write tools")
    return spec


def invoke(root, schedule, profile, prompt, slot):
    if slot is None or not schedule.eligible(slot, int(time.time())):
        return "not_due", None
    descriptor = inspect_main_session_root(root)
    with MainSessionOwnerLease(descriptor) as lease:
        # Same observational adoption as Basic; do not activate existing work.
        session = MainSession.resume(descriptor.root, task_control=object(), owner_lease=lease)
        tasks = session.child_path_root / "tasks"
        controller = session.task_control = TaskControl(tasks, recover_pending_launches=False)
        if controller.root != tasks:
            raise ValueError("task root must be the canonical MainSession child root")
        desired = tasks / "runs" / f"scheduled-{schedule.name}-{slot}"
        if desired.resolve() != desired:
            raise ValueError("scheduled run location cannot be redirected")
        relative = session.relative_child_path(desired)
        prior = inspect_task_inventory(tasks)
        matching = tuple(row for row in prior.handles if row.run_dir == desired)
        if len(matching) > 1:
            raise RuntimeError("multiple stock task identities match this slot")
        if matching:
            row, = matching
            expected = _scheduled_spec(session, profile, prompt, desired, schedule, slot,
                                       owner_socket_path(tasks, row.task_id, desired))
            specs = tasks / "specs"
            if row.spec.as_worker_document(document_root=specs) != expected.as_worker_document(document_root=specs):
                raise ValueError("the existing slot has a different immutable task spec")
            prior.assert_unchanged()
            session._index_child_registry(row, run_dir=desired, origin_main_turn_ref=None)
            return "existing", row
        prefix = f"scheduled-{schedule.name}-"
        for row in prior.handles:
            if row.run_dir.parent != desired.parent or not row.run_dir.name.startswith(prefix):
                continue
            suffix = row.run_dir.name.removeprefix(prefix)
            if suffix.isascii() and suffix.isdecimal() and (
                    row.launch_state == "pending" or row.process.poll() is None):
                return "overlap", None
        if desired.exists() or any(
                link["registry_relative_path"] == relative
                for link in session._main_thread.recover_thread()["child_registry_links"]):
            raise RuntimeError("scheduled slot has an unpaired run or parent link; reconcile explicitly")
        referenced = {path for path, _ in prior.files}
        for path in (tasks / "specs").glob("*.json"):
            if path not in referenced:
                raw, _ = _read_task_document(path, limit=16 * 1024 * 1024)
                if AgentTaskSpec.from_worker_document(raw, document_root=path.parent).run_dir == desired:
                    raise RuntimeError("scheduled slot has an unpaired stock spec; reconcile explicitly")
        spec = _scheduled_spec(session, profile, prompt, desired, schedule, slot,
                               owner_socket_path(tasks, "task-scheduled-template", desired))
        # Clock and original inventory may move during profile/authority reads.
        if not schedule.eligible(slot, int(time.time())):
            return "not_due", None
        prior.assert_unchanged()
        row = controller.start(spec)
        session._index_child_registry(row, run_dir=desired, origin_main_turn_ref=None)
        return "started", row


def main(argv):
    p = argparse.ArgumentParser(prog="rpnh schedule",
        description="Submit one named AgentTask at a configured UTC slot; no daemon or retry.")
    p.add_argument("action", choices=["once"])
    p.add_argument("--session", required=True, type=Path)
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--slot", help="exact configured UTC slot for an external timer")
    p.add_argument("--wait-seconds", default=0, type=int,
                   help="arm once in the foreground (1–300s); no root lock until due")
    args = p.parse_args(argv)
    if not 0 <= args.wait_seconds <= 300:
        p.error("--wait-seconds must be 0–300")
    schedule, profile, prompt = read_plan(args.plan.resolve(strict=True))
    try:
        slot = wait_for_slot(schedule, args.slot, args.wait_seconds)
        state, handle = invoke(args.session, schedule, profile, prompt, slot)
    except KeyboardInterrupt:
        return 130
    print(json.dumps({"state": state, "schedule": schedule.name, "slot_utc": slot,
                      "task_id": None if handle is None else handle.task_id}), flush=True)
    return 0
