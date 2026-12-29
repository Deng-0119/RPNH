"""Frontend-neutral application boundary; Registry and existing task owners execute.

Transport code must not access Registry files, provider transports or workspaces.
This service deliberately reuses the pinned main-thread contract, including its
registered command identities; it does not create another event store or loop.
"""
from __future__ import annotations

from concurrent.futures import Future, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import re
from subprocess import Popen
import threading
import time
from typing import Any, Callable, Mapping
from uuid import NAMESPACE_URL, uuid5

from cpn.rpnh.session_access import (
    MainSessionOwnerLease,
    inspect_main_session_root,
    stable_frontend_session_id,
)
from cpn.rpnh.session_frontend import SESSION_FRONTENDS, remember_session_frontend


class FrontendError(RuntimeError):
    """A deliberately public error without provider/configuration details."""

    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False)


def stable_id(value: str) -> str:
    """Identity only, like MainThreadRegistry; not a content integrity check."""
    return uuid5(NAMESPACE_URL, "rpnh:frontend:" + value).hex


def request_identity(text: str, kind: str | None, model: Mapping[str, str],
                     request_id: str | None) -> str:
    if request_id is not None:
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", request_id):
            raise FrontendError("invalid_request_id", "Invalid request identity.", 400)
        return "explicit:" + request_id
    # The pinned stock TUI does not always supply messageID. Without an ID,
    # identical input means the SAME operation in a session, even after it ends.
    # Intentional repetition needs /rpnh-send FRESH_ID TEXT; never guess intent
    # from HTTP lifetime or timeout. Exact input is also checked on every retry.
    return "unkeyed:" + stable_id(canonical({"text": text, "kind": kind, "model": dict(model)}))


def _milliseconds(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


@dataclass
class _Session:
    session: Any
    main_control: Any
    failure: str | None = None
    stop_requested_for: str | None = None
    owner_lease: MainSessionOwnerLease | None = None
    owned_main_turn_task_ids: set[str] = field(default_factory=set)
    # Own exact, directly created Popen objects only. The handle is retained
    # solely to recognize unchanged original list/status observation; its
    # mutable process can be replaced without changing the old responsibility.
    owned_main_direct_processes: list[tuple[Any, Popen]] = field(default_factory=list)


class RegistryFrontendApplication:
    """One presentation owner over one canonical MainSession."""

    def __init__(self, root: Path, execution: Path, *, resume: bool = False,
                 frontend: str | None = None,
                 stable_frontend_messages: bool = False,
                 dsh_selected_text_agent: bool = False) -> None:
        if type(dsh_selected_text_agent) is not bool or (
                dsh_selected_text_agent and (frontend != "dsh" or stable_frontend_messages)):
            raise ValueError("explicit DSH text selection is a separate ordinary frontend profile")
        self.dsh_selected_text_agent = dsh_selected_text_agent
        if type(stable_frontend_messages) is not bool or (
                stable_frontend_messages and frontend not in {"dsh", "opencode"}):
            raise ValueError("selected ordinary messages require their supported frontend")
        self.stable_frontend_messages = stable_frontend_messages
        from cpn.rpnh.main_session import MainSession
        from cpn.rpnh.provider_catalog import provider_manifest_path
        from cpn.rpnh.task_control import TaskControl
        from cpn.rpnh.user_config import discover_profiles, profile_for_path
        if frontend is not None and frontend not in SESSION_FRONTENDS:
            raise ValueError("frontend must be a concrete session frontend")
        self.frontend = frontend
        requested_root = root.expanduser()
        self.root = requested_root.resolve()
        self.execution = execution.expanduser().resolve()
        active_profile = profile_for_path(self.execution)
        adjacent = (
            discover_profiles(self.execution.parent)
            if provider_manifest_path(self.execution.parent).is_file()
            else ())
        installed = (
            adjacent
            if any(profile.path == self.execution for profile in adjacent)
            else discover_profiles())
        self.profiles = (
            tuple(profile for profile in installed if profile.selectable)
            if any(profile.path == self.execution for profile in installed)
            else (active_profile,)
        )
        self._profiles_by_variant = {
            (profile.selection_id, profile.reasoning_effort): profile
            for profile in self.profiles}
        self._profiles_by_path = {
            profile.path: profile for profile in self.profiles}
        if (len(self._profiles_by_variant) != len(self.profiles)
                or len(self._profiles_by_path) != len(self.profiles)):
            raise FrontendError(
                "ambiguous_catalog",
                "RPNH model/effort execution identities are not unique.", 500)
        logical_profiles = tuple(
            profile for profile in self.profiles
            if profile.reasoning_effort == profile.default_reasoning_effort)
        if not logical_profiles:
            logical_profiles = (active_profile,)
        self._logical_profiles = {
            profile.selection_id: profile for profile in logical_profiles}
        if len(self._logical_profiles) != len(logical_profiles):
            raise FrontendError(
                "ambiguous_catalog",
                "RPNH logical model identities are not unique.", 500)
        self.default_selection = active_profile.selection_id
        self.default_reasoning_effort = active_profile.reasoning_effort
        self._sessions: dict[str, _Session] = {}
        self._main_session_type, self._task_control_type = MainSession, TaskControl
        self._initial_identities = {
            profile.path: self._execution_identity(profile.path)
            for profile in self.profiles
        }
        if not resume:
            if os.path.lexists(requested_root):
                raise FrontendError(
                    "root_exists", "A new main session needs an absent root.")
            return

        try:
            record = inspect_main_session_root(requested_root)
        except (OSError, TypeError, ValueError) as exc:
            raise FrontendError(
                "not_main_session_root",
                "Resume needs one direct canonical RPNH main-session root.",
            ) from exc
        self.root = record.root
        self._validate_saved_profile(record.root)
        try:
            lease = MainSessionOwnerLease.acquire(record)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise FrontendError(
                "session_owned", "The main session already has a writable owner.") from exc
        try:
            # Adopt the writer under this existing owner lease. A temporary
            # control prevents pending-launch recovery during construction;
            # observational indexes attach after the canonical path is known.
            session = MainSession.resume(
                record.root, task_control=object(), owner_lease=lease)
            session.task_control = self._observational_control(
                session.child_path_root / "tasks")
            sid = stable_frontend_session_id(record)
            state = _Session(
                session,
                self._observational_control(
                    session.child_path_root / "main-turn-control"),
                owner_lease=lease,
            )
            if self.frontend is not None:
                remember_session_frontend(record.root, self.frontend, lease=lease)
            self._sessions[sid] = state
        except BaseException:
            lease.close()
            raise

    def close(self) -> None:
        # Exiting the UI does not signal independently owned workers.
        for state in self._sessions.values():
            if state.owner_lease is not None:
                state.owner_lease.close()
                state.owner_lease = None

    def _observational_control(self, root: Path) -> Any:
        """Load durable handles without compensating a pending worker launch."""

        return self._task_control_type(
            root, recover_pending_launches=False)

    def configuration(self) -> dict[str, Any]:
        return {
            "default_selection": self.default_selection,
            "default_reasoning_effort": self.default_reasoning_effort,
            "profiles": [
                self._public_profile(profile)
                for profile in self._logical_profiles.values()],
        }

    @staticmethod
    def _profile_ready(profile: Any) -> bool:
        return all(os.environ.get(name) for name in profile.required_environment)

    def _public_profile(self, profile: Any) -> dict[str, Any]:
        return {
            "selection": profile.selection_id,
            "provider": profile.provider,
            "provider_name": profile.provider_display_name,
            "model": profile.model_condition,
            "reasoning_effort": profile.reasoning_effort,
            "supported_reasoning_efforts": list(
                profile.supported_reasoning_efforts),
            "default_reasoning_effort": profile.default_reasoning_effort,
            "ready": self._profile_ready(profile),
        }

    def _profile(
            self, selection_id: str,
            reasoning_effort: str | None = None,
    ) -> Any:
        logical = self._logical_profiles.get(selection_id)
        if logical is None:
            raise FrontendError(
                "unknown_model", "Unknown RPNH provider/model selection.", 400)
        effort = (
            logical.default_reasoning_effort
            if reasoning_effort is None else reasoning_effort)
        profile = self._profiles_by_variant.get((selection_id, effort))
        if profile is None:
            raise FrontendError(
                "unknown_effort",
                "Unknown reasoning effort for this RPNH model.", 400)
        return profile

    def _execution_identity(self, path: Path) -> dict[str, Any]:
        from cpn.llm_adapters import load_llm_execution_selection
        from cpn.rpnh.user_config import profile_for_path
        selected = path.expanduser().resolve()
        selection, profile = load_llm_execution_selection(selected), profile_for_path(selected)
        return {"schema_version": "rpnh/main_session_profile/v3",
                "execution_config_path": str(selected),
                "adapter_config_path": str(selection.adapter_config_path),
                "selection_id": profile.selection_id, "provider": profile.provider,
                "model_condition": selection.input_target.model_condition,
                "reasoning_effort": selection.reasoning_effort,
                "adapter_kind": selection.adapter_kind, "registry_policy": selection.as_registry_policy()}

    def _validate_saved_profile(self, root: Path) -> Any:
        persisted = self._main_session_type._persisted_execution_profile(root)
        if (persisted is None
                or persisted.get("schema_version") not in {
                    "rpnh/main_session_profile/v2",
                    "rpnh/main_session_profile/v3"}):
            raise FrontendError("missing_profile", "A current persisted RPNH profile is required.")
        raw_path = persisted.get("execution_config_path")
        if not isinstance(raw_path, (str, Path)):
            raise FrontendError("missing_profile", "A current persisted RPNH profile is required.")
        profile = self._profiles_by_path.get(Path(raw_path).expanduser().resolve())
        if profile is None:
            raise FrontendError("selection_unavailable", "The persisted RPNH profile is unavailable.")
        expected = dict(persisted)
        expected["execution_config_path"] = str(expected["execution_config_path"])
        initial = self._initial_identities[profile.path]
        current = self._execution_identity(profile.path)
        if expected.get("schema_version") == "rpnh/main_session_profile/v2":
            current = dict(current)
            current["schema_version"] = "rpnh/main_session_profile/v2"
            current.pop("reasoning_effort")
            initial = dict(initial)
            initial["schema_version"] = "rpnh/main_session_profile/v2"
            initial.pop("reasoning_effort")
        if expected != initial or current != initial:
            raise FrontendError("selection_drift", "RPNH profile drift was rejected before opening work.")
        return profile

    def _check_model(self, session: Any) -> None:
        profile = self._validate_saved_profile(session.root)
        if session.execution_config_path != profile.path:
            raise FrontendError("selection_drift", "RPNH execution selection changed.")

    def _select_profile(
            self, session: Any, selection_id: str,
            reasoning_effort: str | None = None,
    ) -> Any:
        profile = self._profile(selection_id, reasoning_effort)
        initial = self._initial_identities[profile.path]
        if self._execution_identity(profile.path) != initial:
            raise FrontendError("selection_drift", "RPNH profile drift was rejected before execution.")
        if not self._profile_ready(profile):
            raise FrontendError("profile_not_ready", "The selected RPNH profile is not ready.", 400)
        if session.execution_config_path != profile.path:
            if session.active_turn_snapshot() is not None:
                raise FrontendError(
                    "session_busy", "Cannot change provider/model during an active main turn.")
            session.set_execution_config(profile.path)
        return profile

    def _get(self, sid: str) -> _Session:
        if sid not in self._sessions:
            raise FrontendError("unknown_session", "Unknown RPNH session.", 404)
        return self._sessions[sid]

    def select_model(
            self, sid: str, *, selection_id: str,
            reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        """Select an existing RPNH profile without preparing or executing a turn."""
        state = self._get(sid)
        profile = self._select_profile(
            state.session, selection_id, reasoning_effort)
        return self._public_profile(profile)

    def create_session(
            self, selection_id: str | None = None,
            reasoning_effort: str | None = None,
    ) -> str:
        if self._sessions:
            raise FrontendError(
                "session_exists",
                "This frontend application is already bound to its one main session.")
        profile = self._profile(
            selection_id or self.default_selection,
            (self.default_reasoning_effort
             if selection_id is None and reasoning_effort is None
             else reasoning_effort))
        initial = self._initial_identities[profile.path]
        if self._execution_identity(profile.path) != initial:
            raise FrontendError("selection_drift", "RPNH profile drift was rejected before session creation.")
        if not self._profile_ready(profile):
            raise FrontendError("profile_not_ready", "The selected RPNH profile is not ready.", 400)
        lease = None
        try:
            lease = MainSessionOwnerLease.reserve_for_creation(self.root)
            session = self._main_session_type(
                self.root, profile.path, owner_root_reserved=True,
                owner_lease=lease)
            record = inspect_main_session_root(self.root)
            sid = stable_frontend_session_id(record)
            state = _Session(
                session,
                self._observational_control(
                    session.child_path_root / "main-turn-control"),
                owner_lease=lease,
            )
            if self.frontend is not None:
                remember_session_frontend(record.root, self.frontend, lease=lease)
            self._sessions[sid] = state
            return sid
        except BaseException:
            if lease is not None:
                lease.close()
            raise

    def _turns(
            self, state: _Session, *, include_request_key: bool = False,
    ) -> list[dict[str, Any]]:
        session = state.session
        current_profile = self._profiles_by_path.get(
            session.execution_config_path)
        if current_profile is None:
            raise FrontendError(
                "selection_unavailable", "The session's RPNH profile is unavailable.")
        authority = session._main_thread.recover_thread()
        thread = session._version_ref(authority["thread_ref"])
        committed = {int(item["ordinal"]): item for item in authority["committed_history"]}
        result = []
        for lineage in session._main_thread._turn_lineages(thread.entity_id):
            first_ref, first = lineage[0]
            ref, current = lineage[-1]
            try:
                event = session._registry_core.event_store.object_publication_event(
                    first_ref.version_id, object_type=first_ref.entity_type)
                latest = session._registry_core.event_store.object_publication_event(
                    ref.version_id, object_type=ref.entity_type)
            except (KeyError, TypeError, ValueError):
                raise FrontendError("missing_evidence", "A turn publication is unavailable.")
            try:
                command = json.loads(event.command_id)
            except (TypeError, ValueError):
                command = {}
            if not isinstance(command, dict):
                command = {}
            key = command.get("caller_idempotency_key", "")
            identity = None
            selection_id = current_profile.selection_id
            reasoning_effort = current_profile.reasoning_effort
            model_evidence = "unavailable"
            if isinstance(key, str) and key.startswith("frontend-request/v2:"):
                try:
                    request_evidence = json.loads(
                        key.removeprefix("frontend-request/v2:"))
                except (TypeError, ValueError):
                    request_evidence = None
                if (not isinstance(request_evidence, dict)
                        or set(request_evidence) != {"key", "selection"}
                        or not isinstance(request_evidence["key"], str)
                        or not isinstance(request_evidence["selection"], str)):
                    raise FrontendError(
                        "invalid_evidence", "Submission identity evidence is invalid.")
                identity = request_evidence["key"]
                selection_id = request_evidence["selection"]
                self._profile(selection_id)
                model_evidence = "frontend-request/v2"
                material = command.get("material")
                if (command.get("authority") != "main_thread/v1" or command.get("command") != "accept_turn"
                        or not isinstance(material, dict) or material.get("user_input") != first["user_input"]):
                    raise FrontendError("invalid_evidence", "Submission evidence differs from its Registry turn.")
            elif isinstance(key, str) and key.startswith("frontend-request/v3:"):
                try:
                    request_evidence = json.loads(
                        key.removeprefix("frontend-request/v3:"))
                except (TypeError, ValueError):
                    request_evidence = None
                if (not isinstance(request_evidence, dict)
                        or set(request_evidence) != {
                            "key", "selection", "reasoning_effort"}
                        or not isinstance(request_evidence["key"], str)
                        or not isinstance(request_evidence["selection"], str)
                        or (request_evidence["reasoning_effort"] is not None
                            and not isinstance(
                                request_evidence["reasoning_effort"], str))):
                    raise FrontendError(
                        "invalid_evidence",
                        "Submission identity evidence is invalid.")
                identity = request_evidence["key"]
                selection_id = request_evidence["selection"]
                reasoning_effort = request_evidence["reasoning_effort"]
                self._profile(selection_id, reasoning_effort)
                model_evidence = "frontend-request/v3"
                material = command.get("material")
                if (command.get("authority") != "main_thread/v1"
                        or command.get("command") != "accept_turn"
                        or not isinstance(material, dict)
                        or material.get("user_input")
                        != first["user_input"]):
                    raise FrontendError(
                        "invalid_evidence",
                        "Submission evidence differs from its Registry turn.")
            text, kind = session._turn_input(first["user_input"])
            ordinal = int(first["ordinal"])
            item = {"ordinal": ordinal, "key": identity, "text": text, "kind": kind,
                    "model": self._public_profile(self._profile(
                        selection_id, reasoning_effort)),
                    "model_evidence": model_evidence,
                    "state": current["state"], "created": _milliseconds(event.recorded_at),
                    "updated": _milliseconds(latest.recorded_at),
                    "turn_ref": {"entity_type": ref.entity_type, "logical_id": str(ref.entity_id),
                                 "version_id": str(ref.version_id)},
                    "attempt": current.get("attempt_relative_path"), "answer": None, "children": []}
            if include_request_key and identity is not None:
                # Internal command evidence, not a new public projection field.
                item["_acceptance_key"] = key
            if ordinal in committed:
                item["answer"] = committed[ordinal]["answer"]
                item["children"] = [{"task_id": link["task_control_id"], "kind": link["task_kind"]}
                                    for link in authority.get("child_registry_links", ())
                                    if link.get("origin_main_turn_ref") == committed[ordinal]["turn_ref"]]
            result.append(item)
        # A child creates its SQLite file before its first complete authority
        # snapshot is necessarily readable.  Keep the main-thread projection
        # available during that bounded handoff instead of letting a transient
        # child read terminate the single frontend-owner thread.  The main turn
        # remains running and cannot admit another request; tick() will either
        # reconcile exact Registry evidence later or retain the visible error.
        from cpn.rpnh.registry.main_thread import MainThreadAuthorityError
        try:
            active = session.active_turn_snapshot()
        except MainThreadAuthorityError:
            state.failure = "reconciliation_required"
            active = None
        if active is not None:
            for item in result:
                if item["ordinal"] == active.ordinal:
                    item["state"] = active.state
        return result

    def snapshot(self) -> list[dict[str, Any]]:
        views = []
        for sid, state in self._sessions.items():
            turns = self._turns(state)
            first_event, last_event = (
                state.session._registry_core.event_store.first_and_last_events())
            profile = self._profiles_by_path.get(state.session.execution_config_path)
            if profile is None:
                raise FrontendError(
                    "selection_unavailable", "The session's RPNH profile is unavailable.")
            views.append({"id": sid, "created": _milliseconds(first_event.recorded_at) if first_event else 0,
                          "updated": _milliseconds(last_event.recorded_at) if last_event else 0,
                          "model": self._public_profile(profile), "turns": turns,
                          "error": state.failure})
        return views

    @staticmethod
    def _matching_handle(control: Any, path: Path | None, *,
                         tracked=(), observed=None) -> Any | None:
        if path is None:
            return None
        # Stock TaskControl.list/status itself polls every current handle.
        # An exact unchanged retained handle/process before AND after a
        # successful list has thus already been observed. Refresh may replace
        # the process; do not infer a poll for a retired object or on failure.
        from cpn.rpnh.task_control import TaskControl
        unchanged = ()
        if (observed is not None and tracked and type(control) is TaskControl
                and getattr(control.list, "__func__", None) is TaskControl.list
                and getattr(control.status, "__func__", None) is TaskControl.status):
            unchanged = tuple((h, p) for h, p in tracked
                              if h.process is p and control._tasks.get(h.task_id) is h)
        rows = control.list()
        for h, p in unchanged:
            if h.process is p and control._tasks.get(h.task_id) is h:
                observed.append(p)
        matches = [control.get(row["task_id"]) for row in rows
                   if Path(row["run_dir"]).resolve() == path.resolve()]
        if len(matches) > 1:
            raise FrontendError("ambiguous_owner", "Multiple task handles match one Registry attempt.")
        return matches[0] if matches else None

    @staticmethod
    def _remember_main_direct(state: _Session, handle: Any) -> None:
        # Called only on a successful fresh start or RESUME_STARTED. No
        # adoption from the Registry, a lookup, a PID, or a detached handle.
        process = handle.process
        if (isinstance(process, Popen) and type(process.returncode) is not int
                and not any(p is process for _, p in state.owned_main_direct_processes)):
            state.owned_main_direct_processes.append((handle, process))

    @staticmethod
    def _observed_main_poll(handle: Any, observed: list) -> Any:
        # The original logical decision still performs its original poll
        # (including its original exception semantics).
        process = handle.process
        observed.append(process)
        return process.poll()

    @staticmethod
    def _drain_main_direct(state: _Session, observed=()) -> None:
        retained = []
        for handle, process in state.owned_main_direct_processes:
            if type(process.returncode) is int:
                continue
            if not any(p is process for p in observed):
                try:
                    process.poll()
                except Exception:
                    # Physical observation unknown; no logical failure/stop,
                    # no new authority or fallback, keep the exact responsibility.
                    pass
            if type(process.returncode) is not int:
                retained.append((handle, process))
        state.owned_main_direct_processes[:] = retained

    def _finish_main_direct_observation(self, state: _Session, observed,
                                        primary: BaseException | None) -> None:
        try:
            self._drain_main_direct(state, observed)
        except BaseException:
            # Do not replace an already propagating original interruption or
            # business exception. Otherwise preserve the actual interruption.
            if primary is None:
                raise

    def submit(
            self, sid: str, text: str, key: str, *, kind: str | None = None,
            selection_id: str | None = None,
            reasoning_effort: str | None = None,
    ) -> int:
        state = self._get(sid)
        session = state.session
        current = self._profiles_by_path.get(session.execution_config_path)
        if current is None:
            raise FrontendError(
                "selection_unavailable", "The session's RPNH profile is unavailable.")
        selected_id = selection_id or current.selection_id
        selected_effort = (
            current.reasoning_effort
            if selection_id is None and reasoning_effort is None
            else reasoning_effort)
        profile = self._profile(selected_id, selected_effort)
        initial = self._initial_identities[profile.path]
        if self._execution_identity(profile.path) != initial:
            raise FrontendError("selection_drift", "RPNH profile drift was rejected before execution.")
        if not isinstance(text, str) or not text.strip() or kind not in {None, "workflow"}:
            raise FrontendError("invalid_prompt", "A nonempty text prompt is required.", 400)
        if not isinstance(key, str) or not key or len(key) > 200:
            raise FrontendError("invalid_request_id", "Invalid request identity.", 400)
        existing = [item for item in self._turns(
            state, include_request_key=True) if item["key"] == key]
        if len(existing) > 1:
            raise FrontendError("ambiguous_submission", "Duplicate Registry submission identities.")
        if existing:
            item = existing[0]
            if ((item["text"], item["kind"], item["model"]["selection"],
                 item["model"].get("reasoning_effort"))
                    != (text, kind, profile.selection_id,
                        profile.reasoning_effort)):
                raise FrontendError("request_conflict", "This request identity already has different input.")
            if item["state"] not in {"accepted", "pending_start"}:
                return item["ordinal"]
            ordinal = item["ordinal"]
            acceptance_key = item["_acceptance_key"]
        else:
            profile = self._select_profile(
                session, profile.selection_id, profile.reasoning_effort)
            if session.active_turn_snapshot() is not None:
                raise FrontendError("session_busy", "Resolve the active or paused main turn first.")
            projection = session._main_thread.recover_thread()
            ordinal = int(projection["next_turn_ordinal"])
            acceptance_key = "frontend-request/v3:" + canonical({
                "key": key,
                "selection": profile.selection_id,
                "reasoning_effort": profile.reasoning_effort})
        spec = session.prepare_turn(
            text, required_task_kind=kind, idempotency_key=acceptance_key)
        snap = session.active_turn_snapshot()
        if snap is None or snap.ordinal != ordinal:
            raise FrontendError("missing_attempt", "The prepared turn is missing from Registry authority.")
        handle = self._matching_handle(state.main_control, snap.attempt_path)
        if handle is None:
            if spec.run_dir.exists() and any(spec.run_dir.iterdir()):
                raise FrontendError("unknown_outcome", "An unowned attempt exists; no automatic replay.")
            started = state.main_control.start(spec)
            self._remember_main_direct(state, started)
            state.owned_main_turn_task_ids.add(started.task_id)
        state.failure = None
        return ordinal

    def tick(self) -> None:
        for state in self._sessions.values():
            observed = []
            primary = None
            try:
                snap = state.session.active_turn_snapshot()
                if snap is None:
                    continue
                handle = self._matching_handle(
                    state.main_control, snap.attempt_path,
                    tracked=state.owned_main_direct_processes, observed=observed)
                owned = (
                    handle is not None
                    and handle.task_id in state.owned_main_turn_task_ids)
                if snap.state == "terminal" and owned:
                    self._check_model(state.session)
                    state.session.reconcile_active_turn()
                    state.owned_main_turn_task_ids.discard(handle.task_id)
                    state.failure = None
                elif (snap.state == "running" and owned
                        and self._observed_main_poll(handle, observed) is not None):
                    if state.session.reconcile_active_turn().state == "running":
                        state.session.fail_active_turn()
                elif snap.state in {"accepted", "pending_start", "running"} and (
                        not owned or self._observed_main_poll(handle, observed) is not None):
                    state.failure = "reconciliation_required"
                elif (snap.state == "running" and owned
                        and state.failure == "reconciliation_required"):
                    # The preceding branches reject missing/foreign or exited
                    # handles; this exact locally owned worker is still live.
                    state.failure = None
                elif snap.state == "stopped_by_owner" and owned:
                    state.failure = None
            except Exception:
                state.failure = "reconciliation_required"  # Never provider exception text.
            except BaseException as exc:
                primary = exc
                raise
            finally:
                # Also runs in the idle, paused, and failed original paths.
                self._finish_main_direct_observation(state, observed, primary)

    def abort(self, sid: str) -> bool:
        from cpn.rpnh.registry.main_thread import MainThreadAuthorityError
        state = self._get(sid)
        try:
            snap = state.session.active_turn_snapshot()
        except MainThreadAuthorityError:
            # A launched child can have its database before bootstrap publishes
            # the run identity. Stop only our exact live launch; do not treat
            # incomplete Registry evidence as an execution or recovery result.
            live = [state.main_control.get(task_id)
                    for task_id in state.owned_main_turn_task_ids]
            live = [handle for handle in live if handle.process.poll() is None]
            if len(live) != 1:
                raise
            handle = live[0]
        else:
            if snap is None or snap.state in {"terminal", "stopped_by_owner"}:
                return True
            handle = self._matching_handle(state.main_control, snap.attempt_path)
        if handle is None:
            raise FrontendError("owner_unavailable", "No exact main-turn owner is available; no process was signalled.")
        # Coalesce retransmissions during this owner lifetime, but do not claim
        # checkpoint completion until Registry reports stopped_by_owner.
        if state.stop_requested_for == handle.task_id:
            return True
        reply = state.main_control.stop(handle.task_id, startup_safe=True)
        accepted = reply.get("status") in {
            "STOP_REQUESTED", "STARTUP_STOP_REQUESTED", "ALREADY_EXITED"}
        if not accepted:
            raise FrontendError(
                "owner_not_ready",
                "The exact main-turn owner is not ready to checkpoint the interruption.",
                503,
            )
        state.stop_requested_for = handle.task_id
        return True

    def _net(self, state: _Session, task_id: str | None, flags: tuple[str, ...]) -> dict[str, Any]:
        from cpn.cli import _filter_projection
        from cpn.rpnh.agent_tasks import agent_task_catalog
        from cpn.rpnh.inspection import project_registry_net
        if len(set(flags)) != len(flags) or set(flags) - {"--show-resources", "--resources-only"}:
            raise FrontendError("invalid_net_options", "Only --show-resources and --resources-only are supported.", 400)
        if task_id is None:
            attempted = [t for t in self._turns(state) if t["attempt"]]
            if not attempted:
                raise FrontendError("net_unavailable", "No registered main-turn run exists yet.")
            try:
                run_dir = state.session.resolve_child_path(
                    attempted[-1]["attempt"])
            except ValueError:
                raise FrontendError("invalid_attempt", "The attempt escapes its session.")
        else:
            run_dir = state.session.task_control.get(task_id).run_dir
        return _filter_projection(project_registry_net(run_dir, catalog=agent_task_catalog()),
                                  show_resources="--show-resources" in flags,
                                  resources_only="--resources-only" in flags, node_id=None)

    def launch_agent(self, sid: str, text: str, key: str) -> dict[str, str]:
        from cpn.rpnh.agent_tasks import AgentStage, AgentTaskSpec
        state = self._get(sid)
        session = state.session
        self._check_model(session)
        if not text.strip():
            raise FrontendError("invalid_prompt", "An agent task needs text.", 400)
        run_dir = (
            session.child_path_root / "tasks" / "runs"
            / ("frontend-agent-" + stable_id(key)))
        handle = self._matching_handle(session.task_control, run_dir)
        if handle is not None:
            if (handle.spec.prompt != text or handle.kind != "single_agent"
                    or getattr(handle.spec, "selected_text_inputs", ())):
                raise FrontendError("request_conflict", "This agent request identity has different input.")
        else:
            links = session._main_thread._ordered_documents(session._registry_core, "main_child_registry_link/v1")
            relative = session.relative_child_path(run_dir)
            if run_dir.exists() or any(doc.get("registry_relative_path") == relative for _, doc in links):
                raise FrontendError("unknown_outcome", "An agent Registry lacks its launch handle; no replay.")
            from cpn.llm_adapters import load_llm_execution_selection
            selection = load_llm_execution_selection(session.execution_config_path)
            settings, _ = session._plugin_settings(
                {"user_input": session._selected_task_capabilities(selection)},
                scope="child_task")
            runtime = selection.runtime_policy
            handle = session.task_control.start(AgentTaskSpec(
                **settings,
                run_dir=run_dir, prompt=text,
                stages=(AgentStage("worker", "Complete the requested task and return its result."),),
                execution_config_path=session.execution_config_path,
                max_attempts_per_stage=runtime.max_turns_per_node,
                max_parallel_nodes=runtime.max_parallel_nodes,
                owner_statement="RPNH application authorized independent agent",
                stable_message_session=(sid if self.stable_frontend_messages else None)))
        session._index_child_registry(handle, run_dir=run_dir, origin_main_turn_ref=None)
        return {"task_id": handle.task_id, "kind": handle.kind, "status": "launch_registered_not_terminal"}

    def selected_text_request_receipt(self, sid: str, request_id: str) -> dict[str, Any]:
        """Observe one original selected-text launch, not a command or task start."""
        from cpn.rpnh.frontend_selected_request import (
            observe_selected_text_request, unknown_selected_text_request,
        )
        # Explicit identity syntax is the original frontend contract. No model
        # configuration is consulted by this read, including on owner reopen.
        key = request_identity("", None, {}, request_id)
        if (self.frontend != "dsh" or not self.dsh_selected_text_agent
                or self.stable_frontend_messages):
            return unknown_selected_text_request(request_id)
        try:
            state = self._get(sid)
            def held():
                if self._get(sid) is not state:
                    raise ValueError("bound session changed")
                state.session._assert_owner_lease()
            held()
            return observe_selected_text_request(
                state.session, request_id, stable_id(key), held=held)
        except Exception:
            # Observation is unavailable; neither existence nor nonexecution
            # may be inferred from authorization, topology or IO errors.
            return unknown_selected_text_request(request_id)

    def _launch_dsh_selected_text_agent(
            self, sid: str, text: str, key: str, selected_text_inputs, *,
            selection_id: str | None, reasoning_effort: str | None,
    ) -> dict[str, str]:
        """The explicit DSH presentation path adopts the original independent Worker.
        Existing TaskControl spec/manifest and original parent registration are
        the durable snapshot. No browser upload store, path reads or new owner.
        """
        from cpn.rpnh.agent_tasks import AgentStage, AgentTaskSpec
        from cpn.rpnh.ordinary_selected_files import SelectedLocalTextInput
        from cpn.rpnh.task_control import _task_manifest_paths, _read_task_document
        if (self.frontend != "dsh" or not self.dsh_selected_text_agent
                or self.stable_frontend_messages):
            raise FrontendError("selected_text_unavailable", "The explicit DSH text Agent profile is not selected.", 400)
        if (not isinstance(key, str) or not key.startswith("explicit:")
                or not isinstance(text, str) or not text.strip()
                or type(selected_text_inputs) is not tuple or not selected_text_inputs
                or any(type(item) is not SelectedLocalTextInput for item in selected_text_inputs)):
            raise FrontendError("invalid_selected_text", "An explicit text task identity, prompt and selected files are required.", 400)
        session = self._get(sid).session
        session._assert_owner_lease()
        self._check_model(session)
        current = self._profiles_by_path.get(session.execution_config_path)
        if current is None:
            raise FrontendError("selection_unavailable", "The current RPNH profile is unavailable.")
        selected = self._profile(selection_id or current.selection_id,
                                 current.reasoning_effort if selection_id is None and reasoning_effort is None else reasoning_effort)
        if self._execution_identity(selected.path) != self._initial_identities[selected.path]:
            raise FrontendError("selection_drift", "The selected RPNH profile changed before execution.")
        run_dir = session.child_path_root / "tasks" / "runs" / ("frontend-agent-" + stable_id(key))
        control = session.task_control
        # The same original frontend identity must never bind a plain task or
        # a different immutable selected file order/body/profile.
        handle = self._matching_handle(control, run_dir)
        if handle is not None:
            spec = handle.spec
            if (handle.kind != "single_agent" or spec.prompt != text
                    or spec.selected_text_inputs != selected_text_inputs
                    or Path(spec.execution_config_path).resolve() != selected.path
                    or spec.stable_message_session is not None):
                raise FrontendError("request_conflict", "This explicit agent identity already has different input or model selection.")
        else:
            relative = session.relative_child_path(run_dir)
            links = session._main_thread._ordered_documents(session._registry_core, "main_child_registry_link/v1")
            if run_dir.exists() or any(doc.get("registry_relative_path") == relative for _, doc in links):
                raise FrontendError("unknown_outcome", "An agent Registry lacks its launch handle; reconcile the original request.")
            # Reuse the mature scheduled-slot unpaired spec observation. The
            # original controller can write a spec before its durable manifest.
            # Only this selected parent's unpaired final specs are inspected;
            # do not open child sources or all paired task bodies a second time.
            # TaskControl still owns the authoritative inventory/write check.
            manifests = {path.name for path in _task_manifest_paths(control.root)}
            if manifests - {f"{task_id}.json" for task_id in control._tasks}:
                raise FrontendError("unknown_outcome", "An original task identity is not in the current handle projection; reconcile it.")
            specs = control.root / "specs"
            if specs.is_symlink():
                raise FrontendError("unknown_outcome", "Original task spec storage is not the current controller directory.")
            for path in specs.glob("*.json"):
                if path.name not in manifests:
                    try:
                        raw, _ = _read_task_document(path, limit=16 * 1024 * 1024)
                        orphan = AgentTaskSpec.from_worker_document(raw, document_root=path.parent)
                    except (OSError, TypeError, ValueError):
                        raise FrontendError("unknown_outcome", "An unpaired original task spec must be reconciled before reusing this request.") from None
                    if orphan.run_dir.resolve() == run_dir.resolve():
                        raise FrontendError("unknown_outcome", "An original selected task spec lacks a launch handle; do not replay.")
            selected = self._select_profile(session, selected.selection_id, selected.reasoning_effort)
            from cpn.llm_adapters import load_llm_execution_selection
            selection = load_llm_execution_selection(session.execution_config_path)
            settings, _ = session._plugin_settings(
                {"user_input": session._selected_task_capabilities(selection)}, scope="child_task")
            runtime = selection.runtime_policy
            try:
                spec = AgentTaskSpec(
                    **settings, run_dir=run_dir, prompt=text,
                    stages=(AgentStage("worker", "Complete the requested task and return its result."),),
                    selected_text_inputs=selected_text_inputs,
                    execution_config_path=session.execution_config_path,
                    max_attempts_per_stage=runtime.max_turns_per_node,
                    max_parallel_nodes=runtime.max_parallel_nodes,
                    owner_statement="RPNH application authorized independent agent")
            except (TypeError, ValueError):
                raise FrontendError("invalid_selected_text", "The selected materials require the existing ordinary independent text Worker profile.", 400) from None
            try:
                handle = control.start(spec)
            except ValueError as exc:
                if str(exc) == "selected local text worker spec exceeds controller read limit":
                    raise FrontendError("selected_text_too_large", "The selected text Worker specification exceeds the existing controller limit.", 413) from None
                raise
        session._index_child_registry(handle, run_dir=run_dir, origin_main_turn_ref=None)
        return {"task_id": handle.task_id, "kind": handle.kind,
                "status": "launch_registered_not_terminal"}

    def _main_message(self, state: _Session, arguments: str, *,
                      selection_id: str | None,
                      reasoning_effort: str | None) -> dict[str, Any]:
        """One explicit DSH human message to the existing live main.run owner."""
        if self.frontend != "dsh":
            raise FrontendError("main_message_not_dsh", "This command is available only in the bound DSH frontend.", 400)
        if selection_id is not None or reasoning_effort is not None:
            raise FrontendError("main_message_selection_override", "A current main message cannot select another model or effort.", 400)
        # Consume only one delimiter after the explicit id. The remaining text,
        # including additional space, quotes and newlines, is the original body.
        parts = re.fullmatch(r"([1-9][0-9]*)[ \t]+([A-Za-z0-9._:-]{1,160})[ \t]([\s\S]*)", arguments)
        if parts is None or not parts[3].strip():
            raise FrontendError("invalid_main_message", "Usage: /rpnh-main-message TURN_ORDINAL UNIQUE_ID TEXT", 400)
        ordinal, identity, body = parts.groups()
        session = state.session
        session._assert_owner_lease()
        snap = session.active_turn_snapshot()
        if snap is None or snap.state != "running" or str(snap.ordinal) != ordinal or snap.attempt_path is None:
            raise FrontendError("main_message_not_current", "Choose the exact currently running main turn; no message was sent.")
        handle = self._matching_handle(state.main_control, snap.attempt_path)
        if (handle is None or handle.task_id not in state.owned_main_turn_task_ids
                or handle.kind != "single_agent" or len(handle.spec.stages) != 1
                or handle.spec.stages[0].stage_id != "main"
                or handle.process.poll() is not None):
            raise FrontendError("main_message_owner_unavailable", "No exact live locally owned main-turn worker is available; no message was sent.")
        if state.stop_requested_for == handle.task_id:
            raise FrontendError("main_message_stop_pending", "A stop was already requested for this main turn; no message was sent.")
        # The caller's stable identity is scoped to the explicit current
        # ordinal and native owner command; never the UI/RPC correlation UUID.
        native_id = f"dsh:main-message:{ordinal}:{identity}"
        reply = state.main_control.message(
            handle.task_id, body, target="main.run", command_id=native_id)
        result = reply["result"]
        # Exact original reply facts only. Native ERROR may follow a write;
        # do not export raw reason/provider internals or invent delivery.
        return {"turn_ordinal": snap.ordinal, "command_id": reply["command_id"],
                "status": reply["status"],
                "message_ref": result.get("message_ref") if isinstance(result, Mapping) else None,
                "result_ref": result.get("result_ref") if isinstance(result, Mapping) else None,
                "observation": "native_submission_reply",
                "delivery_observed": False}

    def command(
            self, sid: str, name: str, arguments: str, key: str, *,
            selection_id: str | None = None,
            reasoning_effort: str | None = None,
            message_reference: dict | None = None,
            selected_text_inputs=None,
    ) -> Any:
        if name == "rpnh-agent-text-files":
            if message_reference is not None or selected_text_inputs is None:
                raise FrontendError("invalid_selected_text", "Use the explicit DSH selected text Agent entry.", 400)
            return self._launch_dsh_selected_text_agent(
                sid, arguments, key, selected_text_inputs, selection_id=selection_id,
                reasoning_effort=reasoning_effort)
        if selected_text_inputs is not None:
            raise FrontendError("unsupported_command_input", "Selected text requires its explicit DSH new Agent operation.", 400)
        import shlex
        from .stable_frontend_messages import explicit_from_key, is_selected_message_action
        chosen_message = self.stable_frontend_messages and is_selected_message_action(name, arguments)
        if message_reference is not None and not chosen_message:
            raise FrontendError("unsupported_command_input", "Message reference requires its selected profile.", 400)
        state = self._get(sid)
        if name == "rpnh-main-message":
            return self._main_message(state, arguments,
                                      selection_id=selection_id,
                                      reasoning_effort=reasoning_effort)
        session = state.session
        current = self._profiles_by_path.get(session.execution_config_path)
        if current is None:
            raise FrontendError(
                "selection_unavailable", "The session's RPNH profile is unavailable.")
        selected = self._profile(
            selection_id or current.selection_id,
            (current.reasoning_effort
             if selection_id is None and reasoning_effort is None
             else reasoning_effort))
        if name == "rpnh-help":
            if arguments.strip():
                raise FrontendError("invalid_arguments", "rpnh-help takes no arguments.", 400)
            return {"commands": ["rpnh-tasks", "rpnh-task ID status|result|stop|resume|reopen CHECKPOINT_VERSION [:: REASON]|checkpoints|net|message",
                                 "rpnh-net [--show-resources|--resources-only]", "rpnh-agent TEXT",
                                 "rpnh-workflow TEXT", "rpnh-resume", "rpnh-rollback", "rpnh-send UNIQUE_ID TEXT"]
                                 + (["rpnh-main-message TURN_ORDINAL UNIQUE_ID TEXT"] if self.frontend == "dsh" else []),
                    "notice": "Identical unkeyed prompts are one request per session. Command observations are not agent answers.",
                    **({"selected_message_profile": {
                        "prepare": "rpnh-task ID message-prepare with explicit request identity",
                        "submit": "rpnh-task ID message [TARGET :: ]TEXT with the same identity and messageReference",
                        "read": "rpnh-task ID message-receipt [TARGET :: ]TEXT with the original messageReference"
                    }} if self.stable_frontend_messages else {})}
        if name in {"rpnh-workflow", "rpnh-send"}:
            selected = self._select_profile(
                session, selected.selection_id,
                selected.reasoning_effort)
            text = arguments
            kind = "workflow" if name == "rpnh-workflow" else None
            if name == "rpnh-send":
                parts = arguments.split(maxsplit=1)
                if len(parts) != 2:
                    raise FrontendError("invalid_arguments", "Usage: /rpnh-send UNIQUE_ID TEXT", 400)
                key = request_identity(
                    parts[1], None,
                    {"provider": "rpnh", "selection": selected.selection_id,
                     "reasoning_effort": selected.reasoning_effort},
                    parts[0])
                text = parts[1]
            return {"turn_ordinal": self.submit(
                sid, text, key, kind=kind,
                selection_id=selected.selection_id,
                reasoning_effort=selected.reasoning_effort),
                "status": "registered_not_terminal"}
        if name == "rpnh-agent":
            self._select_profile(
                session, selected.selection_id,
                selected.reasoning_effort)
            return self.launch_agent(sid, arguments, key)
        try:
            words = shlex.split(arguments)
        except ValueError:
            raise FrontendError("invalid_arguments", "Invalid quoted arguments.", 400) from None
        if name == "rpnh-tasks" and not words:
            session.reconcile_child_registry_links()
            return [self._status(row) for row in session.task_control.list()]
        if name == "rpnh-net":
            return self._net(state, None, tuple(words))
        if name == "rpnh-task" and len(words) >= 2:
            task_id, action, *flags = words
            session.task_control.get(task_id)
            if action == "net":
                return self._net(state, task_id, tuple(flags))
            if action == "checkpoints" and not flags:
                return session.task_control.checkpoints(task_id)
            if chosen_message and action == "message-prepare":
                if flags or message_reference is not None:
                    raise FrontendError("invalid_arguments", "Preparation takes one explicit identity and no message body.", 400)
                try:
                    return session.task_control.prepare_selected_message(
                        task_id, session=sid, request_id=explicit_from_key(key))
                except (TypeError, ValueError, RuntimeError, OSError):
                    raise FrontendError("selected_message_unavailable", "The selected original owner reference is unavailable.", 409) from None
            if chosen_message and action in {"message", "message-receipt"}:
                if type(message_reference) is not dict:
                    raise FrontendError("selected_message_reference_required", "Prepare and retain the actual message reference before submitting.", 400)
                fields = arguments.split(maxsplit=2)
                if len(fields) != 3 or not fields[2].strip():
                    raise FrontendError("invalid_arguments", "A selected message needs its original text.", 400)
                payload = fields[2]
                target = None
                if " :: " in payload:
                    target, payload = payload.split(" :: ", 1)
                    target = target.strip()
                try:
                    query_id = explicit_from_key(key)
                    if action == "message":
                        return session.task_control.selected_message(
                            task_id, payload, session=sid, request_id=query_id,
                            reference=message_reference, target=target)
                    return session.task_control.selected_message_receipt(
                        task_id, payload, session=sid, reference=message_reference, target=target)
                except (TypeError, ValueError, RuntimeError, OSError):
                    raise FrontendError("selected_message_unavailable", "The original selected message outcome is unavailable; do not change its identity.", 409) from None
            if action == "message":
                fields = arguments.split(maxsplit=2)
                if len(fields) != 3 or not fields[2].strip():
                    raise FrontendError(
                        "invalid_arguments", "Usage: /rpnh-task ID message TEXT", 400)
                payload = fields[2]
                if " :: " in payload:
                    target, body = payload.split(" :: ", 1)
                    return session.task_control.message(
                        task_id, body, target=target.strip())
                return session.task_control.message(task_id, payload)
            if action == "resume" and not flags:
                self._check_model(session)
                return session.task_control.resume(task_id)
            if action == "reopen" and flags:
                self._check_model(session)
                fields = arguments.split(maxsplit=2)
                payload = fields[2] if len(fields) == 3 else ""
                checkpoint, separator, reason = payload.partition(" :: ")
                checkpoint = checkpoint.strip()
                if (not checkpoint or any(character.isspace()
                        for character in checkpoint)
                        or (separator and not reason.strip())):
                    raise FrontendError(
                        "invalid_arguments",
                        "Usage: /rpnh-task ID reopen CHECKPOINT [:: REASON]",
                        400)
                options = {}
                if separator:
                    options["reason"] = reason.strip()
                return session.task_control.reopen(
                    task_id, checkpoint, **options)
            if flags or action not in {"status", "result", "stop"}:
                raise FrontendError("unsupported_command", "Unsupported task action.", 400)
            if action == "status":
                return self._status(session.task_control.status(task_id))
            return getattr(session.task_control, action)(task_id)
        if name in {"rpnh-resume", "rpnh-rollback"} and not words:
            snap = session.active_turn_snapshot()
            if (name == "rpnh-resume" and snap is not None
                    and snap.state == "terminal"):
                self._select_profile(
                    session, selected.selection_id,
                    selected.reasoning_effort)
                self._check_model(session)
                reconciliation = session.reconcile_active_turn()
                if reconciliation.state != "committed":
                    raise FrontendError(
                        "reconciliation_required",
                        "Terminal evidence did not commit the main turn.")
                return {"status": "main_terminal_evidence_committed"}
            if snap is None or snap.state != "stopped_by_owner":
                raise FrontendError("not_paused", "The main turn is not paused at a Registry checkpoint.")
            if name == "rpnh-rollback":
                session.rollback_paused_turn()
                return {"status": "main_interrupted_child_registry_retained"}
            self._select_profile(
                session, selected.selection_id,
                selected.reasoning_effort)
            self._check_model(session)
            handle = self._matching_handle(state.main_control, snap.attempt_path)
            if handle is None:
                raise FrontendError("owner_unavailable", "The paused main turn has no exact launch handle.")
            result = state.main_control.resume(handle.task_id)
            if result.get("status") == "RESUME_STARTED":
                self._remember_main_direct(state, handle)
                state.owned_main_turn_task_ids.add(handle.task_id)
                state.stop_requested_for = None
                state.failure = None
            return result
        raise FrontendError("unsupported_command", "Unsupported RPNH command or arguments.", 400)

    def shutdown(self, *, timeout: float = 30.0) -> None:
        """Checkpoint-stop active main turns while leaving child tasks alone."""
        from cpn.rpnh.registry.main_thread import MainThreadAuthorityError
        deadline = time.monotonic() + timeout
        pending: list[_Session] = []
        for sid, state in self._sessions.items():
            observed = []
            primary = None
            try:
                try:
                    snap = state.session.active_turn_snapshot()
                except MainThreadAuthorityError:
                    self.abort(sid)
                    pending.append(state)
                    continue
                if snap is None:
                    continue
                handle = self._matching_handle(
                    state.main_control, snap.attempt_path,
                    tracked=state.owned_main_direct_processes, observed=observed)
                owned = (
                    handle is not None
                    and handle.task_id in state.owned_main_turn_task_ids)
                if snap.state == "terminal" and owned:
                    state.session.reconcile_active_turn()
                    state.owned_main_turn_task_ids.discard(handle.task_id)
                    continue
                if snap.state == "stopped_by_owner":
                    continue
                if not owned:
                    state.failure = "reconciliation_required"
                    continue
                reply = state.main_control.stop(handle.task_id, startup_safe=True)
                if reply.get("status") not in {
                        "STOP_REQUESTED", "STARTUP_STOP_REQUESTED", "ALREADY_EXITED"}:
                    state.failure = "reconciliation_required"
                pending.append(state)
            except BaseException as exc:
                primary = exc
                raise
            finally:
                self._finish_main_direct_observation(state, observed, primary)

        while pending and time.monotonic() < deadline:
            self.tick()
            remaining = []
            for state in pending:
                try:
                    snap = state.session.active_turn_snapshot()
                except MainThreadAuthorityError:
                    remaining.append(state)
                    continue
                if snap is None or snap.state == "stopped_by_owner":
                    continue
                remaining.append(state)
            pending = remaining
            if pending:
                remaining_time = deadline - time.monotonic()
                if remaining_time > 0:
                    time.sleep(min(0.05, remaining_time))
        if pending:
            raise FrontendError(
                "checkpoint_timeout",
                "Active main turns did not reach a Registry checkpoint before frontend shutdown.",
                500,
            )

        # The original logical checkpoint obligation is finished. Only the
        # own exact direct physical responsibility may remain. Never tick,
        # get/list, open a Registry, or signal a task in this physical phase.
        while any(state.owned_main_direct_processes
                  for state in self._sessions.values()):
            remaining_time = deadline - time.monotonic()
            if remaining_time > 0:
                time.sleep(min(0.05, remaining_time))
            for state in self._sessions.values():
                self._drain_main_direct(state)
            if time.monotonic() >= deadline:
                break
        if any(state.owned_main_direct_processes
               for state in self._sessions.values()):
            raise FrontendError(
                "owned_worker_exit_unconfirmed",
                "An owned direct main-turn worker's exit was not confirmed before frontend shutdown.",
                500,
            )

    @staticmethod
    def _status(row: Mapping[str, Any]) -> dict[str, Any]:
        result = {k: row[k] for k in ("task_id", "kind", "process_status", "return_code") if k in row}
        if isinstance(row.get("registry"), Mapping):
            allowed = {"run_ref", "task_ref", "net_ref", "checkpoint_ref", "execution_status",
                       "enabled_transitions", "active_firings", "terminal_evidence_count",
                       "final_result_index_count", "actual_model_call_counts"}
            result["registry"] = {k: v for k, v in row["registry"].items() if k in allowed}
        observation = row.get("status_observation")
        if isinstance(observation, Mapping) and observation.get("owner_snapshot") == "unavailable":
            basis = observation.get("registry_basis")
            if ((basis == "same_call_prior_read" and bool(result.get("registry")))
                    or (basis == "unavailable" and "registry" not in result)):
                result["status_observation"] = {
                    "owner_snapshot": "unavailable", "registry_basis": basis,
                }
        return result


class FrontendGateway:
    """Bounded single-thread application owner; protocols never own a writer."""

    METHODS = frozenset({
        "configuration", "snapshot", "select_model",
        "create_session", "submit", "abort", "command",
        "selected_text_request_receipt",
    })

    def __init__(self, factory: Callable[[], Any], *, on_change: Callable[[], None] | None = None,
                 tick_interval: float = 0.2) -> None:
        self._factory, self._on_change = factory, on_change or (lambda: None)
        self._interval = tick_interval
        self._requests: queue.Queue[Any] = queue.Queue(maxsize=128)
        self._ready: Future[None] = Future()
        self._closing = threading.Event()
        self._shutdown_error: BaseException | None = None
        self._last = ""
        self._thread = threading.Thread(target=self._run, name="rpnh-frontend-owner", daemon=True)
        self._thread.start()
        try:
            self._ready.result(timeout=30)
        except BaseException:
            self._closing.set()
            raise

    def _changed(self, app: Any) -> None:
        self._changed_value(app.snapshot())

    def _changed_value(self, snapshot: Any) -> None:
        value = canonical(snapshot)
        if value != self._last:
            self._last = value
            self._on_change()

    def _run(self) -> None:
        app = None
        try:
            app = self._factory()
            self._changed(app)
            self._ready.set_result(None)
            next_tick = time.monotonic() + self._interval
            while not self._closing.is_set():
                # Observers may poll faster than the owner interval. Periodic
                # reconciliation must not depend on an empty request queue.
                if time.monotonic() >= next_tick:
                    app.tick()
                    self._changed(app)
                    next_tick = time.monotonic() + self._interval
                try:
                    item = self._requests.get(
                        timeout=max(0, next_tick - time.monotonic()))
                except queue.Empty:
                    continue
                if item is None:
                    break
                name, args, kwargs, result = item
                if not result.set_running_or_notify_cancel():
                    continue
                try:
                    value = getattr(app, name)(*args, **kwargs)
                    # The narrow selected request receipt is purely
                    # observational. Never immediately tick, project a snapshot,
                    # publish, or reset the existing periodic tick deadline.
                    if name != "selected_text_request_receipt":
                        # Reads and model selection do not advance execution.
                        # Periodic reconciliation remains an owner activity.
                        if name not in {"configuration", "snapshot", "select_model"}:
                            app.tick()
                            next_tick = time.monotonic() + self._interval
                        if name == "snapshot" and not args and not kwargs:
                            # This owner turn has already projected the full v1 view.
                            # Compare that observation, not a second immediate read.
                            # No result is reused across requests or periodic ticks.
                            self._changed_value(value)
                        else:
                            self._changed(app)
                except FrontendError as exc:
                    result.set_exception(exc)
                except Exception:
                    result.set_exception(FrontendError("application_error",
                        "RPNH rejected the operation; inspect its private Registry/owner state.", 500))
                else:
                    result.set_result(value)
        except BaseException as exc:
            if not self._ready.done():
                self._ready.set_exception(exc)
        finally:
            self._closing.set()
            if app is not None:
                try:
                    shutdown = getattr(app, "shutdown", None)
                    if shutdown is not None:
                        shutdown()
                except BaseException as exc:
                    self._shutdown_error = exc
                finally:
                    app.close()
            while True:
                try:
                    pending = self._requests.get_nowait()
                except queue.Empty:
                    break
                if pending is not None and not pending[3].done():
                    pending[3].set_exception(FrontendError("owner_stopped", "The frontend owner stopped.", 503))

    def call(self, name: str, *args: Any, **kwargs: Any) -> Any:
        if name not in self.METHODS:
            raise FrontendError("unsupported_operation", "Unsupported application operation.", 400)
        if self._closing.is_set() or not self._thread.is_alive():
            raise FrontendError("owner_stopped", "The frontend owner is unavailable.", 503)
        result: Future[Any] = Future()
        try:
            self._requests.put_nowait((name, args, kwargs, result))
        except queue.Full:
            raise FrontendError("owner_busy", "The application queue is full.", 503) from None
        try:
            return result.result(timeout=30)
        except FutureTimeout:
            result.cancel()
            raise FrontendError("outcome_pending", "Outcome pending. Retry only with the same identity.", 504) from None

    def close(self) -> None:
        self._closing.set()
        try:
            self._requests.put_nowait(None)
        except queue.Full:
            pass
        self._thread.join(timeout=35)
        if self._thread.is_alive():
            raise RuntimeError("RPNH frontend owner did not stop within the shutdown bound")
        if self._shutdown_error is not None:
            raise RuntimeError(str(self._shutdown_error)) from self._shutdown_error
