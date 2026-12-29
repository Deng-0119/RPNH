"""Explicit selected current recovery metadata; not an execution or recovery grant."""
from __future__ import annotations

import json
import sqlite3
import subprocess

from .registry.identities import TypedId
from .registry.models import VersionRef
from .registry.publication import _ref_payload, _version_from_payload
from .registry.module_execution import active_module_firings
from .task_control import _DetachedProcess
from .process_identity import ProcessIdentityUnavailable

# Current registered provider-attempt lifecycle, not a new state machine.
_PREFIX = "provider_attempt_"
_LIFECYCLE = tuple(_PREFIX + name for name in (
    "reserved/v1", "dispatch_started/v1", "dispatch_started/v2",
    "submission_permitted/v1", "submission_permitted/v2",
    "submission_not_permitted/v1", "submission_observed/v1",
    "submission_unknown/v1", "proven_not_submitted/v1", "proven_submitted/v1",
    "cancelled_before_submission/v1", "cancelled_before_submission/v2",
    "completed/v1", "failed/v1", "cancelled_after_submission/v1",
    "outcome_unknown/v1", "reconciled_completed/v1", "reconciled_failed/v1",
    "reconciled_cancelled_after_submission/v1", "owner_interrupted/v1",
    "host_closed/v1"))
_CLOSED = frozenset(_PREFIX + name for name in (
    "submission_not_permitted/v1", "proven_not_submitted/v1",
    "cancelled_before_submission/v1", "cancelled_before_submission/v2",
    "completed/v1", "failed/v1", "cancelled_after_submission/v1",
    "reconciled_completed/v1", "reconciled_failed/v1",
    "reconciled_cancelled_after_submission/v1", "owner_interrupted/v1",
    "host_closed/v1"))
_PERMITS = frozenset((_PREFIX + "submission_permitted/v1",
                      _PREFIX + "submission_permitted/v2"))
_EXPECTED = (OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError,
             sqlite3.Error)


def _need(condition):
    if not condition:
        raise ValueError("selected recovery metadata is not established")


def _endpoint(ref):
    # Registry relation endpoints use entity_id, not object payload logical_id.
    return {"entity_type": ref.entity_type, "entity_id": str(ref.entity_id),
            "version_id": str(ref.version_id)}


def _parse_endpoint(value):
    _need(set(value) == {"entity_type", "entity_id", "version_id"})
    return VersionRef(value["entity_type"], TypedId.parse(value["entity_id"]),
                      TypedId.parse(value["version_id"]))


def _event_fact(event):
    return {"event_id": str(event.event_id), "event_type": event.event_type,
            "ordinal": event.ordinal}


def _process(handle):
    # Exactly one optional observation, distinct from the Registry cut.
    result = {"window": "independent_process_observation",
              "status": "unknown", "actual_exit_code": None}
    if handle.launch_state == "pending":
        return {**result, "status": "pending"}
    process = handle.process
    if not isinstance(process, (_DetachedProcess, subprocess.Popen)):
        return result
    try:
        value = process.poll()
    except ProcessIdentityUnavailable:
        return {**result, "status": "identity_unavailable"}
    except _EXPECTED:
        return result
    if isinstance(process, _DetachedProcess):
        if value is None:
            return {**result, "status": "identity_matching_at_observation"}
        if value == 1:
            return {**result, "status": "identity_no_longer_matches"}
        return result
    if value is None:
        return {**result, "status": "native_process_live_at_observation"}
    if type(value) is int:
        return {**result, "status": "native_process_exited",
                "actual_exit_code": value}
    return result


def _scope_event(event, core, firing, invocation, view, cut):
    # Several current writers omit round/net envelope fields. Check them
    # when actually supplied, never fill absence from an expected identity.
    _need(event is not None and type(event.ordinal) is int
          and event.ordinal <= cut.physical_head
          and event.task_id == core.task_id and event.branch_id == core.branch_id
          and event.task_round_id in (None, firing.task_round_ref.entity_id)
          and event.net_instance_id in (None, firing.net_ref.entity_id)
          and event.producer_invocation_id == invocation.entity_id
          and ("event", str(event.event_id)) in view.temporary_members
          and ("transaction", str(event.transaction_id)) in view.temporary_members)


def _publication(store, row, core, firing, invocation, view, cut):
    _need(("object", str(row["version_id"])) in view.temporary_members)
    event = store.event_by_id(TypedId.parse(str(row["published_event_id"]), expected="event"))
    _scope_event(event, core, firing, invocation, view, cut)
    _need(event.event_type == "object_version_published/v1"
          and event.aggregate_id == str(row["logical_id"])
          and str(event.transaction_id) == str(row["transaction_id"])
          and event.payload.get("logical_id") == str(row["logical_id"])
          and event.payload.get("version_id") == str(row["version_id"])
          and event.payload.get("object_type") == row["object_type"])
    return event


def _binding(core, kernel, read, firing):
    cut = read.cut
    store = core.event_store
    _need(firing.task_ref == read.task_ref
          and firing.verified_at_head.ordinal == cut.physical_head
          and firing.verified_at_head.writer_fencing_epoch == cut.writer_epoch)
    admission = kernel._exact_object(firing.firing_admission_ref,
                                     expected_type="firing_admission/v1").metadata
    invocation = _version_from_payload(admission["invocation_ref"])
    lease = _version_from_payload(admission["operation_execution_lease_ref"])
    _need(invocation.entity_type == "invocation/v1"
          and lease.entity_type == "operation_execution_lease/v1"
          and admission.get("firing_admission_ref") == _ref_payload(firing.firing_admission_ref)
          and admission.get("transition_firing_ref") == _ref_payload(firing.transition_firing_ref)
          and admission.get("admission_marking_checkpoint_ref")
              == _ref_payload(firing.admission_marking_checkpoint_ref))
    lease_metadata = kernel._exact_object(lease, expected_type=lease.entity_type).metadata
    _need(lease_metadata.get("operation_execution_lease_ref") == _ref_payload(lease)
          and lease_metadata.get("invocation_ref") == _ref_payload(invocation))
    view = store.provisional_observation_view(
        firing_version_id=firing.transition_firing_ref.version_id,
        invocation_version_id=invocation.version_id)
    # The preceding existing active helper returned the exact root, but the
    # diagnostics view alone also accepts retained closed roots.
    root = store.firing_publication_row(firing.transition_firing_ref.version_id)
    _need(root is not None and root["state"] == "PROVISIONAL"
          and root["firing_logical_id"] == str(firing.transition_firing_ref.entity_id)
          and root["invocation_logical_id"] == str(invocation.entity_id)
          and root["invocation_version_id"] == str(invocation.version_id)
          and root["net_version_id"] == str(firing.net_ref.version_id)
          and root["operation_binding_version_id"] == str(firing.operation_binding_ref.version_id)
          and root["admission_checkpoint_version_id"] == str(firing.admission_marking_checkpoint_ref.version_id)
          and root["opened_transaction_id"] == view.opened_transaction_id
          and ("object", str(firing.firing_admission_ref.version_id)) in view.temporary_members
          and ("object", str(invocation.version_id)) in view.temporary_members
          and ("object", str(lease.version_id)) in view.temporary_members)
    candidates = []
    for row in store.relation_rows_for_version(
            invocation.version_id, relation_type="derived_from", endpoint="source"):
        target_payload = json.loads(row["target_json"])
        if target_payload.get("entity_type") == "run_execution_authority/v1":
            candidates.append((row, target_payload))
    _need(len(candidates) == 1)
    row, target_payload = candidates[0]
    target = _parse_endpoint(target_payload)
    source = json.loads(row["source_json"])
    event = store.event_by_id(TypedId.parse(str(row["published_event_id"]), expected="event"))
    _scope_event(event, core, firing, invocation, view, cut)
    _need(source == _endpoint(invocation)
          and str(row["transaction_id"]) == view.opened_transaction_id
          and str(event.transaction_id) == view.opened_transaction_id
          and ("relation", str(row["relation_id"])) in view.temporary_members
          and event.event_type == "relation_published/v1"
          and event.payload.get("relation_id") == row["relation_id"]
          and event.payload.get("relation_type") == "derived_from"
          and event.payload.get("source") == source
          and event.payload.get("target") == target_payload)
    authority = kernel._exact_object_for_view(cut.view, target,
                                               expected_type=target.entity_type).metadata
    _need(authority.get("run_execution_authority_ref") == _ref_payload(target)
          and authority.get("run_ref") == _ref_payload(read.run_ref)
          and authority.get("task_ref") == _ref_payload(read.task_ref)
          and type(authority.get("execution_generation")) is int)
    same = authority["execution_generation"] == read.execution_generation
    return invocation, lease, view, target, event, same


def _attempt(core, kernel, read, firing, invocation, lease, view, row):
    store, cut = core.event_store, read.cut
    _need(row["object_type"] == "provider_attempt_spec/v1"
          and row["producer_invocation_id"] == str(invocation.entity_id))
    publication = _publication(store, row, core, firing, invocation, view, cut)
    attempt = VersionRef(row["object_type"], TypedId.parse(row["logical_id"]),
                         TypedId.parse(row["version_id"]))
    spec = json.loads(row["metadata_json"])
    call = _version_from_payload(spec["llm_call_ref"])
    _need(call.entity_type == "llm_call_spec/v2"  # other protocols remain unknown
          and spec.get("provider_attempt_ref") == _ref_payload(attempt)
          and spec.get("provider_attempt_id") == str(attempt.entity_id)
          and spec.get("provider_attempt_version_id") == str(attempt.version_id)
          and spec.get("invocation_ref") == _ref_payload(invocation)
          and spec.get("invocation_id") == str(invocation.entity_id)
          and spec.get("invocation_version_id") == str(invocation.version_id)
          and spec.get("llm_call_id") == str(call.entity_id)
          and spec.get("llm_call_version_id") == str(call.version_id)
          and spec.get("operation_binding_ref") == _ref_payload(firing.operation_binding_ref))
    call_row = store.object_row(call.version_id)
    _need(call_row is not None and call_row["object_type"] == call.entity_type
          and call_row["logical_id"] == str(call.entity_id)
          and call_row["producer_invocation_id"] == str(invocation.entity_id))
    _publication(store, call_row, core, firing, invocation, view, cut)
    call_doc = json.loads(call_row["metadata_json"])
    _need(call_doc.get("llm_call_ref") == _ref_payload(call)
          and call_doc.get("invocation_ref") == _ref_payload(invocation)
          and call_doc.get("operation_binding_ref") == _ref_payload(firing.operation_binding_ref))
    events = []
    seen = set()
    for event in store.list_events_by_aggregate(str(attempt.entity_id), event_types=_LIFECYCLE):
        if event.ordinal is not None and event.ordinal > cut.physical_head:
            continue  # final cut fence withdraws the current projection
        _scope_event(event, core, firing, invocation, view, cut)
        payload = event.payload
        _need(event.aggregate_id == str(attempt.entity_id)
              and event.aggregate_type == "provider_attempt"
              and event.event_type in _LIFECYCLE
              and str(event.event_id) not in seen)
        if "provider_attempt_version_id" in payload:
            _need(payload["provider_attempt_version_id"] == str(attempt.version_id))
        elif "provider_attempt_ref" not in payload:
            # Ordinary v2 completed facts use the observed event and exact
            # response version, not an invented provider_attempt_version_id.
            _need(event.event_type == _PREFIX + "completed/v1")
        # Existing schema revisions do not all carry all links.
        for name, value in (
                ("provider_attempt_id", str(attempt.entity_id)),
                ("provider_attempt_ref", _ref_payload(attempt)),
                ("llm_call_ref", _ref_payload(call)),
                ("invocation_ref", _ref_payload(invocation)),
                ("operation_execution_lease_ref", _ref_payload(lease)),
                ("operation_binding_ref", _ref_payload(firing.operation_binding_ref))):
            if name in payload:
                _need(payload[name] == value)
        seen.add(str(event.event_id))
        events.append(event)
    events.sort(key=lambda e: e.ordinal)
    _need(bool(events) and events[0].event_type == _PREFIX + "reserved/v1"
          and events[0].transaction_id == publication.transaction_id)
    latest = events[-1]
    permits = [e for e in events if e.event_type in _PERMITS]
    observed = [e for e in events if e.event_type == _PREFIX + "submission_observed/v1"]
    _need(len(permits) <= 1 and len(observed) <= 1)
    if observed:
        _need(bool(permits) and permits[0].ordinal < observed[0].ordinal)
    for event in events:
        if event.event_type == _PREFIX + "completed/v1":
            _need(len(observed) == 1 and observed[0].ordinal < event.ordinal
                  and event.payload.get("response_observed_event_id") == str(observed[0].event_id)
                  and event.payload.get("response_version_id")
                      == observed[0].payload.get("response_resource_ref", {}).get("resource_version_id")
                  and isinstance(event.payload.get("response_version_id"), str))
    owner_submission = None
    if latest.event_type == _PREFIX + "owner_interrupted/v1":
        value = latest.payload.get("submission_state")
        if (value in ("not_submitted", "submission_unknown")
                or (value == "response_complete" and observed)):
            owner_submission = value
    known_id = None
    if observed and "external_request_id" in observed[0].payload:
        value = observed[0].payload["external_request_id"]
        known_id = bool(value) if value is None or isinstance(value, str) else None
    registration = ("registered_raw_return_metadata" if observed else
                    "permitted_no_registered_return" if permits else
                    "no_registered_permit_at_observed_cut")
    return {"status": "observed", "attempt_ref": _ref_payload(attempt),
            "call_ref": _ref_payload(call), "latest_event": _event_fact(latest),
            "permit": _event_fact(permits[0]) if permits else None,
            "registered_return": _event_fact(observed[0]) if observed else None,
            "response_registration": registration,
            "attempt_closed": latest.event_type in _CLOSED,
            "owner_recorded_submission_state": owner_submission,
            "external_request_id_known": known_id,
            "same_attempt_retrieval": "not_established",
            "external_effect": "unknown"}


def _member(core, kernel, read, firing):
    invocation, lease, view, authority, event, same = _binding(core, kernel, read, firing)
    result = {"firing_ref": _ref_payload(firing.transition_firing_ref),
              "invocation_ref": _ref_payload(invocation),
              "admission_authority_ref": _ref_payload(authority),
              "admission_relation_event": _event_fact(event),
              "generation_binding": "current" if same else "different_generation",
              "scope": "physical_provisional_not_canonical_business",
              "direct_attempts": [], "complete": False}
    if not same:
        return {**result, "status": "historical_generation_only"}
    rows = core.event_store.object_rows_by_producer(
        invocation.entity_id, object_types=("provider_attempt_spec/v1",))
    for row in rows:
        try:
            result["direct_attempts"].append(
                _attempt(core, kernel, read, firing, invocation, lease, view, row))
        except _EXPECTED:
            result["direct_attempts"].append({"status": "unavailable"})
    complete = all(x["status"] == "observed" for x in result["direct_attempts"])
    result.update(complete=complete, status=("observed" if complete else "partial"),
                  direct_scope=("no_direct_registered_attempt_in_observed_scope"
                                if not rows else "direct_invocation_only"))
    return result


def _base_cut(core, read):
    return {"task_ref": _ref_payload(read.task_ref), "run_ref": _ref_payload(read.run_ref),
            "branch_id": core.branch_id, "authority_ref": _ref_payload(read.authority_ref),
            "checkpoint_ref": _ref_payload(read.checkpoint_ref),
            "execution_generation": read.execution_generation,
            "registry_status": read.status, "physical_head": read.cut.physical_head,
            "writer_epoch": read.cut.writer_epoch}


def unavailable():
    return {"availability": "unavailable", "complete": False, "current": None,
            "base_cut": None, "base_cut_current": None, "process": None,
            "active_firings": [], "active_scope": "unknown"}


def project(handle, core, kernel, read):
    # A common cut failure withdraws new current claims; previous original
    # base and independent process observation remain visible separately.
    result = unavailable()
    result.update(base_cut=_base_cut(core, read), process=_process(handle))
    terminal = read.terminal is not None
    if terminal:
        result.update(availability="available", complete=True,
                      active_scope="not_needed_terminal")
    else:
        try:
            checkpoint = kernel._exact_object_for_view(
                read.cut.view, read.checkpoint_ref, expected_type="marking_checkpoint/v1").metadata
            _need(checkpoint.get("marking_checkpoint_ref") == _ref_payload(read.checkpoint_ref))
            net = _version_from_payload(checkpoint["net_instance_ref"])
            _need(net.entity_type == "net_instance/v1")
            # Old helper verifies the whole tuple first; failure has no partial.
            active = active_module_firings(core, net, require_current_writer=False)
            for firing in active:
                try:
                    result["active_firings"].append(_member(core, kernel, read, firing))
                except _EXPECTED:
                    result["active_firings"].append({
                        "firing_ref": _ref_payload(firing.transition_firing_ref),
                        "status": "unavailable", "generation_binding": "unknown",
                        "complete": False})
            complete = all(x["complete"] for x in result["active_firings"])
            result.update(availability="available" if complete else "partial",
                          complete=complete,
                          active_scope=("current_adopted_net_returned_members"
                                        if active else "no_current_active_firings_at_cut"))
        except _EXPECTED:
            result.update(availability="unavailable", complete=False,
                          active_scope="current_active_unknown", active_firings=[])
    try:
        read.cut.assert_unchanged(core)
    except _EXPECTED:
        result.update(availability="unavailable", complete=False, current=False,
                      base_cut_current=False, active_scope="no_same_cut", active_firings=[])
    else:
        result.update(current=(True if result["availability"] != "unavailable" else None),
                      base_cut_current=True)
    # Decision aids are descriptive only; original Owner retains authority.
    if not result["current"] or result["availability"] == "unavailable":
        result["existing_options"] = ["keep_existing_attempt", "current_recovery_evidence_unavailable"]
    elif terminal:
        result["existing_options"] = ["original_authorized_terminal_audit_or_result"]
    elif read.status == "stopped_by_owner":
        result["existing_options"] = ["original_owner_resume_if_appropriate",
                                      "keep_existing_attempt"]
    else:
        result["existing_options"] = ["keep_existing_attempt_no_automatic_resubmission",
            "original_owner_checkpoints_and_explicit_reopen_is_new_generation_not_old_receipt"]
    return result
