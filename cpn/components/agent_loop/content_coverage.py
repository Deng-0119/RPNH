"""Exact read_file body coverage in submitted logical requests, not wire/use.

Only a trusted HOST may supply the original Registry snapshot and reader. This
module is a pure evidence checker, not an authority constructor or actor API.
All offsets count Python Unicode codepoints, matching Workspace._decoded_read.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import json
from typing import Callable

from cpn.rpnh.agent_result_inspection import _submission
from cpn.rpnh.registry.schema_catalog import canonical_json


_TYPES = (
    "invocation/v1", "agent_loop/v1", "agent_action/v2",
    "llm_call_spec/v2", "llm_invocation_spec/v1",
    "provider_attempt_spec/v1", "resource_delivery/v1",
    "delivery_boundary_receipt/v1", "resource_version/v1",
)


def _plain(value):
    """Copy Core's immutable MappingProxy/tuple snapshots to JSON data."""
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    return value


@dataclass(frozen=True)
class ReadCoverageSnapshot:
    """Already verified original facts, never actor-authored coverage claims.

    records contain ref, record, publication ordinal and producer_invocation_id;
    events retain original event IDs/ordinals/task IDs and producer identity.
    read_material(ref, limit) must return complete registered bytes, or None,
    enforcing the bound *before* loading. Integrity/access errors propagate.
    The HOST must keep this snapshot/reader at one original Registry view.
    """
    records: tuple
    events: tuple
    read_material: Callable
    invocation_ref: Mapping
    operation_binding_ref: Mapping
    transition_firing_ref: Mapping
    task_id: str
    head_ordinal: int
    max_material_bytes: int = 4 * 1024 * 1024


def collect_read_coverage_snapshot(
        view, *, read_material, invocation_ref, operation_binding_ref,
        transition_firing_ref, cutoff, max_records=20000, max_events=100000,
        max_material_bytes=4 * 1024 * 1024):
    """Read bounded committed originals from a Core transaction view.db.

    The caller supplies the original consistent read/validation view, not an
    exported report. Proposed new_by_version/events are deliberately excluded:
    a pending seal, constructed request or uncommitted submission is no proof.
    ``cutoff`` is an inclusive original event ordinal captured before sealing.
    Resource bytes remain behind the HOST's registered-material reader.
    """
    if type(cutoff) is not int or cutoff < 0:
        raise ValueError("coverage cutoff must be a nonnegative event ordinal")
    if any(type(n) is not int or n < 1 for n in
           (max_records, max_events, max_material_bytes)):
        raise ValueError("coverage collection bounds must be positive integers")
    db = view.db
    head = db.execute("SELECT COALESCE(MAX(ordinal),0) FROM events").fetchone()[0]
    if cutoff > head:
        raise ValueError("coverage cutoff exceeds original Registry head")
    placeholders = ",".join("?" for _ in _TYPES)
    rows = db.execute(
        "SELECT o.*,e.ordinal FROM objects o JOIN events e "
        "ON e.event_id=o.published_event_id WHERE e.ordinal<=? "
        f"AND o.object_type IN ({placeholders}) ORDER BY e.ordinal,o.version_id LIMIT ?",
        (cutoff, *_TYPES, max_records + 1)).fetchall()
    events = db.execute(
        "SELECT event_id,event_type,ordinal,payload_json,task_id,"
        "producer_invocation_id,occurred_at,recorded_at,transaction_id FROM events "
        "WHERE ordinal<=? ORDER BY ordinal LIMIT ?",
        (cutoff, max_events + 1)).fetchall()
    if len(rows) > max_records or len(events) > max_events:
        raise ValueError("original coverage snapshot exceeds collection bound")
    task_ids = {str(e["task_id"]) for e in events}
    if len(task_ids) != 1:
        raise ValueError("coverage snapshot requires one original task Registry")
    return ReadCoverageSnapshot(
        records=tuple({
            "ref": {"entity_type": r["object_type"], "logical_id": r["logical_id"],
                    "version_id": r["version_id"]},
            "record": json.loads(r["metadata_json"]), "ordinal": r["ordinal"],
            "producer_invocation_id": r["producer_invocation_id"],
            "transaction_id": r["transaction_id"],
        } for r in rows),
        events=tuple({**{k: e[k] for k in e.keys() if k != "payload_json"},
                      "payload": json.loads(e["payload_json"])} for e in events),
        read_material=read_material, invocation_ref=_plain(invocation_ref),
        operation_binding_ref=_plain(operation_binding_ref),
        transition_firing_ref=_plain(transition_firing_ref),
        task_id=task_ids.pop(), head_ordinal=cutoff,
        max_material_bytes=max_material_bytes)


def _key(ref):
    return canonical_json(_plain(ref))


def _resource_version(ref):
    return {"entity_type": "resource_version/v1", "logical_id": ref["resource_id"],
            "version_id": ref["resource_version_id"]}


def _json(value):
    try:
        return json.loads(value)
    except (ValueError, TypeError, UnicodeError):
        return None


def _union(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    return merged


def _tool_messages(messages):
    """Pair final tool bodies with their actual preceding assistant calls."""
    pending = []
    for index, message in enumerate(messages):
        if not isinstance(message, Mapping):
            continue
        if message.get("role") == "assistant":
            pending = list(message.get("tool_calls") or [])
        elif message.get("role") == "tool":
            calls = [call for call in pending if isinstance(call, Mapping)
                     and call.get("id") == message.get("tool_call_id")]
            if len(calls) == 1:
                yield index, message, calls[0]
                pending.remove(calls[0])
        else:
            pending = []


def verify_required_read_coverage(required_sources, verified_snapshot, *, cutoff):
    """Return errors + exact evidence for an inclusive pre-seal event cut.

    required_sources: [{doc_id,resource_ref,required_ranges:
      [{start,end_exclusive,unit:'unicode_codepoint'}]}]. Teacher bodies use the
    identical generic resource/range contract. Only genuine complete bounded
    read slices count; reducer fragments, references and summaries do not.
    No supplied coverage_ok/PASS field is consulted. Pure tests of this helper
    are not evidence that the native Success closure invokes it.
    """
    return _verify_read_coverage(required_sources, verified_snapshot, cutoff=cutoff)


def _verify_read_coverage(required_sources, verified_snapshot, *, cutoff, selected=None):
    s = verified_snapshot
    selected_observation = None if selected is None else {
        "registered_submission_basis": "not_established", "requested_range": None,
        "decoded_source_chars": None, "requested_entire_source": None}
    required_sources = _plain(required_sources)
    if any("decoded_sha256" in source for source in required_sources):
        raise ValueError("decoded_sha256 is no longer supported; bind the exact Registry resource_ref instead")
    if not isinstance(s, ReadCoverageSnapshot):
        raise TypeError("coverage requires a trusted ReadCoverageSnapshot")
    if type(cutoff) is not int or not 0 <= cutoff <= s.head_ordinal:
        raise ValueError("coverage cutoff is outside the original snapshot")
    if type(s.max_material_bytes) is not int or s.max_material_bytes < 1:
        raise ValueError("coverage material bound must be positive")
    records = [r for r in s.records if r["ordinal"] <= cutoff]
    by_ref = {_key(r["ref"]): r for r in records}
    if len(by_ref) != len(records):
        raise ValueError("duplicate exact objects in coverage snapshot")
    events = [e for e in s.events if e["ordinal"] <= cutoff]
    if any(e["task_id"] != s.task_id for e in events):
        raise ValueError("coverage events cross original task Registries")
    owner = s.invocation_ref["logical_id"]

    def row(ref):
        return by_ref.get(_key(ref))

    def doc(ref):
        found = row(ref)
        return found["record"] if found else {}

    def owned(entry):
        return entry["producer_invocation_id"] == owner

    def scoped(data):
        return (data.get("invocation_ref") == s.invocation_ref
                and data.get("operation_binding_ref") == s.operation_binding_ref)

    invocation = doc(s.invocation_ref)
    if (not scoped(invocation)
            or invocation.get("own_transition_firing_ref") != s.transition_firing_ref
            or invocation.get("task_ref", {}).get("logical_id") != s.task_id):
        raise ValueError("coverage scope differs from original invocation/firing/task")

    material_cache = {}

    def material(ref):
        if not isinstance(ref, Mapping):
            return None
        try:
            resource = row(_resource_version(ref))
        except KeyError:
            return None
        if resource is None:
            return None
        key = _key(ref)
        if key not in material_cache:
            raw = s.read_material(ref, s.max_material_bytes)
            material_cache[key] = raw if isinstance(raw, bytes) and len(raw) <= s.max_material_bytes else None
        return material_cache[key]

    def acknowledged(ref, resource_ref, boundary):
        delivery_row = row(ref)
        d = doc(ref)
        receipt = doc(d.get("boundary_receipt_ref"))
        acknowledgements = [e for e in events
            if e["event_type"] == "resource_delivery_acknowledged/v1"
            and e["payload"].get("terminal_delivery_ref") == ref
            and e["producer_invocation_id"] == owner]
        if (not delivery_row or not owned(delivery_row)
                or d.get("state") != "acknowledged" or d.get("boundary") != boundary
                or d.get("resource_ref") != resource_ref
                or d.get("context_ref") != s.invocation_ref
                or d.get("authorization_ref") != s.operation_binding_ref
                or receipt.get("outcome") != "acknowledged"
                or receipt.get("boundary") != boundary
                or receipt.get("delivery_ref") != d.get("previous_delivery_ref")
                or receipt.get("witness_ref") != d.get("witness_ref")
                or type(receipt.get("positive_byte_count")) is not int
                or receipt.get("positive_byte_count") != d.get("resource_byte_count")
                or receipt.get("resource_byte_count") != d.get("resource_byte_count")
                or len(acknowledgements) != 1
                or acknowledgements[0]["payload"].get("boundary_receipt_ref") != d.get("boundary_receipt_ref")):
            return None
        return acknowledgements[0]

    # Calls are linked through their exact recipe, original neutral invocation,
    # and provider attempt, never a materialization receipt's byte count.
    requests = []
    for call in records:
        c = call["record"]
        if (call["ref"]["entity_type"] != "llm_call_spec/v2" or not owned(call) or not scoped(c)
                or (selected is not None and call["ref"] != selected["call_ref"])):
            continue
        linked = [r for r in records if r["ref"]["entity_type"] == "llm_invocation_spec/v1"
                  and owned(r) and scoped(r["record"])
                  and r["record"].get("request_resource_ref") == c.get("request_resource_ref")
                  and r["record"].get("agent_loop_ref") == c.get("agent_loop_ref")
                  and r["record"].get("turn_sequence") == c.get("turn_sequence")
                  and r["record"].get("invocation_kind") == "normal_turn"]
        if (len(linked) != 1 or (selected is not None
                                and linked[0]["ref"] != selected["invocation_ref"])):
            continue
        ack = acknowledged(c.get("terminal_delivery_ref"), c.get("request_resource_ref"), "llm_prompt")
        if ack is None:
            continue
        submitted = []
        for attempt in records:
            a = attempt["record"]
            if (attempt["ref"]["entity_type"] != "provider_attempt_spec/v1"
                    or not owned(attempt) or not scoped(a)
                    or a.get("llm_call_ref") != call["ref"]
                    or a.get("request_resource_ref") != c.get("request_resource_ref")
                    or a.get("terminal_delivery_ref") != c.get("terminal_delivery_ref")):
                continue
            ledger = [e for e in events if e["event_type"].startswith("provider_attempt_")
                      and e["producer_invocation_id"] == owner
                      and e["payload"].get("provider_attempt_id") == attempt["ref"]["logical_id"]
                      and e["payload"].get("provider_attempt_ref", attempt["ref"]) == attempt["ref"]]
            submission_state = _submission(ledger)
            if selected_observation is not None:
                selected_observation.setdefault("original_provider_attempt_states", []).append(
                    {"provider_attempt_ref": attempt["ref"], "state": submission_state})
            if submission_state == "submitted":
                observed = [e for e in ledger if e["event_type"] in {
                    "provider_attempt_submission_observed/v1", "provider_attempt_proven_submitted/v1"}]
                if observed and min(e["ordinal"] for e in observed) >= max(
                        ack["ordinal"], attempt["ordinal"], call["ordinal"], linked[0]["ordinal"]):
                    submitted.append((attempt, observed))
        if not submitted:
            continue
        if selected_observation is not None:
            selected_observation["registered_submission_basis"] = "submitted_observed"
        recipe = _json(material(c.get("request_resource_ref")))
        if (not isinstance(recipe, Mapping)
                or recipe.get("schema_version") != "logical_provider_request_recipe/v1"
                or not isinstance(recipe.get("messages"), list)):
            continue
        requests.append((call, linked[0], submitted, recipe))

    errors, evidence = [], []
    if selected is not None and not requests:
        # Constructed or unestablished submission is not an invitation to
        # inspect another request, source or origin response.
        return {"errors": [{"code": "selected_submitted_request_not_available"}],
                "evidence": [], "selected_observation": selected_observation}
    for source in required_sources:
        resource_ref = source["resource_ref"]
        raw = material(resource_ref)
        text = None
        if raw is not None:
            metadata = doc(_resource_version(resource_ref))
            try:
                text = raw.decode("utf-8")
                workspace_text = (metadata.get("origin_kind") == "workspace_write"
                                  and metadata.get("content_schema_ref") is None)
                if not workspace_text:
                    if metadata.get("media_type") == "application/json":
                        decoded = json.loads(text)
                        if isinstance(decoded, str):
                            text = decoded
                    elif not str(metadata.get("media_type", "")).startswith("text/"):
                        text = None
            except (UnicodeError, ValueError):
                text = None
        if text is None:
            errors.append({"doc_id": source["doc_id"], "code": "source_body_identity_unavailable"})
            continue
        required = source["required_ranges"]
        if selected is not None:
            start = selected["offset"]
            size = selected["size"]
            interval = {"start": min(start, len(text)), "end_exclusive": min(start + size, len(text)),
                        "unit": "unicode_codepoint"}
            required = [interval]
            selected_observation.update(requested_range=interval, decoded_source_chars=len(text),
                requested_entire_source=(start == 0 and start + size >= len(text)))
        if not required or any(
                r.get("unit") != "unicode_codepoint" or type(r.get("start")) is not int
                or type(r.get("end_exclusive")) is not int
                or not 0 <= r["start"] <= r["end_exclusive"] <= len(text) for r in required):
            errors.append({"doc_id": source["doc_id"], "code": "invalid_required_ranges"})
            continue
        candidates = []
        for action in records:
            a = action["record"]
            if (action["ref"]["entity_type"] != "agent_action/v2" or not owned(action)
                    or (selected is not None and action["ref"] != selected["action_ref"])
                    or a.get("tool_name") != "read_file" or a.get("state") != "ACTION_APPLIED"
                    or a.get("tool_error_ref") is not None):
                continue
            result, args = a.get("result_metadata"), a.get("arguments")
            if (not isinstance(result, Mapping) or not isinstance(args, Mapping)
                    or result.get("kind") != "registered_file_read/v1"
                    or result.get("resource_ref") != resource_ref
                    or result.get("path") != args.get("path")
                    or _json(a.get("raw_arguments")) != args
                    or _resource_version(resource_ref) not in a.get("result_refs", [])
                    or result.get("use_receipt_ref") not in a.get("result_refs", [])):
                continue
            start, size = args.get("offset_chars", 0), args.get("max_chars", 32768)
            if type(start) is not int or type(size) is not int or start < 0 or size < 1:
                continue
            ack = acknowledged(result.get("use_receipt_ref"), resource_ref, "tool_result")
            loop = doc(a.get("agent_loop_ref"))
            if ack is None or not scoped(loop):
                continue
            settlements = [e for e in events if e["event_type"] == "agent_action_settled/v1"
                and e["producer_invocation_id"] == owner
                and all(e["payload"].get(k) == a.get(k) for k in (
                    "agent_action_id", "expected_revision", "tool_call_id", "tool_call_ordinal",
                    "tool_name", "arguments", "raw_arguments"))
                and e["payload"].get("agent_turn_id") == a["agent_turn_ref"]["logical_id"]
                and e["payload"].get("agent_loop_id") == a["agent_loop_ref"]["logical_id"]
                and e["payload"].get("settlement") == "ACTION_APPLIED"]
            turns = [e for e in events if e["event_type"] == "agent_turn_recorded/v2"
                and e["producer_invocation_id"] == owner
                and e["payload"].get("agent_loop_id") == a["agent_loop_ref"]["logical_id"]
                and e["payload"].get("agent_turn_id") == a["agent_turn_ref"]["logical_id"]
                and e["payload"].get("agent_turn_version_id") == a["agent_turn_ref"]["version_id"]
                and e["payload"].get("sequence") == a.get("turn_sequence")]
            if len(settlements) != 1 or len(turns) != 1:
                continue
            settled, turn = settlements[0], turns[0]
            # The original atomic action command appends its settlement event
            # before the object's publication event. Their shared transaction,
            # rather than their ordering within that commit, closes the fact.
            if (not turn["ordinal"] < ack["ordinal"] <= settled["ordinal"]
                    or not action.get("transaction_id")
                    or action["transaction_id"] != settled.get("transaction_id")):
                continue
            origin_invocation = doc(turn["payload"].get("llm_invocation_ref"))
            if (not scoped(origin_invocation)
                    or origin_invocation.get("turn_sequence") != a["turn_sequence"]
                    or origin_invocation.get("agent_loop_ref", {}).get("logical_id") != a["agent_loop_ref"]["logical_id"]):
                continue
            origin_calls = [r for r in records if r["ref"]["entity_type"] == "llm_call_spec/v2"
                and owned(r) and scoped(r["record"])
                and r["record"].get("request_resource_ref") == origin_invocation.get("request_resource_ref")
                and r["record"].get("agent_loop_ref") == origin_invocation.get("agent_loop_ref")
                and r["record"].get("turn_sequence") == a["turn_sequence"]
                and r["ordinal"] < turn["ordinal"]]
            if len(origin_calls) != 1:
                continue
            response_raw = material(turn["payload"].get("response_resource_ref"))
            if response_raw is None or len(response_raw) != turn["payload"].get("response_size"):
                continue
            response = _json(response_raw)
            calls = response.get("tool_calls", []) if isinstance(response, Mapping) else []
            ordinal = a.get("tool_call_ordinal")
            if (type(ordinal) is not int or not 0 <= ordinal < len(calls)
                    or calls[ordinal] != {"id": a["tool_call_id"], "name": "read_file", "arguments": a["raw_arguments"]}):
                continue
            candidates.append((action, dict(result, content=text[start:start + size]),
                               (min(start, len(text)), min(start + size, len(text))), settled, turn,
                               origin_calls[0]))
        proofs = []
        submitted_followup_requests = 0
        for call, invocation, attempts, recipe in requests:
            c = call["record"]
            eligible = [p for p in candidates
                if p[0]["record"]["agent_loop_ref"]["logical_id"] == c["agent_loop_ref"]["logical_id"]
                and p[0]["record"]["turn_sequence"] < c["turn_sequence"]
                and p[0]["record"]["agent_turn_ref"] in invocation["record"].get("prior_turn_refs", [])
                and p[5]["ref"] in c.get("prior_turn_refs", [])
                and p[3]["ordinal"] < call["ordinal"]]
            if eligible:
                submitted_followup_requests += 1
            for index, message, tool_call in _tool_messages(recipe["messages"]):
                body = _json(message.get("content"))
                matches = [p for p in eligible if message.get("tool_call_id") == p[0]["record"]["tool_call_id"]
                           and _key(body) == _key(p[1])
                           and tool_call.get("type") == "function"
                           and tool_call.get("function") == {"name": "read_file", "arguments": p[0]["record"]["raw_arguments"]}]
                if len(matches) != 1:
                    continue
                action, _, interval, settled, turn, origin_call = matches[0]
                for attempt, observed in attempts:
                    proofs.append({"agent_action_ref": action["ref"],
                        "agent_turn_ref": action["record"]["agent_turn_ref"],
                        "origin_llm_call_ref": origin_call["ref"],
                        "origin_llm_invocation_ref": turn["payload"]["llm_invocation_ref"],
                        "tool_call_id": action["record"]["tool_call_id"],
                        "settlement_event_id": settled["event_id"],
                        "read_delivery_ref": action["record"]["result_metadata"]["use_receipt_ref"],
                        "llm_call_ref": call["ref"], "llm_invocation_ref": invocation["ref"],
                        "request_resource_ref": c["request_resource_ref"],
                        "provider_attempt_ref": attempt["ref"],
                        "submission_events": [{k: e[k] for k in ("event_id", "ordinal", "event_type")} for e in observed],
                        "message_index": index, "start": interval[0], "end_exclusive": interval[1],
                        "unit": "unicode_codepoint"})
        if selected is not None and len({p["message_index"] for p in proofs}) > 1:
            # A repeated exact body occurrence isn't proof of one occurrence
            # for this selected action. Attempt observations of one occurrence
            # are retained independently in the normal case.
            errors.append({"doc_id": source["doc_id"], "code": "selected_tool_occurrence_ambiguous"})
            proofs = []
        union = _union((p["start"], p["end_exclusive"]) for p in proofs)
        missing = [r for r in required if not any(lo <= r["start"] and hi >= r["end_exclusive"] for lo, hi in union)]
        if missing:
            reason = ("MISSING_REQUIRED_READ" if not candidates else
                      "SUBMITTED_COVERAGE_NOT_ESTABLISHED" if not submitted_followup_requests else
                      "REQUIRED_RANGE_NOT_VISIBLE")
            errors.append({"doc_id": source["doc_id"], "code": "required_read_coverage_missing",
                           "reason_code": reason, "required_ranges": missing})
        evidence.append({"doc_id": source["doc_id"], "resource_ref": resource_ref,
            "covered_ranges": [
                {"start": lo, "end_exclusive": hi, "unit": "unicode_codepoint"} for lo, hi in union],
            "acknowledged_read_actions": len(candidates),
            "submitted_followup_requests": submitted_followup_requests, "proofs": proofs})
    out = {"errors": errors, "evidence": evidence, "cutoff": cutoff,
        "task_id": s.task_id, "invocation_ref": s.invocation_ref,
        "operation_binding_ref": s.operation_binding_ref, "transition_firing_ref": s.transition_firing_ref,
        "wire": "NOT_CHECKED", "semantic_use": "UNKNOWN"}
    if selected is not None:
        out["selected_observation"] = selected_observation
    return _plain(out)



def select_read_inclusion_plan(snapshot, *, action_ref, invocation_ref, cutoff):
    """Pure selected metadata plan; no body or permission change.

    The trusted snapshot must retain all actual eligible/competing producer
    metadata in this original invocation, not just the selected action.
    """
    s = snapshot
    if not isinstance(s, ReadCoverageSnapshot) or type(cutoff) is not int or not 0 <= cutoff <= s.head_ordinal:
        raise TypeError("selected proof requires an original coverage snapshot and cut")
    rows = [r for r in s.records if r["ordinal"] <= cutoff]
    by_ref = {_key(r["ref"]): r for r in rows}
    if len(by_ref) != len(rows):
        raise ValueError("duplicate exact selected coverage objects")
    def row(ref):
        return by_ref.get(_key(ref))
    def doc(ref):
        r = row(ref)
        return r["record"] if r else {}
    def scoped(data):
        return (data.get("invocation_ref") == s.invocation_ref
                and data.get("operation_binding_ref") == s.operation_binding_ref)
    def owned(r):
        return r is not None and r["producer_invocation_id"] == s.invocation_ref["logical_id"]
    def unavailable(reason, **facts):
        return {"state": "not_established", "reason": reason, **facts}
    ar = row(action_ref)
    nr = row(invocation_ref)
    a, n = doc(action_ref), doc(invocation_ref)
    if (not owned(ar) or action_ref.get("entity_type") != "agent_action/v2"
            or a.get("state") != "ACTION_APPLIED" or a.get("tool_name") != "read_file"
            or a.get("tool_error_ref") is not None):
        return unavailable("selected_applied_read_action_unavailable")
    result, args = a.get("result_metadata"), a.get("arguments")
    if (not isinstance(result, Mapping) or not isinstance(args, Mapping)
            or result.get("kind") != "registered_file_read/v1"
            or not isinstance(result.get("resource_ref"), Mapping)
            or set(result["resource_ref"]) != {"resource_id", "resource_version_id"}
            or type(a.get("tool_call_id")) is not str
            or result.get("path") != args.get("path")
            or _json(a.get("raw_arguments")) != args
            or not scoped(doc(a.get("agent_loop_ref")))):
        return unavailable("selected_registered_read_identity_unavailable")
    source = result["resource_ref"]
    start, size = args.get("offset_chars", 0), args.get("max_chars", 32768)
    if (type(start) is not int or type(size) is not int or start < 0 or size < 1
            or _resource_version(source) not in a.get("result_refs", [])
            or result.get("use_receipt_ref") not in a.get("result_refs", [])):
        return unavailable("selected_registered_read_range_or_receipt_unavailable")
    if (not owned(nr) or invocation_ref.get("entity_type") != "llm_invocation_spec/v1"
            or not scoped(n) or n.get("invocation_kind") != "normal_turn"
            or not scoped(doc(n.get("agent_loop_ref")))
            or n.get("agent_loop_ref", {}).get("logical_id") != a["agent_loop_ref"]["logical_id"]):
        return unavailable("selected_same_loop_neutral_request_unavailable")
    request = n.get("request_resource_ref")
    facts = {"source_ref": source, "request_resource_ref": request,
             "registered_request_identity": "exact_neutral_record"}
    if (type(n.get("turn_sequence")) is not int or type(a.get("turn_sequence")) is not int
            or a["turn_sequence"] >= n["turn_sequence"]
            or a.get("agent_turn_ref") not in n.get("prior_turn_refs", [])):
        return unavailable("selected_request_not_a_linked_followup", **facts)
    calls = [r for r in rows if r["ref"]["entity_type"] == "llm_call_spec/v2" and owned(r)
             and scoped(r["record"]) and r["record"].get("request_resource_ref") == request
             and r["record"].get("agent_loop_ref") == n["agent_loop_ref"]
             and r["record"].get("turn_sequence") == n["turn_sequence"]]
    if len(calls) != 1:
        return unavailable("selected_request_call_not_established" if not calls else
                           "selected_request_call_ambiguous", **facts)
    call = calls[0]
    c = call["record"]
    facts["call_ref"] = call["ref"]
    turns = [e for e in s.events if e["ordinal"] <= cutoff
             and e["event_type"] == "agent_turn_recorded/v2"
             and e["producer_invocation_id"] == s.invocation_ref["logical_id"]
             and e["payload"].get("agent_loop_id") == a["agent_loop_ref"]["logical_id"]
             and e["payload"].get("agent_turn_id") == a["agent_turn_ref"]["logical_id"]
             and e["payload"].get("agent_turn_version_id") == a["agent_turn_ref"]["version_id"]
             and e["payload"].get("sequence") == a["turn_sequence"]]
    if len(turns) != 1:
        return unavailable("selected_origin_turn_not_established", **facts)
    turn = turns[0]
    origin = doc(turn["payload"].get("llm_invocation_ref"))
    origin_calls = [r for r in rows if r["ref"]["entity_type"] == "llm_call_spec/v2" and owned(r)
                    and scoped(r["record"])
                    and r["record"].get("request_resource_ref") == origin.get("request_resource_ref")
                    and r["record"].get("agent_loop_ref") == origin.get("agent_loop_ref")
                    and r["record"].get("turn_sequence") == a["turn_sequence"]
                    and r["ordinal"] < turn["ordinal"]]
    if (not scoped(origin) or origin.get("turn_sequence") != a["turn_sequence"]
            or origin.get("agent_loop_ref", {}).get("logical_id") != a["agent_loop_ref"]["logical_id"]
            or len(origin_calls) != 1 or origin_calls[0]["ref"] not in c.get("prior_turn_refs", [])
            or turn["ordinal"] >= call["ordinal"]):
        return unavailable("selected_origin_call_not_linked", **facts)

    # Keep the complete original same-loop/prior-turn producer inventory.
    # Exact different recorded render identities or raw function args can be
    # excluded without opening another source or prior response. An otherwise
    # possible producer stays ambiguous, not silently removed by selection.
    for competing in rows:
        d = competing["record"]
        if (competing["ref"] == action_ref or not owned(competing)
                or competing["ref"]["entity_type"] not in ("agent_action/v2", "agent_action/v3")
                or d.get("agent_loop_ref", {}).get("logical_id") != a["agent_loop_ref"]["logical_id"]
                or d.get("agent_turn_ref") not in n.get("prior_turn_refs", [])
                or d.get("tool_call_id") != a.get("tool_call_id")):
            continue
        if d.get("tool_name") not in (None, "read_file"):
            continue
        if (competing["ref"]["entity_type"] == "agent_action/v2"
                and (d.get("state") not in (None, "ACTION_APPLIED") or d.get("tool_error_ref") is not None)):
            continue
        if isinstance(d.get("raw_arguments"), str) and d["raw_arguments"] != a["raw_arguments"]:
            continue
        r = d.get("result_metadata")
        if isinstance(r, Mapping) and _key(r) != _key(result):
            continue
        return unavailable("selected_competing_producer_not_excluded", **facts)
    response = turn["payload"].get("response_resource_ref")
    if not all(isinstance(x, Mapping) and set(x) == {"resource_id", "resource_version_id"}
               for x in (source, request, response)):
        return unavailable("selected_material_exact_refs_unavailable", **facts)
    return {"state": "selected", **facts, "action_ref": action_ref, "invocation_ref": invocation_ref,
            "origin_response_ref": response, "offset": start, "size": size}


def verify_selected_read_inclusion(verified_snapshot, *, action_ref, invocation_ref, cutoff):
    """One exact registered read and one exact followup, using the original proof."""
    plan = select_read_inclusion_plan(verified_snapshot, action_ref=action_ref,
                                     invocation_ref=invocation_ref, cutoff=cutoff)
    if plan.get("state") != "selected":
        return {"state": "not_established", "plan": plan, "evidence": [], "wire": "NOT_CHECKED",
                "semantic_use": "UNKNOWN"}
    result = _verify_read_coverage(
        [{"doc_id": "selected", "resource_ref": plan["source_ref"], "required_ranges": []}],
        verified_snapshot, cutoff=cutoff, selected=plan)
    proofs = [p for entry in result["evidence"] for p in entry["proofs"]
              if p["agent_action_ref"] == action_ref and p["llm_invocation_ref"] == invocation_ref]
    full = bool(proofs) and not result["errors"]
    return {"state": ("full_requested_slice_in_registered_submitted_request" if full else "not_established"),
            "plan": plan, "evidence": proofs, "errors": result["errors"],
            "observation": result.get("selected_observation"),
            "included_entire_source": (result["selected_observation"]["requested_entire_source"] if full else None),
            "wire": "NOT_CHECKED", "semantic_use": "UNKNOWN"}


__all__ = ["ReadCoverageSnapshot", "collect_read_coverage_snapshot", "verify_required_read_coverage",
           "select_read_inclusion_plan", "verify_selected_read_inclusion"]
