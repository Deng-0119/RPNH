"""Opt-in read-only selected-run execution report.

The caller chooses an already authorized, trusted local Run Registry. This
module grants no authority and is not a read-HOST/observer transport. It makes
no Owner, starts no work, and writes no Registry or account/telemetry record.
Only exact selected canonical response material can be read in opt-in U mode.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
import json
from pathlib import Path
import re

_SCHEMA = "rpnh/selected_run_execution_report/v1"
_NEUTRAL = "llm_invocation_attempt/v1"
_PROVIDER = "provider_attempt_spec/v1"
_INVOCATION = "llm_invocation_spec/v1"
_ACTION_TYPES = ("agent_action/v2", "agent_action/v3")
_RECORD_TYPES = (_NEUTRAL, _PROVIDER, _INVOCATION, *_ACTION_TYPES)
_USAGE_FIELDS = ("input_tokens", "output_tokens", "total_tokens",
                 "cached_input_tokens", "cache_write_input_tokens",
                 "reasoning_output_tokens")
_3 = frozenset(_USAGE_FIELDS[:3])
_5 = frozenset(k for k in _USAGE_FIELDS if k != "total_tokens")
_SAFE_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}\Z")
_STATES = frozenset(("ACTION_PENDING", "ACTION_APPLIED", "ACTION_REJECTED",
                     "CANDIDATE_COMMITTED", "CANDIDATE_ADOPTED",
                     "DISPOSITION_RECORDED", "COMPACTING", "COMPLETED", "WAITING_RESOURCE"))
_OUTCOMES = frozenset(("returned", "failed", "outcome_unknown", "rejected"))
_KINDS = frozenset(("normal_turn", "context_compaction", "delegated_subtask"))
_DEFAULT_RESPONSE_BOUND = 4 * 1024 * 1024


def _ref(value, *, relation=False):
    if not isinstance(value, Mapping):
        return None
    ident = value.get("entity_id" if relation else "logical_id")
    version, kind = value.get("version_id"), value.get("entity_type")
    if not all(type(v) is str and v for v in (kind, ident, version)):
        return None
    return kind, ident, version


def _wire(value):
    return None if value is None else dict(zip(("entity_type", "logical_id", "version_id"), value))


def _resource(value):
    if not isinstance(value, Mapping):
        return None
    ident, version = value.get("resource_id"), value.get("resource_version_id")
    if not all(type(v) is str and v for v in (ident, version)):
        return None
    return ident, version


def _resource_wire(value):
    return None if value is None else dict(zip(("resource_id", "resource_version_id"), value))


def _int(value):
    return value if type(value) is int and value >= 0 else None


def _label(value):
    # These fields are configured identifiers, not arbitrary response labels,
    # endpoint URLs, paths, tool arguments or model/user text.
    return value if type(value) is str and _SAFE_LABEL.fullmatch(value) else None


def _protocol(value):
    return (value if value in ("llm_response_envelope/v1", "openai_chat_completions/v1") else _label(value))


def _time(value):
    # Values from the original typed EventEnvelope only. No string free text.
    if type(value) is str and re.fullmatch(r"[0-9TtZz:.+\-]{10,50}", value):
        return value
    return None


def _event(e, *, association):
    return {"event_id": e["event_id"], "event_type": e["event_type"],
            "ordinal": e["ordinal"], "transaction_id": e["transaction_id"],
            "writer_fencing_epoch": e["writer_fencing_epoch"],
            "occurred_at": _time(e.get("occurred_at")),
            "recorded_at": _time(e.get("recorded_at")),
            "association": association,
            "execution_generation": None}


def _usage_fields(value):
    """Canonical usage numeric fields, not a provider/paid-call attestation."""
    if not isinstance(value, Mapping):
        return {"usage_shape": "missing", "fields": {k: None for k in _USAGE_FIELDS},
                "invalid_fields": []}
    keys = frozenset(value.keys())
    shape = ("normalized_three_field_shape" if keys == _3
             else "completion_five_field_shape" if keys == _5
             else "canonical_other_or_partial_shape")
    nums = {k: _int(value.get(k)) for k in _USAGE_FIELDS}
    invalid = [k for k in _USAGE_FIELDS if k in value and value[k] is not None and nums[k] is None]
    return {"usage_shape": shape, "fields": nums, "invalid_fields": invalid}


def _provider_event_ref(e, providers_by_id):
    p = e["payload"]
    r = _ref(p.get("provider_attempt_ref"))
    ident = p.get("provider_attempt_id")
    version = p.get("provider_attempt_version_id")
    if r is not None:
        if (r[0] != _PROVIDER or r[1] != e["aggregate_id"]
                or ident is not None and ident != r[1]
                or version is not None and version != r[2]):
            return None, "conflicting_provider_identity"
        return r, "exact_typed_attempt"
    if ident is not None and ident != e["aggregate_id"]:
        return None, "conflicting_provider_identity"
    if type(ident) is str and type(version) is str:
        return (_PROVIDER, ident, version), "exact_registered_id_version"
    # Some original completion/failed events carry only the logical id.
    # Match a unique canonical registered attempt; do not infer a version
    # in a multiple-version group or from coincident time/content.
    candidates = providers_by_id.get(e["aggregate_id"], ())
    if len(candidates) == 1:
        return candidates[0], "unique_registered_logical_attempt"
    return None, "provider_version_not_established"


def _action_identity(ref, rec):
    loop, turn = _ref(rec.get("agent_loop_ref")), _ref(rec.get("agent_turn_ref"))
    ordinal = _int(rec.get("tool_call_ordinal"))
    if (loop is None or turn is None or ordinal is None
            or rec.get("agent_action_ref") != _wire(ref)
            or rec.get("agent_action_id") != ref[1]):
        return None
    return ref[1], loop[1], turn[1], ordinal


def _project_actions(records, events):
    groups, unidentified = {}, []
    for ref, rec in records.items():
        if ref[0] not in _ACTION_TYPES:
            continue
        key = _action_identity(ref, rec)
        if key is None:
            unidentified.append(_wire(ref))
            continue
        row = groups.setdefault(key, {"action_logical_id": key[0], "agent_loop_id": key[1],
                                       "agent_turn_id": key[2], "tool_call_ordinal": key[3],
                                       "versions": [], "settlements": []})
        row["versions"].append({
            "action_ref": _wire(ref), "agent_loop_ref": _wire(_ref(rec.get("agent_loop_ref"))),
            "agent_turn_ref": _wire(_ref(rec.get("agent_turn_ref"))),
            "turn_sequence": _int(rec.get("turn_sequence")),
            "tool_name": _label(rec.get("tool_name")),
            "expected_revision": _int(rec.get("expected_revision")),
            "state": rec.get("state") if rec.get("state") in _STATES else None,
            "registered_outcome": rec.get("outcome") if rec.get("outcome") in _OUTCOMES else None,
            "admission_receipt_ref": _resource_wire(_resource(rec.get("request_admission_receipt_ref"))),
            "started_receipt_ref": _resource_wire(_resource(rec.get("started_receipt_ref"))),
            "terminal_receipt_ref": _resource_wire(_resource(rec.get("terminal_receipt_ref"))),
            "tool_error_ref": _wire(_ref(rec.get("tool_error_ref"))),
            "result_refs": [_wire(r) for item in rec.get("result_refs", ())
                            if (r := _ref(item)) is not None],
        })
    unmatched = []
    for e in events:
        if e["event_type"] != "agent_action_settled/v1":
            continue
        p = e["payload"]
        key = (p.get("agent_action_id"), p.get("agent_loop_id"), p.get("agent_turn_id"),
               _int(p.get("tool_call_ordinal")))
        if key not in groups:
            unmatched.append(_event(e, association="action_identity_not_established"))
            continue
        row = groups[key]
        expected, state = _int(p.get("expected_revision")), p.get("settlement")
        matches = [v for v in row["versions"] if v["expected_revision"] == expected
                   and v["state"] == state and state in _STATES]
        row["settlements"].append({
            **_event(e, association="one_exact_version" if len(matches) == 1 else "version_not_established"),
            "expected_revision": expected, "loop_revision": _int(p.get("revision")),
            "state": state if state in _STATES else None,
            "action_ref": matches[0]["action_ref"] if len(matches) == 1 else None,
        })
    # Historical versions and receipt presence are not counts of independent
    # external executions. An applied action is not semantic/business success.
    return {"observed_action_identity_groups": len(groups),
            "observed_settlement_event_count": sum(len(r["settlements"]) for r in groups.values()) + len(unmatched),
            "groups": list(groups.values()), "unmatched_settlement_events": unmatched,
            "unidentified_action_versions": unidentified,
            "physical_dispatch_count": None, "semantic_success_count": None}


@dataclass(frozen=True)
class _CanonicalMaterial:
    resource_ref: tuple[str, str]
    neutral_ref: tuple[str, str, str]
    invocation_ref: tuple[str, str, str]
    size: int
    model_condition: str | None
    response_bound: int | None


def project_selected_execution(*, source, records, events, links, accounting,
                               include_usage=False, observe_material=None):
    """Pure projection of one already validated selected canonical snapshot.

    Source acquisition, exact material authority, read and original protocol
    decoding belong solely to the local adapter below. Pure fixture callbacks
    perform no actual reads. No report field is a new execution authority.
    """
    selected_task = _ref(source.get("task_ref"))
    if selected_task is None or any(e.get("task_id") != selected_task[1] for e in events):
        raise ValueError("events are not from the one selected original task")
    providers, neutrals = {}, {}
    by_id = defaultdict(list)
    for ref, rec in records.items():
        if ref[0] == _PROVIDER and rec.get("provider_attempt_ref") == _wire(ref):
            providers[ref] = rec
            by_id[ref[1]].append(ref)
        elif ref[0] == _NEUTRAL and rec.get("llm_invocation_attempt_ref") == _wire(ref):
            neutrals[ref] = rec
    linkmap, invalid_links = defaultdict(list), set()
    for left, right in links:
        if left is None or right is None:
            continue
        if left[0] == _NEUTRAL and right[0] == _PROVIDER:
            if left not in neutrals or right not in providers:
                invalid_links.add(left)
            else:
                linkmap[left].append(right)
    rows = {}
    for r, p in providers.items():
        rows[r] = {"attempt_ref": _wire(r), "provider_attempt_ref": _wire(r),
                   "neutral_attempt_refs": [], "linkage": "provider_registered",
                   "provider": {"backend": _label(p.get("backend")), "model": _label(p.get("model")),
                                "response_protocol": _protocol(p.get("response_protocol")),
                                "transport_kind": _label(p.get("transport_kind")),
                                "reasoning_effort": None,
                                "backend_config_version_id": p.get("backend_config_version_id") if type(p.get("backend_config_version_id")) is str else None},
                   "provider_events": [], "neutral_events": [], "invocations": [],
                   "raw_responses": [], "canonical_responses": []}
    neutral_to_group = {}
    for r, doc in neutrals.items():
        related = linkmap.get(r, ())
        if len(related) == 1 and r not in invalid_links:
            key, status = related[0], "strong_exact_canonical_relation"
        else:
            key = r
            status = "ambiguous_or_incomplete_relation" if related or r in invalid_links else "neutral_only"
            rows[key] = {"attempt_ref": _wire(r), "provider_attempt_ref": None,
                         "neutral_attempt_refs": [], "linkage": status, "provider": None,
                         "provider_events": [], "neutral_events": [], "invocations": [],
                         "raw_responses": [], "canonical_responses": []}
        row = rows[key]
        row["neutral_attempt_refs"].append(_wire(r))
        if row["provider_attempt_ref"] is not None:
            row["linkage"] = status
        neutral_to_group[r] = key
        inv = _ref(doc.get("llm_invocation_ref"))
        metadata = records.get(inv, {})
        if inv is not None and inv[0] == _INVOCATION and metadata.get("llm_invocation_ref") == _wire(inv):
            kind = metadata.get("invocation_kind")
            row["invocations"].append({"neutral_attempt_ref": _wire(r), "invocation_ref": _wire(inv),
                "kind": kind if kind in _KINDS else None,
                "model_condition": _label(metadata.get("model_condition")),
                "turn_sequence": _int(metadata.get("turn_sequence")),
                "local_sequence": _int(metadata.get("local_sequence")),
                "attempt_ordinal": _int(doc.get("attempt_ordinal"))})
    unassociated, material_map, resource_attempts = [], defaultdict(list), defaultdict(set)
    stops = []
    for e in events:
        kind, p = e["event_type"], e["payload"]
        if kind.startswith("provider_attempt_") or kind.startswith("llm_invocation_attempt_") or kind in (
                "llm_invocation_succeeded/v1", "llm_invocation_interrupted/v1",
                "llm_invocation_failed/v1", "llm_response_registered/v1", "agent_turn_recorded/v2"):
            if kind.startswith("provider_attempt_"):
                ref, association = _provider_event_ref(e, by_id)
                if ref not in rows or ref not in providers:
                    unassociated.append(_event(e, association=association))
                    continue
                row = rows[ref]
                record = _event(e, association=association)
                row["provider_events"].append(record)
                if kind == "provider_attempt_submission_observed/v1":
                    raw = _resource(p.get("response_resource_ref"))
                    row["raw_responses"].append(
                        {"event_id": e["event_id"], "resource_ref": _resource_wire(raw),
                         "size": _int(p.get("response_size"))})
                continue
            ref = _ref(p.get("llm_invocation_attempt_ref"))
            key = neutral_to_group.get(ref)
            if (key is None or (kind != "agent_turn_recorded/v2" and e["aggregate_id"] != ref[1])):
                unassociated.append(_event(e, association="neutral_exact_identity_not_established"))
                continue
            row = rows[key]
            row["neutral_events"].append(_event(e, association="exact_neutral_attempt"))
            if kind == "llm_response_registered/v1":
                rref, iref, size = (_resource(p.get("response_resource_ref")),
                                   _ref(p.get("llm_invocation_ref")), _int(p.get("response_size")))
                entry = {"registration_event_id": e["event_id"], "resource_ref": _resource_wire(rref),
                         "resource_size": size, "neutral_attempt_ref": _wire(ref),
                         "invocation_ref": _wire(iref), "availability": "not_observed",
                         "body_usage": "not_requested" if not include_usage else "not_established", "usage": None}
                row["canonical_responses"].append(entry)
                if (rref is not None and iref is not None and iref[0] == _INVOCATION
                        and iref == _ref(neutrals[ref].get("llm_invocation_ref"))
                        and iref in records and records[iref].get("llm_invocation_ref") == _wire(iref)
                        and size is not None):
                    inv = records[iref]
                    request = _CanonicalMaterial(rref, ref, iref, size,
                                                inv.get("model_condition"), _int(inv.get("max_response_bytes")))
                    material_map[key].append((entry, request))
                    resource_attempts[rref].add(key)
        elif kind == "agent_loop_terminal/v1":
            stops.append({**_event(e, association="canonical_loop_terminal"),
                          "agent_loop_id": p.get("agent_loop_id"),
                          "loop_revision": _int(p.get("revision")),
                          "terminal_reason": _label(p.get("terminal_reason")),
                          "stop_stage": _label(p.get("stop_stage")),
                          "llm_turns_used": _int(p.get("llm_turns_used"))})
    usage_shapes = Counter()
    represented_fields = Counter()
    unknown_fields = Counter()
    observed_material_count = 0
    canonical_groups = 0
    comparable_groups = defaultdict(list)
    for key, row in rows.items():
        if row["canonical_responses"]:
            canonical_groups += 1
        entry_requests = material_map.get(key, ())
        row["provider_return_observed"] = bool(row["raw_responses"])
        row["canonical_response_observed"] = bool(row["canonical_responses"])
        row["note"] = "observed_in_selected_canonical_window_not_physical_provider_count"
        # Duplicate registration events, conflicting neutral linkage and the
        # same ref associated with different physical records must not add
        # multiple usage records or justify a material read.
        unique_requests = {req for _, req in entry_requests}
        if (not entry_requests or len(unique_requests) != 1
                or len(row["canonical_responses"]) != len(entry_requests)
                or row["linkage"] == "ambiguous_or_incomplete_relation"):
            if include_usage and row["canonical_responses"]:
                for entry in row["canonical_responses"]:
                    entry["body_usage"] = "ambiguous_or_incomplete_registration"
            continue
        req = next(iter(unique_requests))
        if len(resource_attempts[req.resource_ref]) != 1:
            for entry, _ in entry_requests:
                entry["body_usage"] = "resource_association_conflict" if include_usage else "not_requested"
            continue
        if observe_material is None:
            continue
        observation = observe_material(req, include_usage)
        first = entry_requests[0][0]
        first.update(observation)
        for entry, _ in entry_requests[1:]:
            entry["availability"] = first["availability"]
            entry["body_usage"] = "same_exact_response_already_represented" if include_usage else "not_requested"
        if include_usage and isinstance(first["usage"], Mapping):
            observed_material_count += 1
            usage_shapes[first["usage"]["usage_shape"]] += 1
            for k, value in first["usage"]["fields"].items():
                (represented_fields if value is not None else unknown_fields)[k] += 1
            provider = row["provider"] or {}
            invocations = row["invocations"]
            # Aggregate only established meter semantics and identical actual
            # conditions, including effort. The original selected evidence here
            # does not establish effort: the backend config alone does not
            # encode it. Retain per-response numbers and coverage without
            # any cross-attempt subtotal. Do not read further source material.
            if (provider.get("response_protocol") == "openai_chat_completions/v1"
                    and first["usage"]["usage_shape"] == "normalized_three_field_shape"
                    and len(invocations) == 1 and all(provider.get(k) for k in (
                       "backend", "backend_config_version_id", "model", "reasoning_effort"))
                    and invocations[0]["model_condition"] and invocations[0]["kind"]):
                group = (provider["backend"], provider["backend_config_version_id"], provider["model"],
                         invocations[0]["model_condition"], invocations[0]["kind"], provider["response_protocol"],
                         provider["reasoning_effort"])
                comparable_groups[group].append(first["usage"]["fields"])
    meter_groups = []
    for group, field_rows in comparable_groups.items():
        fields = {}
        for key in _USAGE_FIELDS[:3]:
            known = [v[key] for v in field_rows if v[key] is not None]
            fields[key] = {"known_subtotal": sum(known) if known else None,
                           "known": len(known), "unknown": len(field_rows) - len(known),
                           "observed_group_denominator": len(field_rows)}
        meter_groups.append({"backend": group[0], "backend_config_version_id": group[1], "model": group[2],
                             "model_condition": group[3], "invocation_kind": group[4], "protocol": group[5],
                             "reasoning_effort": group[6],
                             "semantics": "reported_normalized_three_fields_selected_observed_subset", "fields": fields})

    # Known fields are exactly numeric reported values. No sum for mixed or
    # unestablished meter semantics, even if field names and model labels match.
    # Usage quantities do not prove upstream model requests, bill, or API.
    return {"schema": _SCHEMA, "read_only": True, "mode": "U" if include_usage else "M",
            "source": source, "registry_accounting": accounting,
            "attempts": list(rows.values()), "observed_attempt_identity_groups": len(rows),
            "unassociated_attempt_events": unassociated,
            "loop_terminal_observations": stops,
            "tools": _project_actions(records, events),
            "usage_coverage": {"state": "not_requested" if not include_usage else "selected_canonical_observations_only",
                "body_usage_observations": observed_material_count, "reported_shapes": dict(usage_shapes),
                "attempt_groups_with_canonical_registrations": canonical_groups,
                "canonical_groups_without_body_observation": canonical_groups - observed_material_count if include_usage else None,
                "reported_meter_subtotals": meter_groups,
                "known_field_observations": {k: represented_fields[k] for k in _USAGE_FIELDS} if include_usage else None,
                "unknown_field_observations_for_observed_bodies": {k: unknown_fields[k] for k in _USAGE_FIELDS} if include_usage else None,
                "aggregate_usage": None, "aggregate_reason": "no_all_run_token_total_without_proven_scope_coverage_and_meter_semantics",
                "provider_model_request_count": None, "paid_model_cost": None},
            "engineering": {"observed_event_timestamps": "Registry events only, not hardware or backend elapsed",
                            "process_cpu": None, "process_wall": None, "memory": None, "physical_io": None,
                            "raw_process_exit": None, "actual_external_api_count": None,
                            "business_adoption": None}}


def _actual_material_observer(core, kernel, read):
    """Trusted local original exact-current descriptor and optional body path."""
    from .collaboration.material_read_policy import (
        MaterialReadPolicyError, project_material_fields, require_untracked_material_read,
    )
    from .registry.errors import ResourceIntegrityFault, UnknownResourceVersion
    from .registry.object_store import ObjectIntegrityError
    from .registry.publication import _resource_from_payload, _version_from_payload, _ref_payload
    from .response_protocol import (PublishedLLMResponse, LLMResponseProtocolError,
                                    observe_registered_llm_response)

    def observe(request, include_usage):
        result = {"availability": "not_observed", "material_access": "not_observed",
                  "body_usage": "not_requested" if not include_usage else "not_established",
                  "usage": None}
        resource = _resource_from_payload(_resource_wire(request.resource_ref))
        if not include_usage:
            # Current original structural public projection, but no body read.
            try:
                _, policy = project_material_fields(core, resource, {})
            except MaterialReadPolicyError as exc:
                result["availability"] = "unknown"
                result["material_access"] = exc.code
                return result
            result["availability"] = "available" if policy is None else policy["availability"]
            result["material_access"] = "untracked_allowed_at_observation" if policy is None else policy["material_access"]
            return result

        # This exact original current untracked-material gate is necessary
        # before resolving/reading any canonical response bytes. A current
        # denial, disabled/unknown or governed result never falls back to raw
        # response, new registration, release, delivery or prior receipt.
        try:
            require_untracked_material_read(core, resource, purpose="execution_report_usage")
        except MaterialReadPolicyError as exc:
            result["availability"] = ("available" if exc.code == "GOVERNED_DELIVERY_REQUIRED"
                                      else "disabled" if exc.code == "MATERIAL_DISABLED" else "unknown")
            result["material_access"] = exc.code
            result["body_usage"] = "not_read_original_material_gate"
            return result
        result["availability"] = "available"
        result["material_access"] = "untracked_allowed_at_observation"
        if (request.response_bound is None or request.response_bound < 1
                or type(request.model_condition) is not str or not request.model_condition):
            result["body_usage"] = "not_read_original_response_bound_or_identity_unknown"
            return result
        bound = min(request.response_bound, _DEFAULT_RESPONSE_BOUND)
        if request.size > bound:
            result["body_usage"] = "not_read_existing_response_bound"
            return result
        try:
            prepared = kernel._prepared_reference(resource, view=read.cut.view)
        except UnknownResourceVersion:
            result["body_usage"] = "not_read_exact_response_unavailable"
            return result
        metadata = prepared.metadata
        extension = metadata.get("extensions", {}).get("registry.llm_response/v1", {})
        # This is the actual selected event/registered envelope association,
        # not additional authorization nor a guessed matching by text.
        if (prepared.size != request.size or metadata.get("origin_kind") != "llm_response"
                or metadata.get("content_schema_ref") != "runtime/llm_response_envelope/v1"
                or metadata.get("task_ref") != _ref_payload(read.task_ref)
                or extension.get("llm_invocation_attempt_ref") != _wire(request.neutral_ref)
                or extension.get("llm_invocation_ref") != _wire(request.invocation_ref)
                or extension.get("model_condition") != request.model_condition):
            result["body_usage"] = "not_read_exact_canonical_response_identity_not_established"
            return result
        authority = PublishedLLMResponse(
            resource, _version_from_payload(_wire(request.neutral_ref)),
            _version_from_payload(_wire(request.invocation_ref)), request.model_condition,
            prepared.size, "llm_response_envelope/v1")
        try:
            payload = core.object_store.read_registered(prepared, max_bytes=bound)
            observed = observe_registered_llm_response(payload, authority)
        except (ObjectIntegrityError, LLMResponseProtocolError, ResourceIntegrityFault):
            result["body_usage"] = "original_response_read_or_protocol_unavailable"
            return result
        result["body_usage"] = "canonical_response_observed"
        result["usage"] = _usage_fields(observed.usage)
        return result

    return observe


def project_registry_execution_report(run_dir: Path, *, catalog, include_usage=False, capability_facts=False):
    """Trusted local ordinary inspection of exactly the selected existing Run.

    A current stable cut is checked again before returned JSON. No retry.
    Stock catalog only through the ordinary CLI; an incompatible custom source
    is not opened by loading an arbitrary execution profile or plugin.
    """
    from .registry._registry import _RegistryCore
    from .registry.resource_service import _ResourceServiceKernel
    from .registry.run_authority import read_run_execution, RunReadCut
    from .registry.schema_catalog import SchemaCatalog
    from .registry.publication import _version_from_payload, _ref_payload
    from .collaboration.sources import get_local_source_identity

    if not isinstance(run_dir, Path) or not isinstance(catalog, SchemaCatalog):
        raise TypeError("selected execution report requires pathlib.Path and SchemaCatalog")
    if type(capability_facts) is not bool or (capability_facts and include_usage):
        raise ValueError("capability facts use metadata-only report mode")
    core = _RegistryCore(run_dir.resolve(), create=False, read_only=True, catalog=catalog)
    kernel = _ResourceServiceKernel(core)
    cut = RunReadCut.capture(core)
    read = read_run_execution(core, kernel, cut=cut)
    local_identity = get_local_source_identity(core)
    source_id = None
    if local_identity is not None:
        if local_identity.task_ref != read.task_ref or local_identity.native_run_ref != read.run_ref:
            raise ValueError("original source identity differs from selected current Registry Run")
        source_id = local_identity.source_id
    terminal = read.terminal
    source = {"source_id": source_id, "source_identity": "registered" if source_id is not None else "local_unbound",
        "task_ref": _ref_payload(read.task_ref), "run_ref": _ref_payload(read.run_ref),
        "authority_ref": _ref_payload(read.authority_ref), "checkpoint_ref": _ref_payload(read.checkpoint_ref),
        "execution_generation": read.execution_generation, "head_ordinal": cut.physical_head,
        "writer_fencing_epoch": cut.writer_epoch, "native_execution_status": read.status,
        "terminal": None if terminal is None else {
            "evidence_ref": _ref_payload(terminal.evidence_ref), "result_ref": _ref_payload(terminal.result_ref),
            "checkpoint_ref": _ref_payload(terminal.checkpoint_ref), "index_ref": _ref_payload(terminal.index_ref),
            "outcome": terminal.run_outcome, "published_at": _time(terminal.published_at)},
        "physical_worker_state": None, "business_completion": None,
        "historical_event_generation": "not_established_by_current_generation",
        "source_scope": "one_explicit_existing_local_run_current_canonical_cut"}
    events = []
    observed_net_ids = set()
    observed_round_ids = set()
    # Existing canonical API. It hydrates the selected source's event inventory
    # even before any filter; this requires legitimate whole metadata handling.
    for e in core.event_store.events_for_view(cut.view):
        if e.task_id != cut.task_id:
            raise ValueError("canonical event is outside selected Registry task")
        if e.net_instance_id is not None:
            observed_net_ids.add(str(e.net_instance_id))
        if e.task_round_id is not None:
            observed_round_ids.add(str(e.task_round_id))
        events.append({"event_id": str(e.event_id), "event_type": e.event_type, "task_id": str(e.task_id),
            "ordinal": e.ordinal, "transaction_id": str(e.transaction_id),
            "writer_fencing_epoch": e.writer_fencing_epoch, "occurred_at": e.occurred_at,
            "recorded_at": e.recorded_at, "aggregate_id": e.aggregate_id,
            "producer_invocation_id": (str(e.producer_invocation_id)
                                       if e.producer_invocation_id is not None else None),
            "payload": e.payload})
    source["observed_canonical_net_instance_ids"] = sorted(observed_net_ids)
    source["observed_canonical_round_ids"] = sorted(observed_round_ids)
    source["current_business_vs_execution_pn"] = "not_reclassified_use_original_viewer"
    records = {}
    for kind in _RECORD_TYPES:
        # Only required canonical record classes in the same original cut.
        # Exact metadata via the existing Kernel, not a raw content read.
        for row in core.event_store.canonical_object_rows(through_ordinal=cut.physical_head, object_type=kind):
            ref = (kind, str(row["logical_id"]), str(row["version_id"]))
            actual = kernel._exact_object_for_view(cut.view, _version_from_payload(_wire(ref)), expected_type=kind)
            records[ref] = dict(actual.metadata)
    links = []
    for row in core.event_store.relation_rows_for_view(cut.view, relation_type="derived_from"):
        if row["strength"] != "strong":
            continue
        left = _ref(json.loads(row["source_json"]), relation=True)
        right = _ref(json.loads(row["target_json"]), relation=True)
        if left is not None and left[0] == _NEUTRAL and right is not None and right[0] == _PROVIDER:
            links.append((left, right))
    counts = core.event_store.actual_model_call_counts()
    limit = core.event_store.actual_model_call_limit()
    accounting = {"scope": "original_cumulative_task_accounting_not_visible_canonical_attempt_subset",
                  "original_returned_count": counts[0], "original_excess_count": counts[1],
                  "original_limit": limit,
                  "physical_model_calls": None, "model_cost": None}
    result = project_selected_execution(source=source, records=records, events=events, links=links,
        accounting=accounting, include_usage=include_usage,
        observe_material=_actual_material_observer(core, kernel, read))
    if capability_facts:
        from .capability_facts import project_capability_facts
        from .delegated_capability_facts import project_children
        child_facts = project_children(core, kernel, cut, read, records, events, result)
        result = project_capability_facts(source, records, events, result)
        # Add only a proved delegated sub-block; do not change ordinary
        # action association, its count, or any Observer/Reader projection.
        for row in result["invocations"]:
            fact = child_facts.get(_ref(row["invocation_ref"]))
            if fact is not None:
                row["delegated_parent_relation"] = fact
    rendered = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    cut.assert_unchanged(core)
    return rendered


__all__ = ("project_registry_execution_report", "project_selected_execution")
