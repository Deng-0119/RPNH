"""An opt-in Basic view of newly committed facts in one child TaskControl run."""
from dataclasses import dataclass, field
from pathlib import Path
import shlex
import time
import tomllib

from .agent_tasks import agent_task_catalog
from .basic_terminal import terminal_text
from .registry._registry import _RegistryCore

_SETTLEMENT = "transition_firing_settled/v1"
_COMMIT = "transaction_committed/v1"


def _committed_event(store, event, head, commits, label):
    if event.transaction_id not in commits:
        facts = store.list_events_by_transaction(str(event.transaction_id))
        commit = tuple(f for f in facts if f.event_type == _COMMIT and
                       f.task_id == event.task_id and f.ordinal <= head)
        if len(commit) != 1 or not facts or facts[-1] != commit[0]:
            raise RuntimeError(f"Hook {label} is missing its exact transaction commit")
        commits[event.transaction_id] = commit[0]
    committed = commits[event.transaction_id]
    if event.ordinal >= committed.ordinal:
        raise RuntimeError(f"Hook {label} does not precede its transaction commit")
    return committed


def _check_manifest(path):
    project = Path.cwd().resolve()
    relative = Path(path)
    manifest = (project / relative).resolve(strict=True)
    if relative.is_absolute() or not manifest.is_relative_to(project):
        raise ValueError("Hook manifest must be inside this project")
    with manifest.open("rb") as stream:
        config = tomllib.load(stream)
    # No custom code, path loading, dispatch table, or other actions.
    if config != {"settlement": "terminal-notice"}:
        raise ValueError('select settlement = "terminal-notice" in the Hook manifest')


class SettlementObserver:
    def __init__(self, core):
        if not core.read_only:
            raise ValueError("Hook needs a read-only Task Registry")
        self._core = core
        self._store = core.event_store
        self._after = self._store.max_ordinal()

    def read_new(self):
        head = self._store.max_ordinal()
        if head < self._after:
            raise RuntimeError("Hook Registry head moved backward; detach before rebinding")
        if head == self._after:
            return ()
        rows = []
        commits = {}
        for event in self._store.canonical_events(after_ordinal=self._after, through_ordinal=head):
            if event.event_type != _SETTLEMENT or event.task_id != self._core.task_id:
                continue
            _committed_event(self._store, event, head, commits, "settlement")
            rows.append(event)
        # A read view, not durable delivery. No replay on new attachment.
        self._after = head
        return tuple(rows)


@dataclass(slots=True)
class BasicHooks:
    _task_id: str | None = None
    _observer: SettlementObserver | None = None
    _idle: bool = False
    _pending: list[str] = field(default_factory=list)
    _group: object | None = None

    @property
    def group_selected(self):
        return self._group is not None

    @property
    def idle_active(self):
        if self._group is not None:
            return self._group.idle_active
        return self._observer is not None and self._idle

    def pause_idle(self):
        if self._group is not None:
            self._group.pause_idle()
            return
        self._idle = False

    def close(self):
        if self._group is not None:
            self._group.close()
            self._group = None
        self._task_id = None
        self._observer = None
        self._idle = False
        self._pending.clear()

    def poll_idle(self):
        if self._group is not None:
            return self._group.poll_idle()
        if self._observer is not None:
            self._pending.extend(
                ("Hook settlement "
                 f"task={terminal_text(self._task_id)} event={terminal_text(row.event_id)} "
                 f"ordinal={row.ordinal} transaction={terminal_text(row.transaction_id)} "
                 f"firing_version={terminal_text(row.payload['transition_firing_ref']['version_id'])}")
                for row in self._observer.read_new())
        return tuple(self._pending)

    def ack_idle(self):
        if self._group is not None:
            self._group.ack_idle()
            return
        self._pending.clear()

    def group_command(self, session, payload):
        parts = shlex.split(payload or "")
        if parts in (["poll"], ["off"]):
            if self._group is None:
                raise ValueError("no selected child Hook group")
            if parts == ["off"]:
                self.close()
                print("Hooks group detached")
                return
            rows = self.poll_idle()
            for row in rows:
                print(row, flush=True)
            self.ack_idle()
            print(f"Hooks group displayed: {len(rows)}", flush=True)
            return
        if not parts or parts[0] != "watch":
            raise ValueError("usage: /hooks watch MANIFEST ID1 ID2 [ID ...] [--idle] | /hooks poll|off")
        idle = parts[-1] == "--idle"
        selected = parts[1:-1] if idle else parts[1:]
        if len(selected) < 3 or len(set(selected[1:])) != len(selected[1:]):
            raise ValueError("select a manifest and at least two distinct child task IDs")
        if self._group is not None or self._observer is not None:
            raise ValueError("detach the current Hook before selecting a child group")
        # The constructor checks the actual Owner before the project manifest
        # and any selected Registry are read.
        from .basic_child_hooks import SelectedChildHooks
        self._group = SelectedChildHooks(session, selected[0], selected[1:], idle)
        print(f"Hooks group attached {self._group.count}/{self._group.selected_count}"
              " at current Registry heads; existing events are not replayed", flush=True)
        for row in self._group.pending_notices():
            print(row, flush=True)
        self._group.ack_idle()

    def command(self, session, task_id, payload):
        if self._group is not None:
            raise ValueError("detach the current child group with /hooks off first")
        parts = shlex.split(payload or "")
        if parts in (["off"], ["poll"]) or (len(parts) == 2 and parts[0] == "wait"):
            if self._observer is None or self._task_id != task_id:
                raise ValueError("no Hook selected for this task")
            if parts == ["off"]:
                self.close()
                print("Hooks detached")
                return
            budget = 0 if parts[0] == "poll" else int(parts[1])
            if parts[0] == "wait" and not 1 <= budget <= 60:
                raise ValueError("Hook wait: enter 1–60 seconds")
            deadline = time.monotonic() + budget
            while True:
                rows = self.poll_idle()
                left = deadline - time.monotonic()
                if rows or left <= 0:
                    break
                time.sleep(min(0.5, left))
            for row in rows:
                print(row)
            self.ack_idle()
            print(f"Hooks delivered: {len(rows)}", flush=True)
            return

        idle = len(parts) == 2 and parts[1] == "--idle"
        if not (len(parts) == 1 or idle) or parts[0] in {"wait", "poll", "off"}:
            raise ValueError("usage: /task ID hooks {MANIFEST [--idle]|poll|wait SECONDS|off}")
        if self._observer is not None:
            raise ValueError("detach the current task Hook before selecting another")
        session._assert_owner_lease()
        # Match Basic's task/status authority: the original controller chooses
        # the task's directory; no arbitrary Registry path comes from the plan.
        handle = session.task_control.get(task_id)
        _check_manifest(parts[0])
        core = _RegistryCore(handle.run_dir, create=False, read_only=True, catalog=agent_task_catalog())
        self._observer = SettlementObserver(core)
        self._task_id = task_id
        self._idle = idle
        print("Hooks attached at current Registry head; existing settlements are not replayed", flush=True)
