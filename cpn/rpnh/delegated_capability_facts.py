"""Exact parent-owned leaf metadata for the existing trusted local selected run.

This projection opens no tool/result/material body and grants no Reader access.
"""
from collections import defaultdict
from collections.abc import Mapping
import json

def _exact_completed_batch(event, new, turn, revision, records,
                           batch, exact_by_event, settled, events_by_id):
    """One selected, already-read original ordered action/terminal transaction."""
    from .execution_report import _ref, _wire, _int

    # A regular action batch writes all actions to the same successor and
    # emits its terminal event only after its final successful completion.
    if (type(event.get("transaction_id")) is not str
            or not event["transaction_id"]
            or not isinstance(event.get("task_id"), str)
            or _int(event.get("writer_fencing_epoch")) is None):
        return False
    terminals = [e for e in batch if e.get("event_type") == "agent_loop_terminal/v1"]
    actions = [e for e in batch if e.get("event_type") == "agent_action_settled/v1"]
    if len(terminals) != 1 or not actions:
        return False
    if any(e.get(k) != event.get(k) for e in batch for k in (
            "transaction_id", "task_id", "aggregate_id",
            "producer_invocation_id", "writer_fencing_epoch")):
        return False
    end = terminals[0]
    ep = end.get("payload")
    if (not isinstance(ep, Mapping)
            or ep.get("agent_loop_id") != new[1]
            or ep.get("state") != "COMPLETED"
            or _int(ep.get("revision")) != revision + 1
            or ep.get("terminal_reason") != "complete_interaction"
            or _int(end.get("ordinal")) is None):
        return False
    if any(_int(e.get("ordinal")) is None
           or not isinstance(e.get("payload"), Mapping) for e in actions):
        return False
    ordered = sorted(actions, key=lambda e: e["ordinal"])
    if (event not in ordered
            or len({e["ordinal"] for e in ordered}) != len(ordered)
            or tuple(_int(e["payload"].get("tool_call_ordinal")) for e in ordered)
               != tuple(range(len(ordered)))
            or any(e["payload"].get("agent_loop_id") != new[1]
                   or e["payload"].get("agent_turn_id") != turn[1]
                   or _int(e["payload"].get("expected_revision")) != revision
                   or _int(e["payload"].get("revision")) != revision + 1
                   for e in ordered)
            or ordered[-1]["ordinal"] >= end["ordinal"]):
        return False
    final = ordered[-1]
    fp = final["payload"]
    if (event["ordinal"] >= final["ordinal"]
            or fp.get("tool_name") != "complete_interaction"
            or fp.get("settlement") != "COMPLETED"
            or any(e["payload"].get("settlement") == "COMPLETED"
                   for e in ordered[:-1])):
        return False
    # Reuse the existing exact-version association, but verify the completion
    # itself belongs to this precise successor, not another action/turn/version.
    choices = exact_by_event.get(final.get("event_id"), ())
    if len(choices) != 1 or len(events_by_id.get(final.get("event_id"), ())) != 1:
        return False
    ref, projected = choices[0]
    rec = records.get(ref, {})
    return bool(
        ref[0] == "agent_action/v2"
        and len(settled.get(ref, ())) == 1
        and projected.get("ordinal") == final["ordinal"]
        and rec.get("agent_action_ref") == _wire(ref)
        and rec.get("agent_action_id") == fp.get("agent_action_id") == ref[1]
        and _ref(rec.get("agent_loop_ref")) == new
        and _ref(rec.get("agent_turn_ref")) == turn
        and _int(rec.get("expected_revision")) == revision
        and _int(rec.get("tool_call_ordinal")) == _int(fp.get("tool_call_ordinal"))
        and type(rec.get("tool_call_id")) is str and rec["tool_call_id"]
        and rec.get("tool_call_id") == fp.get("tool_call_id")
        and rec.get("tool_name") == "complete_interaction"
        and rec.get("state") == "COMPLETED"
        and rec.get("result_refs") == [] and fp.get("result_version_ids") == [])


def _exact_parent_loop(before, action_ref, action, child, result, settlement,
                       event, object_metadata, *, records=None, events_by_transaction=None,
                       exact_by_event=None, settled=None, events_by_id=None):
    from .execution_report import _ref, _wire, _int
    old, new = _ref(before), _ref(action.get("agent_loop_ref"))
    if (old is None or new is None or old[:2] != new[:2]
            or old[0] != "agent_loop/v1"):
        return False
    a = object_metadata(old)
    b = a if old == new else object_metadata(new)
    revision = _int(action.get("expected_revision"))
    turn = _ref(action.get("agent_turn_ref"))
    producer = _ref(child.get("invocation_ref"))
    binding = _ref(child.get("operation_binding_ref"))
    if (revision is None or turn is None or turn[0] != "agent_turn/v1"
            or producer is None or producer[0] != "invocation/v1"
            or binding is None or binding[0] != "operation_binding/v1"
            or a.get("agent_loop_ref") != _wire(old)
            or b.get("agent_loop_ref") != _wire(new)
            or b.get("state") not in ("WAITING_FOR_LLM", "COMPLETED")
            or b.get("revision") != revision + 1
            or (old != new and (a.get("state") != "TURN_STORED"
                                or a.get("revision") != revision))
            or any(a.get(k) != val or b.get(k) != val for k, val in (
                ("invocation_ref", _wire(producer)),
                ("operation_binding_ref", _wire(binding)),
                ("agent_loop_id", old[1])))):
        return False
    if b.get("state") == "COMPLETED" and (
            old == new or records is None or events_by_transaction is None
            or exact_by_event is None or settled is None or events_by_id is None
            or not _exact_completed_batch(
                event, new, turn, revision, records,
                events_by_transaction.get(event.get("transaction_id"), ()),
                exact_by_event, settled, events_by_id)):
        return False
    p = event.get("payload")
    ordinal = _int(action.get("tool_call_ordinal"))
    call_id = action.get("tool_call_id")
    return bool(
        isinstance(p, Mapping)
        and event.get("event_type") == "agent_action_settled/v1"
        and event.get("aggregate_id") == old[1]
        and event.get("producer_invocation_id") == producer[1]
        and event.get("event_id") == settlement.get("event_id")
        and _int(event.get("ordinal")) is not None
        and event.get("ordinal") == settlement.get("ordinal")
        and settlement.get("action_ref") == _wire(action_ref)
        and settlement.get("association") == "one_exact_version"
        and p.get("agent_loop_id") == old[1]
        and p.get("agent_turn_id") == turn[1]
        and p.get("agent_action_id") == action_ref[1]
        and action.get("agent_action_id") == action_ref[1]
        and action.get("agent_action_ref") == _wire(action_ref)
        and ordinal is not None and _int(p.get("tool_call_ordinal")) == ordinal
        and isinstance(call_id, str) and call_id
        and p.get("tool_call_id") == call_id
        and p.get("tool_name") == action.get("tool_name") == "delegate_leaf"
        and p.get("expected_revision") == revision
        and p.get("revision") == revision + 1
        and p.get("settlement") == action.get("state") == "ACTION_APPLIED"
        and p.get("result_version_ids") == [result[2]]
        and action.get("result_refs") == [_wire(result)])


def project_children(core, kernel, cut, read, records, events, report):
    from .execution_report import _ref, _wire, _resource, _resource_wire, _int
    from .registry.publication import _version_from_payload
    from .registry.identities import TypedId
    from .registry.resources import ResourceVersionRef
    from .registry.errors import ResourceServiceError
    from .registry._registry import RegistryReadError
    import sqlite3
    def typed_resource(value):
        r = _resource(value)
        return None if r is None else ("resource_version/v1", *r)
    def object_metadata(ref):
        return dict(kernel._exact_object_for_view(
            cut.view, _version_from_payload(_wire(ref)), expected_type=ref[0]).metadata)
    def edge_rows(ref, relation_type, endpoint):
        pairs = []
        for row in core.event_store.relation_rows_for_view(
                cut.view, version_id=ref[2], relation_type=relation_type,
                endpoint=endpoint):
            if row["strength"] != "strong":
                continue
            pair = (_ref(json.loads(row["source_json"]), relation=True),
                    _ref(json.loads(row["target_json"]), relation=True))
            if all(pair):
                pairs.append(pair)
        return pairs
    success_by = defaultdict(list)
    for e in events:
        if e.get("event_type") == "llm_invocation_succeeded/v1":
            p = e["payload"]
            key = _ref(p.get("llm_invocation_ref"))
            attempt = _ref(p.get("llm_invocation_attempt_ref"))
            if key and attempt:
                success_by[key].append((attempt, p))
    events_by_id = defaultdict(list)
    events_by_transaction = defaultdict(list)
    for event in events:
        if event.get("event_type") == "agent_action_settled/v1":
            events_by_id[event.get("event_id")].append(event)
        if event.get("event_type") in ("agent_action_settled/v1", "agent_loop_terminal/v1"):
            events_by_transaction[event.get("transaction_id")].append(event)
    settled = defaultdict(list)
    exact_by_event = defaultdict(list)
    for group in report["tools"]["groups"]:
        for event in group["settlements"]:
            if event.get("association") == "one_exact_version":
                r = _ref(event.get("action_ref"))
                if r:
                    settled[r].append(event)
                    exact_by_event[event.get("event_id")].append((r, event))
    candidates = defaultdict(list)
    for action_ref, action in records.items():
        if (action_ref[0] != "agent_action/v2" or len(settled.get(action_ref, ())) != 1
                or action.get("tool_name") != "delegate_leaf" or action.get("state") != "ACTION_APPLIED"):
            continue
        meta = action.get("result_metadata")
        if not isinstance(meta, Mapping) or meta.get("kind") != "parent_owned_delegated_subtask_result/v1":
            continue
        terminal = _ref(meta.get("llm_invocation_ref"))
        last_attempt = _ref(meta.get("llm_invocation_attempt_ref"))
        result = typed_resource(meta.get("result_resource_ref"))
        session = meta.get("child_session_id")
        if not terminal or not last_attempt or not result or not isinstance(session, str):
            continue
        try:
            TypedId.parse(session, expected="delegated_leaf_session")
            # Exact original result authority verifies producer, future parent
            # action, strong relations and selected-cut terminal child response.
            resource = ResourceVersionRef(TypedId.parse(result[1]), TypedId.parse(result[2]))
            prepared = kernel._prepared_reference(resource, view=cut.view)
            rm = prepared.metadata
            extension = rm.get("extensions", {}).get("registry.parent_owned_delegated_subtask/v1", {})
            tmeta = records.get(terminal, {})
            settlement = settled[action_ref][0]
            originals = events_by_id.get(settlement.get("event_id"), ())
            expected_refs = [ _wire(result) ]
            if (action.get("result_refs") != expected_refs
                    or rm.get("task_ref") != _wire((read.task_ref.entity_type,
                        str(read.task_ref.entity_id), str(read.task_ref.version_id)))
                    or rm.get("origin_kind") != "parent_owned_delegated_subtask_result"
                    or extension.get("parent_action_ref") != _wire(action_ref)
                    or extension.get("llm_invocation_ref") != _wire(terminal)
                    or extension.get("llm_invocation_attempt_ref") != _wire(last_attempt)
                    or extension.get("child_session_id") != session
                    or tmeta.get("child_session_id") != session
                    or rm.get("producer_ref") != tmeta.get("invocation_ref")
                    or len(originals) != 1
                    or not _exact_parent_loop(
                        tmeta.get("agent_loop_ref"), action_ref, action, tmeta,
                        result, settlement, originals[0], object_metadata,
                        records=records, events_by_transaction=events_by_transaction,
                        exact_by_event=exact_by_event, settled=settled,
                        events_by_id=events_by_id)):
                continue
            chain = [_ref(v) for v in tmeta.get("prior_turn_refs", ())] + [terminal]
            if (not all(chain) or len(chain) != len(set(chain))
                    or len(chain)-1 != _int(meta.get("local_sequence"))):
                continue
            facts = []
            for i, inv in enumerate(chain):
                im = records.get(inv, {})
                prior = [_ref(v) for v in im.get("prior_turn_refs", ())]
                if (im.get("invocation_kind") != "delegated_subtask"
                        or im.get("llm_invocation_ref") != _wire(inv)
                        or im.get("child_session_id") != session
                        or im.get("local_sequence") != i
                        or prior != chain[:i]
                        or any(im.get(k) != tmeta.get(k) for k in (
                            "invocation_ref", "agent_loop_ref", "operation_binding_ref",
                            "subject_agent_ref", "execution_agent_ref"))):
                    break
                successes = success_by.get(inv, ())
                if len(successes) != 1:
                    break
                attempt, observation = successes[0]
                am = records.get(attempt, {})
                if (am.get("llm_invocation_ref") != _wire(inv)
                        or am.get("llm_invocation_attempt_ref") != _wire(attempt)
                        or (i == len(chain)-1 and attempt != last_attempt)):
                    break
                response = typed_resource(observation.get("response_resource_ref"))
                if not response:
                    break
                # Find only incoming strong relations for the exact selected neutral attempt.
                steps=[]
                for left, right in edge_rows(attempt, "derived_from", "target"):
                    if right != attempt or left[0] != "resource_version/v1":
                        continue
                    sm=object_metadata(left)
                    if sm.get("origin_kind") != "parent_owned_delegated_subtask_tool_step":
                        continue
                    sx=sm.get("extensions", {}).get("registry.parent_owned_delegated_subtask/v1", {})
                    outgoing=edge_rows(left,"derived_from","source")
                    owners={tar for orig,tar in outgoing if orig==left}
                    producer={tar for orig,tar in edge_rows(left,"produced_by","source") if orig==left}
                    expected_producer=_ref(im.get("invocation_ref"))
                    if (sm.get("producer_ref") != im.get("invocation_ref")
                            or sm.get("task_ref") != rm.get("task_ref")
                            or sx.get("parent_action_id") != action_ref[1]
                            or sx.get("child_session_id") != session or sx.get("local_sequence") != i
                            or (sx.get("parent_action_ref") is not None
                                and sx.get("parent_action_ref") != _wire(action_ref))
                            or owners != {attempt, inv, response} or producer != {expected_producer}):
                        continue
                    steps.append(left)
                final = i == len(chain)-1
                # The terminal call's text-only original closure is not a tool step.
                if (final and steps) or (not final and len(steps) != 1):
                    break
                facts.append((inv, {"state":"EXACT_CANONICAL_PARENT_CHILD",
                    "parent_action_ref":_wire(action_ref), "child_session_id":session,
                    "local_sequence":i, "neutral_invocation_ref":_wire(inv),
                    "neutral_attempt_ref":_wire(attempt),
                    "step_resource_ref":None if final else _wire(steps[0]),
                    "terminal_result_ref":_wire(result) if final else None,
                    "evidence_kind":"terminal_text" if final else "registered_tool_step",
                    "body":"NOT_OPENED", "current_availability":"UNKNOWN_NOT_PROBED"}))
            if len(facts) == len(chain):
                for inv, fact in facts:
                    candidates[inv].append(fact)
        except (ValueError, TypeError, KeyError, RegistryReadError, ResourceServiceError, sqlite3.Error):
            # Existing incomplete, historical mismatches remain UNKNOWN.
            continue
    return {inv: values[0] for inv, values in candidates.items() if len(values) == 1}
