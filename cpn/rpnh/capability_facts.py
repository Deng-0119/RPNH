"""Selected ordinary task capability facts. Pure metadata projection, never authority."""
from collections.abc import Mapping
import re

SCHEMA = "rpnh/selected_task_capability_facts/v1"

def project_capability_facts(source, records, events, report):
    # Uses the existing report's own exact-reference parsing and projection only.
    from .execution_report import _ref, _wire, _resource, _resource_wire, _label, _int, _action_identity
    from .execution_report import _INVOCATION, _ACTION_TYPES, _STATES, _OUTCOMES
    def resource(value):
        return _resource_wire(_resource(value))
    def exact(value):
        return _wire(_ref(value))
    def labels(value, keys):
        if not isinstance(value, Mapping):
            return None
        result = {key: _label(value.get(key)) for key in keys}
        return result if all(result.values()) else None
    def selector(value):
        if type(value) is str and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
            return value
        return None
    def registration(value):
        # Only versioned v3 identities; never carry legacy digest-based keys.
        if type(value) is str and len(value) <= 512 and re.fullmatch(
                r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+", value):
            if "/managed-tool/v3/" in value and not any(
                    re.fullmatch(r"[a-f0-9]{64}", p) for p in value.split("/")):
                return value
        return None
    all_actions = {}
    for r, meta in records.items():
        if r[0] not in _ACTION_TYPES or _action_identity(r, meta) is None:
            continue
        loop, turn = _ref(meta.get("agent_loop_ref")), _ref(meta.get("agent_turn_ref"))
        all_actions.setdefault((loop[1], turn, _int(meta.get("turn_sequence"))), []).append((r, meta))
    # Exact typed turn-event bridge; no matching by tool name, order, or time.
    by_invocation = {}
    for event in events:
        if event.get("event_type") != "agent_turn_recorded/v2":
            continue
        p = event["payload"]
        ref = _ref(p.get("llm_invocation_ref"))
        attempt = _ref(p.get("llm_invocation_attempt_ref"))
        meta = records.get(ref, {})
        neutral = records.get(attempt, {})
        loop = _ref(meta.get("agent_loop_ref"))
        turn_id, turn_version = p.get("agent_turn_id"), p.get("agent_turn_version_id")
        seq = _int(p.get("sequence"))
        if (not ref or ref[0] != _INVOCATION or not loop or
                loop[1] != p.get("agent_loop_id") or seq != _int(meta.get("turn_sequence")) or
                not attempt or neutral.get("llm_invocation_attempt_ref") != _wire(attempt) or
                neutral.get("llm_invocation_ref") != _wire(ref) or
                type(turn_id) is not str or type(turn_version) is not str or seq is None):
            continue
        key = (loop[1], ("agent_turn/v1", turn_id, turn_version), seq)
        by_invocation.setdefault(ref, set()).add(key)

    # Preserve differences between exact association and mere attempt history.
    provider_observed = set()
    for row in report["attempts"]:
        invocations = row.get("invocations", ())
        if (row.get("linkage") == "strong_exact_canonical_relation" and len(invocations) == 1
                and any(e.get("event_type") == "provider_attempt_submission_observed/v1"
                        for e in row.get("provider_events", ()))):
            provider_observed.add(_ref(invocations[0]["invocation_ref"]))
    settled = {}
    for group in report["tools"]["groups"]:
        for event in group["settlements"]:
            r = _ref(event.get("action_ref"))
            if r is not None and event.get("association") == "one_exact_version":
                settled.setdefault(r, []).append({
                    "event_id": event["event_id"], "ordinal": event["ordinal"],
                    "state": event["state"], "association": "one_exact_version"})
    rows = []
    for ref, meta in records.items():
        if ref[0] != _INVOCATION or meta.get("llm_invocation_ref") != _wire(ref):
            continue
        turn_keys = by_invocation.get(ref, ())
        # Existing action version may use an upgraded turn schema. Match only
        # the exact typed ID/version using the recorded canonical type below.
        selected = []
        if len(turn_keys) == 1:
            key = next(iter(turn_keys))
            selected = all_actions.get(key, ())
        actions = []
        for action_ref, action in selected:
            state = action.get("state")
            row = {"action_ref": _wire(action_ref),
                   "turn_ref": exact(action.get("agent_turn_ref")),
                   "loop_ref": exact(action.get("agent_loop_ref")),
                   "ordinal": _int(action.get("tool_call_ordinal")),
                   "tool": _label(action.get("tool_name")),
                   "state": state if state in _STATES else None,
                   "settlement_events": settled.get(action_ref, []),
                   "managed": None, "registered_material_read": None}
            # Keep historical versions separate; their presence is not dispatch.
            if action_ref[0] == "agent_action/v3":
                catalog = action.get("plugin_catalog_identity")
                binding = labels(action.get("binding_identity"),
                                 ("plugin_name", "plugin_version", "binding_revision"))
                outcome = action.get("outcome")
                row["managed"] = {
                    "selector": selector(action.get("selector")),
                    "registration_key": registration(action.get("registration_key")),
                    "catalog_revision": _label(catalog.get("revision")) if isinstance(catalog, Mapping) else None,
                    "binding": binding,
                    "effect": action.get("effect") if action.get("effect") in ("pure","external_read","external_write") else None,
                    "outcome": outcome if outcome in _OUTCOMES else None,
                    "admission_receipt_ref": resource(action.get("request_admission_receipt_ref")),
                    "started_receipt_ref": resource(action.get("started_receipt_ref")),
                    "terminal_receipt_ref": resource(action.get("terminal_receipt_ref")),
                    "current_availability": "UNKNOWN_NOT_PROBED"}
            result = action.get("result_metadata")
            if isinstance(result, Mapping) and result.get("kind") in (
                     "registered_file_read/v1", "registered_text_search/v1"):
                row["registered_material_read"] = {
                    "kind": result["kind"], "resource_ref": resource(result.get("resource_ref")),
                    "use_receipt_ref": exact(result.get("use_receipt_ref")),
                    "skill_classification": "UNKNOWN_NOT_INFERRED_FROM_FILE_NAME"}
            actions.append(row)
        actions.sort(key=lambda a:(a["ordinal"] if a["ordinal"] is not None else -1,
                                  a["action_ref"]["version_id"]))
        rows.append({
            "invocation_ref": _wire(ref), "execution_invocation_ref": exact(meta.get("invocation_ref")),
            "operation_binding_ref": exact(meta.get("operation_binding_ref")),
            "subject_agent_ref": exact(meta.get("subject_agent_ref")),
            "execution_agent_ref": exact(meta.get("execution_agent_ref")),
            "agent_loop_ref": exact(meta.get("agent_loop_ref")),
            "turn_sequence": _int(meta.get("turn_sequence")),
            "local_sequence": _int(meta.get("local_sequence")),
            "invocation_kind": _label(meta.get("invocation_kind")),
            "configuration": {"state": "DECLARATION_NOT_INSPECTED_IN_REPORT",
                              "hint": "Use original workflow plan or plugins inspect; not runtime readiness."},
            "registered_catalog": {"ref": resource(meta.get("tool_catalog_ref")),
                                   "state": "INVOCATION_REGISTERED_REFERENCE",
                                   "directory_material": "NOT_OPENED"},
            "request_observation": {"state": "EXACT_CANONICAL_SUBMISSION_RECORDED" if ref in provider_observed
                                    else "REQUEST_SUBMISSION_NOT_ESTABLISHED",
                                    "actual_exposed_tool_names": None,
                                    "reason": "No request body read; exact registered reference is not tool exposure."},
            "action_association": "EXACT_RECORDED_TURN" if len(turn_keys) == 1 else "UNKNOWN",
            "actions": actions, "live": {"state": "UNKNOWN_NOT_PROBED",
                       "scope": "Historical facts observed at selected local cut; no readiness assertion."}})
    rows.sort(key=lambda row:(row["agent_loop_ref"]["logical_id"] if row["agent_loop_ref"] else "",
                             row["turn_sequence"] if row["turn_sequence"] is not None else -1,
                             row["invocation_ref"]["version_id"]))
    return {"schema": SCHEMA, "read_only": True, "source": {
        key: source.get(key) for key in ("source_id","source_identity","task_ref","run_ref",
            "authority_ref","checkpoint_ref","execution_generation","head_ordinal",
            "writer_fencing_epoch","native_execution_status","source_scope")},
        "invocations": rows,
        "scope": "existing whole selected-run report metadata; no material access or probes",
        "historical_generation": "NOT_INFERRED_FROM_CURRENT_GENERATION",
        "missing_is_unknown": True}
