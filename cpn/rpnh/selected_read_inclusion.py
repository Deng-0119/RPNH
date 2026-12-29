"""Trusted local selected registered read inclusion, using the original exact proof.

No Viewer, grant, delivery, completion, model or writer authority. The exact
current cut permits this observer to use only the three necessary bodies, and
each body is subject to the existing current material policy.
"""
from __future__ import annotations

import json
from pathlib import Path

from cpn.components.agent_loop.content_coverage import (
    ReadCoverageSnapshot, select_read_inclusion_plan, verify_selected_read_inclusion,
    _plain, _resource_version, _key,
)
from .registry.schema_catalog import SchemaCatalog

_RECORD_TYPES = ("agent_loop/v1", "agent_action/v2", "agent_action/v3",
    "llm_call_spec/v2", "llm_invocation_spec/v1", "provider_attempt_spec/v1")
_EVENT_TYPES = ("agent_action_settled/v1", "agent_turn_recorded/v2",
    "resource_delivery_acknowledged/v1")
_MAX_RECORDS = 20000
_MAX_EVENTS = 100000
_MAX_MATERIAL = 4 * 1024 * 1024


def project_selected_registered_read_inclusion(run_dir: Path, *, catalog,
                                                action_version_id, invocation_version_id):
    """One selected existing ordinary Run. Select exact version IDs, not text."""
    from .registry._registry import _RegistryCore
    from .registry.resource_service import _ResourceServiceKernel
    from .registry.run_authority import read_run_execution, RunReadCut
    from .registry.identities import TypedId
    if (not isinstance(run_dir, Path) or not isinstance(catalog, SchemaCatalog)
            or type(action_version_id) is not str or type(invocation_version_id) is not str):
        raise TypeError("selected read proof requires explicit local Run and exact version IDs")
    av,nv=TypedId.parse(action_version_id),TypedId.parse(invocation_version_id)
    core=_RegistryCore(run_dir.resolve(),create=False,read_only=True,catalog=catalog)
    kernel=_ResourceServiceKernel(core)
    cut=RunReadCut.capture(core)
    read=read_run_execution(core,kernel,cut=cut)
    return _project_selected_at_cut(core,kernel,cut,read,av,nv)


def _project_selected_at_cut(core,kernel,cut,read,av,nv,*, investigation_materials=None):
    # Internal trusted local operation only. A held cut is not user-supplied.
    from .registry.identities import TypedId
    from .registry.publication import _version_from_payload, _ref_payload, _resource_from_payload
    from .collaboration.sources import get_local_source_identity
    from .collaboration.material_read_policy import (
        MaterialReadPolicyError, require_untracked_material_read,
    )
    from .registry.errors import ResourceIntegrityFault, UnknownResourceVersion
    from .registry.object_store import ObjectIntegrityError
    if investigation_materials is not None:
        cut.assert_unchanged(core)
    identity=get_local_source_identity(core)
    if identity is not None and (identity.task_ref != read.task_ref or identity.native_run_ref != read.run_ref):
        raise ValueError("selected local source differs from original current Run")
    store = core.event_store
    answer = {"schema_version": "rpnh/selected_registered_read_inclusion/v1",
              "source_scope": "one_explicit_existing_local_run_current_canonical_cut",
              "source_id": None if identity is None else identity.source_id,
              "task_ref": _ref_payload(read.task_ref), "run_ref": _ref_payload(read.run_ref),
              "current_run_authority_ref": _ref_payload(read.authority_ref),
              "head_ordinal": cut.physical_head, "writer_epoch": cut.writer_epoch,
              "current_execution_generation": read.execution_generation,
              "historical_action_generation": "not_established_by_current_generation",
              "requested_action_version_id": str(av), "requested_llm_invocation_version_id": str(nv),
              "registered_request": "not_established", "inclusion": "not_established",
              "material_reads": [], "wire": "NOT_CHECKED", "semantic_use": "UNKNOWN",
              "decision_influence": None, "task_quality": None, "token_savings": None}
    def finish(reason=None):
        if reason is not None:
            answer["reason"] = reason
        cut.assert_unchanged(core)
        return answer

    records = {}
    def add(row, ordinal=None):
        ref = {"entity_type": row["object_type"], "logical_id": row["logical_id"],
               "version_id": row["version_id"]}
        key = _key(ref)
        if key not in records:
            if len(records) >= _MAX_RECORDS:
                raise ValueError("selected exact invocation metadata exceeds original coverage bound")
            obj = kernel._exact_object_for_view(cut.view, _version_from_payload(ref),
                                                 expected_type=ref["entity_type"])
            if ordinal is None:
                version = TypedId.parse(ref["version_id"])
                effective = store.canonical_object_publication_ordinal(
                    version, through_ordinal=cut.physical_head)
                if type(effective) is not int or not 0 < effective <= cut.physical_head:
                    raise ValueError("selected metadata has no exact canonical publication")
                # The current canonical cut and its effective publication
                # remain the authority. The original coverage algorithm
                # compares actual producer events, not aggregate promotion.
                event = store.object_publication_event(version, object_type=ref["entity_type"])
                if (str(event.event_id) != str(row["published_event_id"])
                        or str(event.transaction_id) != str(row["transaction_id"])
                        or type(event.ordinal) is not int
                        or not 0 < event.ordinal <= effective):
                    raise ValueError("selected metadata original publication differs")
                ordinal = event.ordinal
            if type(ordinal) is not int:
                raise ValueError("selected metadata has no exact canonical publication")
            records[key] = {"ref": ref, "record": _plain(obj.metadata), "ordinal": ordinal,
                            "producer_invocation_id": row["producer_invocation_id"],
                            "transaction_id": row["transaction_id"]}
        return records[key]

    def exact(ref, expected=None):
        if not isinstance(ref, dict):
            return None
        v = _version_from_payload(ref)
        row = store.canonical_object_row(v.version_id, through_ordinal=cut.physical_head)
        if row is None:
            return None
        if (str(v.entity_id) != row["logical_id"] or v.entity_type != row["object_type"]
                or (expected is not None and v.entity_type != expected)):
            return None
        return add(row)

    action_row = store.canonical_object_row(av, through_ordinal=cut.physical_head)
    invocation_row = store.canonical_object_row(nv, through_ordinal=cut.physical_head)
    if action_row is None or action_row["object_type"] != "agent_action/v2":
        return finish("selected_exact_canonical_read_action_unavailable")
    if invocation_row is None or invocation_row["object_type"] != "llm_invocation_spec/v1":
        return finish("selected_exact_canonical_neutral_invocation_unavailable")
    action, neutral = add(action_row), add(invocation_row)
    ar, nr = action["ref"], neutral["ref"]
    answer.update(selected_action_ref=ar, selected_llm_invocation_ref=nr)
    a = action["record"]
    loop = exact(a.get("agent_loop_ref"), "agent_loop/v1")
    if loop is None:
        return finish("selected_exact_agent_loop_unavailable")
    actual_invocation = exact(loop["record"].get("invocation_ref"), "invocation/v1")
    if actual_invocation is None:
        return finish("selected_exact_execution_invocation_unavailable")
    own = actual_invocation["ref"]
    binding = actual_invocation["record"].get("operation_binding_ref")
    firing = actual_invocation["record"].get("own_transition_firing_ref")
    neutral_loop = exact(neutral["record"].get("agent_loop_ref"), "agent_loop/v1")
    if (loop["record"].get("operation_binding_ref") != binding or neutral_loop is None
            or neutral_loop["ref"]["logical_id"] != loop["ref"]["logical_id"]
            or neutral_loop["record"].get("invocation_ref") != own
            or neutral_loop["record"].get("operation_binding_ref") != binding
            or action["producer_invocation_id"] != own["logical_id"]
            or neutral["producer_invocation_id"] != own["logical_id"]
            or exact(binding, "operation_binding/v1") is None
            or exact(firing, "transition_firing/v1") is None):
        return finish("selected_scope_or_original_firing_not_established")
    answer.update(execution_invocation_ref=own, operation_binding_ref=binding, transition_firing_ref=firing)

    # Narrow original canonical predicate at this captured current cut. Keep
    # every eligible/competing producer in the same actual invocation; no
    # unrelated request/response body is loaded to locate the selected pair.
    upper = cut.physical_head
    obj_pred = store._canonical_member_sql(member_kind="object",
        member_identity_sql="o.version_id", published_event_sql="e.ordinal")
    event_pred = store._canonical_member_sql(member_kind="event",
        member_identity_sql="e.event_id", published_event_sql="e.ordinal")
    ph = ",".join("?" for _ in _RECORD_TYPES)
    eh = ",".join("?" for _ in _EVENT_TYPES)
    with store.connection_scope() as db:
        selected_rows = db.execute(
            "SELECT o.*,e.ordinal AS publication_ordinal FROM objects o JOIN events e "
            "ON e.event_id=o.published_event_id WHERE o.producer_invocation_id=? "
            f"AND o.object_type IN ({ph}) AND " + obj_pred
            + " ORDER BY e.ordinal LIMIT ?",
            (own["logical_id"], *_RECORD_TYPES, *((upper,) * 4), _MAX_RECORDS + 1)).fetchall()
        raw_events = db.execute(
            "SELECT e.* FROM events e WHERE e.task_id=? AND e.producer_invocation_id=? "
            f"AND (e.event_type IN ({eh}) OR e.event_type GLOB 'provider_attempt_*') AND "
            + event_pred + " ORDER BY e.ordinal LIMIT ?",
            (str(cut.task_id), own["logical_id"], *_EVENT_TYPES, *((upper,) * 4), _MAX_EVENTS + 1)).fetchall()
    if len(selected_rows) > _MAX_RECORDS or len(raw_events) > _MAX_EVENTS:
        return finish("selected_invocation_metadata_exceeds_original_coverage_bound")
    for r in selected_rows:
        add(r, r["publication_ordinal"])
    events = []
    for r in raw_events:
        e = store._row_to_envelope(r)
        if str(e.task_id) != str(cut.task_id) or str(e.producer_invocation_id) != own["logical_id"]:
            raise ValueError("selected event differs from the original invocation")
        events.append({"event_id": str(e.event_id), "event_type": e.event_type, "ordinal": e.ordinal,
                       "task_id": str(e.task_id), "producer_invocation_id": str(e.producer_invocation_id),
                       "transaction_id": str(e.transaction_id), "payload": _plain(e.payload)})

    def snapshot(reader):
        return ReadCoverageSnapshot(tuple(records.values()), tuple(events), reader, own, binding,
                                    firing, str(cut.task_id), upper, _MAX_MATERIAL)
    plan = select_read_inclusion_plan(snapshot(lambda *_: None), action_ref=ar,
                                     invocation_ref=nr, cutoff=upper)
    answer["registered_request"] = plan.get("registered_request_identity", "not_established")
    if "request_resource_ref" in plan:
        answer["selected_request_resource_ref"] = plan["request_resource_ref"]
    if "source_ref" in plan:
        answer["selected_source_resource_ref"] = plan["source_ref"]
    if "call_ref" in plan:
        answer["selected_llm_call_ref"] = plan["call_ref"]
    if plan["state"] != "selected":
        return finish(plan["reason"])

    # The old proof needs only these exact materials and their original two
    # read acknowledgements. Related boundary receipts are metadata only.
    chosen_call = records[_key(plan["call_ref"])]
    for delivery_ref in (a["result_metadata"]["use_receipt_ref"],
                         chosen_call["record"].get("terminal_delivery_ref")):
        delivery = exact(delivery_ref, "resource_delivery/v1")
        if delivery is None or exact(delivery["record"].get("boundary_receipt_ref"),
                                     "delivery_boundary_receipt/v1") is None:
            return finish("selected_original_delivery_receipt_unavailable")
    roles = {"source": plan["source_ref"], "selected_request": plan["request_resource_ref"],
             "origin_response": plan["origin_response_ref"]}
    for name, resource in roles.items():
        if exact(_resource_version(resource), "resource_version/v1") is None:
            return finish("selected_original_" + name + "_unavailable_in_current_cut")
    answer["selected_origin_response_ref"] = roles["origin_response"]
    permitted = {}
    for name, resource in roles.items():
        permitted.setdefault(_key(resource), {"ref": resource, "roles": []})["roles"].append(name)
    prepared = {}
    blocked = False
    gated = False
    def gate_all():
        nonlocal blocked, gated
        if gated:
            return
        gated = True
        # Gate every exact body separately before opening any. A denied
        # source cannot be reobtained through a permitted embedded request.
        for key, item in permitted.items():
            resource = _resource_from_payload(item["ref"])
            rec = {"roles": item["roles"], "access": "not_established",
                   "read_attempted": False, "actual_read_bytes": None}
            answer["material_reads"].append(rec)
            try:
                require_untracked_material_read(core, resource, purpose="selected_read_inclusion")
                rec["access"] = "untracked_allowed_at_observation"
                obj = kernel._prepared_reference(resource, view=cut.view)
                if obj.metadata.get("task_ref") != _ref_payload(read.task_ref) or obj.size > _MAX_MATERIAL:
                    rec["access"] = "original_scope_or_material_bound_not_established"
                    blocked = True
                else:
                    prepared[key] = (obj, rec)
            except MaterialReadPolicyError as exc:
                rec["access"] = exc.code
                blocked = True
            except (UnknownResourceVersion, ResourceIntegrityFault):
                rec["access"] = "exact_current_material_unavailable"
                blocked = True

    def read_material(ref, limit):
        key = _key(ref)
        if key not in permitted:
            return None
        gate_all()
        if blocked or key not in prepared:
            return None
        obj, rec = prepared[key]
        if obj.size > limit or rec["read_attempted"]:
            return None
        rec["read_attempted"] = True
        try:
            if investigation_materials is not None:
                cut.assert_unchanged(core)
                for item in permitted.values():
                    require_untracked_material_read(core,_resource_from_payload(item["ref"]),
                        purpose="selected_read_inclusion")
                if key in investigation_materials:
                    raw=investigation_materials[key]
                    if len(raw)>limit:
                        return None
                    return raw
            raw = core.object_store.read_registered(obj, max_bytes=min(limit, _MAX_MATERIAL))
            if (investigation_materials is not None and
                    sum(map(len,investigation_materials.values()))+len(raw)<=_MAX_MATERIAL):
                investigation_materials[key]=raw
        except (ObjectIntegrityError, UnknownResourceVersion, ResourceIntegrityFault, MaterialReadPolicyError):
            rec["access"] = "exact_original_body_read_unavailable"
            return None
        rec["actual_read_bytes"] = len(raw)
        return raw

    observed = verify_selected_read_inclusion(snapshot(read_material), action_ref=ar,
                                             invocation_ref=nr, cutoff=upper)
    answer.update(inclusion=observed["state"], proofs=observed["evidence"],
                  observation=observed.get("observation"), errors=observed.get("errors", []),
                  included_entire_source=observed.get("included_entire_source"))
    if blocked:
        return finish("required_selected_current_body_gate_not_established")
    return finish()


__all__ = ("project_selected_registered_read_inclusion",)
