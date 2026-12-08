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
            if event.transaction_id not in commits:
                facts = self._store.list_events_by_transaction(str(event.transaction_id))
                commit = tuple(f for f in facts if f.event_type == _COMMIT and
                               f.task_id == event.task_id and f.ordinal <= head)
                if len(commit) != 1 or not facts or facts[-1] != commit[0]:
                    raise RuntimeError("Hook settlement is missing its exact transaction commit")
                commits[event.transaction_id] = commit[0].ordinal
            if event.ordinal >= commits[event.transaction_id]:
                raise RuntimeError("Hook settlement does not precede its transaction commit")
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

    @property
    def idle_active(self):
        return self._observer is not None and self._idle

    def pause_idle(self):
        self._idle = False

    def close(self):
        self._task_id = None
        self._observer = None
        self._idle = False
        self._pending.clear()

    def poll_idle(self):
        if self._observer is not None:
            self._pending.extend(
                ("Hook settlement "
                 f"task={terminal_text(self._task_id)} event={terminal_text(row.event_id)} "
                 f"ordinal={row.ordinal} transaction={terminal_text(row.transaction_id)} "
                 f"firing_version={terminal_text(row.payload['transition_firing_ref']['version_id'])}")
                for row in self._observer.read_new())
        return tuple(self._pending)

    def ack_idle(self):
        self._pending.clear()

    def command(self, session, task_id, payload):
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
        project = Path.cwd().resolve()
        relative = Path(parts[0])
        manifest = (project / relative).resolve(strict=True)
        if relative.is_absolute() or not manifest.is_relative_to(project):
            raise ValueError("Hook manifest must be inside this project")
        with manifest.open("rb") as stream:
            config = tomllib.load(stream)
        # No custom code, path loading, dispatch table, or other actions.
        if config != {"settlement": "terminal-notice"}:
            raise ValueError('select settlement = "terminal-notice" in the Hook manifest')
        core = _RegistryCore(handle.run_dir, create=False, read_only=True, catalog=agent_task_catalog())
        self._observer = SettlementObserver(core)
        self._task_id = task_id
        self._idle = idle
        print("Hooks attached at current Registry head; existing settlements are not replayed", flush=True)
