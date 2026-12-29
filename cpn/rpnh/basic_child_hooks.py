"""Opt-in, process-local observations of explicitly selected child Registries."""
from dataclasses import dataclass
import json
import sqlite3
from typing import Mapping

from .agent_tasks import agent_task_catalog
from .basic_terminal import terminal_text
from .basic_hooks import _SETTLEMENT, _check_manifest, _committed_event
from .registry._registry import _RegistryCore
from .registry.publication import _ref_payload, _version_from_payload
from .registry.resource_service import _ResourceServiceKernel
from .registry.run_authority import read_run_execution


_PUBLISHED = "object_version_published/v1"
_EVIDENCE = "run_terminal_evidence/v1"
_AUTHORITY = "run_execution_authority/v1"
_LOCAL_FAILURES = (OSError, RuntimeError, ValueError, TypeError, KeyError, sqlite3.Error)


def _ref(value):
    if not isinstance(value, Mapping) or set(value) != {"entity_type", "logical_id", "version_id"}:
        raise ValueError("selected Hook reference is unavailable")
    return _version_from_payload(value)


def _ref_text(value):
    if value is None:
        return "unknown"
    # A stage can preserve a known event even where a particular ref is absent.
    try:
        ref = _ref(value)
        return terminal_text(f"{ref.entity_type}/{ref.entity_id}/{ref.version_id}")
    except (TypeError, ValueError, KeyError):
        return "unknown"


def _native_run(core):
    raw = core.event_store.get_meta("native_run_ref")
    if raw is None:
        raise ValueError("selected Hook native run is unavailable")
    result = _ref(json.loads(raw))
    if result.entity_type != "native_run_identity/v1":
        raise ValueError("selected Hook native run is unavailable")
    return result


def _terminal_signal(event):
    if event.event_type != _PUBLISHED:
        return False
    kind = event.payload.get("object_type")
    if kind == _EVIDENCE:
        return True
    metadata = event.payload.get("metadata")
    return kind == _AUTHORITY and isinstance(metadata, Mapping) and metadata.get("status") == "terminal"


def _publication(event, kind, self_key):
    p = event.payload
    ref = _ref({"entity_type": p["object_type"], "logical_id": p["logical_id"],
                "version_id": p["version_id"]})
    metadata = p["metadata"]
    if (not isinstance(metadata, Mapping) or ref.entity_type != kind
            or event.aggregate_type != kind or event.aggregate_id != str(ref.entity_id)
            or _ref(metadata[self_key]) != ref):
        raise ValueError("selected Hook terminal publication identity is unavailable")
    return ref, metadata


@dataclass(slots=True)
class _Source:
    task_id: str
    core: object
    run_ref: object
    after: int
    paused: bool = False
    # The source is selected at its existing head; no initial generation read.
    # A later validated terminal can establish a generation, never a rebind.
    generation: int | None = None

    @classmethod
    def attach(cls, handle, task_id):
        core = _RegistryCore(handle.run_dir, create=False, read_only=True,
                             catalog=agent_task_catalog())
        return cls(task_id, core, _native_run(core), core.event_store.max_ordinal())

    def _prefix(self, event):
        return (f"task={terminal_text(self.task_id)} "
                f"native_task={terminal_text(event.task_id)} "
                f"branch={terminal_text(event.branch_id)} "
                f"event={terminal_text(event.event_id)} ordinal={event.ordinal} "
                f"transaction={terminal_text(event.transaction_id)}")

    def _stage(self, event):
        p = event.payload
        outcome = p.get("business_outcome")
        # The envelope does not establish a current execution generation.
        return ("Hook group settlement " + self._prefix(event)
                + f" firing_ref={_ref_text(p.get('transition_firing_ref'))}"
                + f" operation_result_ref={_ref_text(p.get('operation_result_ref'))}"
                + f" successor_checkpoint_ref={_ref_text(p.get('successor_checkpoint_ref'))}"
                + f" operation_outcome={terminal_text(outcome) if isinstance(outcome, str) else 'unknown'}"
                + " generation=unknown registered_stage_only result_body_verified=false"
                  " business_review=false adoption=unknown")

    def _terminal(self, first, signals, commit):
        prefix = ("Hook group terminal signal " + self._prefix(first)
                  + f" commit_ordinal={commit.ordinal}")
        def unknown(reason):
            return (prefix + " current_terminal=unknown reason=" + reason
                    + " result_body_verified=false business_review=false adoption=unknown")
        # Only use publication facts actually obtained in this canonical delta.
        # One closing transaction gives one current-reader opportunity.
        evidence = [e for e in signals if e.payload.get("object_type") == _EVIDENCE]
        authority = [e for e in signals if e.payload.get("object_type") == _AUTHORITY]
        if len(evidence) != 1 or len(authority) != 1:
            return unknown("closure_signal_incomplete")
        e, a = evidence[0], authority[0]
        try:
            er, ed = _publication(e, _EVIDENCE, "terminal_evidence_ref")
            ar, ad = _publication(a, _AUTHORITY, "run_execution_authority_ref")
            run = _ref(ad["run_ref"])
            task = _ref(ad["task_ref"])
            if (ad["status"] != "terminal" or _ref(ad["terminal_evidence_ref"]) != er
                    or _ref(ed["run_ref"]) != run or run != self.run_ref
                    or task.entity_id != self.core.task_id):
                return unknown("signal_identity_not_current_source")
            result = _ref(ed["terminal_result_ref"])
            checkpoint = _ref(ed["final_checkpoint_ref"])
            index = _ref(ed["final_result_index_ref"])
            occurrence = _ref(ed["terminal_occurrence_ref"])
            if _ref(ad["latest_checkpoint_ref"]) != checkpoint:
                return unknown("signal_closure_identity_unavailable")
            gen = ad.get("execution_generation")
            if gen is not None and (type(gen) is not int or gen < 0):
                return unknown("signal_generation_unavailable")
            if self.generation is not None and gen is not None and gen != self.generation:
                # Actual new generation needs an explicit user selection again.
                self.paused = True
                return unknown("generation_changed_reselect")
        except (TypeError, ValueError, KeyError):
            return unknown("signal_identity_unavailable")
        # Expected run/task are actual refs from the bound source and event.
        # Read once, compare the expected terminal/authority on the same
        # returned cut. A later terminal is not evidence for this old event.
        read = read_run_execution(self.core, _ResourceServiceKernel(self.core),
                                  expected_run_ref=run, expected_task_ref=task)
        terminal = read.terminal
        if (terminal is None or read.status != "terminal" or read.authority_ref != ar
                or terminal.evidence_ref != er or read.run_ref != run or read.task_ref != task
                or terminal.result_ref != result or terminal.checkpoint_ref != checkpoint
                or terminal.index_ref != index or terminal.occurrence_ref != occurrence
                or terminal.run_outcome != ed.get("run_outcome")
                or read.cut.physical_head < commit.ordinal
                or (gen is not None and read.execution_generation != gen)):
            return unknown("not_matched_to_current_terminal")
        if self.generation is not None and read.execution_generation != self.generation:
            self.paused = True
            return unknown("generation_changed_reselect")
        line = (prefix + f" current_terminal=confirmed_metadata"
                f" run_ref={_ref_text(_ref_payload(read.run_ref))}"
                f" task_ref={_ref_text(_ref_payload(read.task_ref))}"
                f" generation={terminal_text(read.execution_generation)}"
                f" evidence_ref={_ref_text(_ref_payload(terminal.evidence_ref))}"
                f" result_ref={_ref_text(_ref_payload(terminal.result_ref))}"
                f" outcome={terminal_text(terminal.run_outcome)}"
                f" current_cut={read.cut.physical_head}"
                " result_body_verified=false business_review=false physical_exit=unknown adoption=unknown")
        read.cut.assert_unchanged(self.core)
        self.generation = read.execution_generation
        return line

    def observe(self, pending):
        if self.paused:
            return
        store = self.core.event_store
        head = store.max_ordinal()
        if head < self.after:
            raise RuntimeError("selected Hook head moved backward")
        if head == self.after:
            return
        events = store.canonical_events(after_ordinal=self.after, through_ordinal=head)
        relevant = tuple(e for e in events if e.task_id == self.core.task_id
                         and e.branch_id == self.core.branch_id
                         and (e.event_type == _SETTLEMENT or _terminal_signal(e)))
        if relevant and _native_run(self.core) != self.run_ref:
            raise RuntimeError("selected Hook native source changed")
        signals = {}
        for e in relevant:
            if _terminal_signal(e):
                signals.setdefault(e.transaction_id, []).append(e)
        commits = {}
        emitted_terminal = set()
        for e in relevant:
            if self.paused:
                break
            label = "settlement" if e.event_type == _SETTLEMENT else "terminal"
            if label == "terminal" and e.transaction_id in emitted_terminal:
                continue
            if label == "terminal":
                emitted_terminal.add(e.transaction_id)
            commit = _committed_event(store, e, head, commits, label)
            if commit.branch_id != e.branch_id:
                raise RuntimeError("selected Hook transaction scope changed")
            if label == "settlement":
                pending.append(self._stage(e))
            else:
                # Verify the other signal(s) precede the same exact commit too,
                # using the already acquired transaction facts, no new query.
                same = signals[e.transaction_id]
                for signal in same:
                    _committed_event(store, signal, head, commits, "terminal")
                try:
                    pending.append(self._terminal(e, same, commit))
                except _LOCAL_FAILURES:
                    pending.append("Hook group terminal signal " + self._prefix(e)
                                   + f" commit_ordinal={commit.ordinal} current_terminal=unknown"
                                     " result_body_verified=false business_review=false adoption=unknown")
                    raise
        if not self.paused:
            self.after = head


class SelectedChildHooks:
    """One Basic input window, current owner, selected roots; no durable delivery."""

    def __init__(self, session, manifest, task_ids, idle):
        session._assert_owner_lease()
        _check_manifest(manifest)
        self._session = session
        self._controller = session.task_control
        self._sources = []
        self._idle = idle
        self._shared_failed = False
        self._pending = []
        seen_roots = set()
        # Only the explicit user selection, no controller list or discovery.
        for task_id in task_ids:
            try:
                handle = self._controller.get(task_id)
                if handle.run_dir in seen_roots:
                    raise ValueError("selected Hook root is already selected")
                source = _Source.attach(handle, task_id)
                seen_roots.add(handle.run_dir)
                self._sources.append(source)
            except _LOCAL_FAILURES as exc:
                self._pending.append(f"Hook group task={terminal_text(task_id)} not_attached "
                                     f"current=unknown error={terminal_text(type(exc).__name__)}")
        self.selected_count = len(task_ids)

    @property
    def count(self):
        return len(self._sources)

    @property
    def idle_active(self):
        return self._idle and not self._shared_failed and any(not s.paused for s in self._sources)

    def pause_idle(self):
        self._idle = False

    def close(self):
        self._sources.clear()
        self._pending.clear()
        self.pause_idle()

    def pending_notices(self):
        return tuple(self._pending)

    def poll_idle(self):
        # Reuse the current original Owner assertion once for the entire
        # selected window, no acquired second lease or per-row probe.
        if self._shared_failed:
            raise RuntimeError("selected Hook owner unavailable; detach before selecting again")
        if not self._pending and not any(not source.paused for source in self._sources):
            return ()
        try:
            self._session._assert_owner_lease()
            if self._session.task_control is not self._controller:
                raise RuntimeError("selected Hook owner controller changed")
        except _LOCAL_FAILURES:
            self._shared_failed = True
            self.pause_idle()
            raise
        for source in self._sources:
            if source.paused:
                continue
            try:
                source.observe(self._pending)
            except _LOCAL_FAILURES as exc:
                source.paused = True
                self._pending.append(f"Hook group task={terminal_text(source.task_id)} paused "
                                     f"current=unknown error={terminal_text(type(exc).__name__)}")
        return tuple(self._pending)

    def ack_idle(self):
        # In-memory display acknowledgement, not a receipt or durable delivery.
        self._pending.clear()
