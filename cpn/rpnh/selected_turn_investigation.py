"""Opt-in selected-turn investigation: one current, already-authorized read.

This composes stock scoped metadata/proofs without creating a grant, new
Registry schema, telemetry or execution. The selection is explicit. The
observer and trusted local Run paths acquire their own original cuts.
"""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from .registry.schema_catalog import SchemaCatalog, SchemaGovernanceError, canonical_json
from .registry.identities import TypedId
from .registry.publication import _ref_payload, _resource_from_payload
from .collaboration.registry_read_contracts import RegistryReadSessionError, ReadLimits
from .collaboration.selected_execution_review import (
    _REQUIRED, _OPTIONAL, _ref, _local, _ScopedReview, _review_selected_facts,
    _selected_action_facts, _authorized_event_fact, _exact_provider_binding,
    _PROOF_EVENTS, _SELF, _HEADERS, TURN_FIELDS, SETTLEMENT_FIELDS, enabled,
)

SCHEMA="rpnh/selected_turn_investigation/v1"
_FULL_READ="full_requested_slice_in_registered_submitted_request"
_EOF_LOCATOR_REASON="exact_registered_managed_eof_locator_no_content"
_UNKNOWN={"state":"UNKNOWN","wire":"NOT_CHECKED","semantic_use":"UNKNOWN"}
_SEPARATE={"NOT_DISCLOSED","NOT_PRESENT_AT_CUT","MATERIAL_ACCESS_NOT_GRANTED"}
_ROUND_KEYS={k:v for k,v in {**_REQUIRED,**_OPTIONAL}.items() if k not in {"run","action"}}


def _validate_selection(selection, limits):
    required={"source_id","run","rounds","actions"}
    if (type(selection) is not dict or not required <= set(selection)
            or set(selection)-required-{"inspect_selected_materials"}):
        raise RegistryReadSessionError("INVALID_QUERY")
    if len(canonical_json(selection))>limits.max_query_bytes:
        raise RegistryReadSessionError("LIMIT_EXCEEDED")
    sid=selection["source_id"]
    rounds, actions = selection["rounds"], selection["actions"]
    inspect=selection.get("inspect_selected_materials",False)
    if (type(rounds) is not list or not 1<=len(rounds)<=2
            or type(actions) is not list or not actions or type(inspect) is not bool):
        raise RegistryReadSessionError("INVALID_QUERY")
    try:
        run=_ref(sid,selection["run"],_REQUIRED["run"])
        refs=[]
        for row in rounds:
            if (type(row) is not dict or not {"neutral","attempt"}<=set(row)
                    or set(row)-set(_ROUND_KEYS)
                    or ("provider" in row and "call" not in row)
                    or ("materialization" in row and "provider" not in row)):
                raise RegistryReadSessionError("INVALID_QUERY")
            refs.append({"run":run, **{k:_ref(sid,v,_ROUND_KEYS[k]) for k,v in row.items()}})
        targets=[_ref(sid,x,_OPTIONAL["action"]) for x in actions]
        if (len(set(targets))!=len(targets)
                or len({x["neutral"] for x in refs})!=len(refs)):
            raise RegistryReadSessionError("INVALID_QUERY")
    except (KeyError,ValueError,TypeError,AttributeError) as exc:
        raise RegistryReadSessionError("INVALID_QUERY") from exc
    return sid,refs,targets,inspect



def _exact_managed_recipe_projection(action_ref, action, recipe):
    """Recognize only existing closed renderer/page/reference shapes.

    A managed returned action is not a model-delivery record. The registered
    successor recipe is the separate source of inclusion evidence; invalid
    locators, bare IDs and generic text truncation prove nothing here.
    """
    from cpn.components.agent_loop.managed_output import (
        render_managed_output, validate_managed_output_page,
        serialized_managed_json, MANAGED_OUTPUT_READER,
    )
    source=serialized_managed_json(action["output"])
    metadata={"kind":"managed_native_plugin_result/v1","output":action["output"],
        "terminal_receipt_ref":action["terminal_receipt_ref"]}
    # The no-reader renderer supplies the exact (closed) full result shape.
    expected=render_managed_output(metadata,action_ref,reader_available=False,
        max_bytes=len(source.encode())+len(canonical_json(action_ref))+len(canonical_json(metadata))+512)
    states=[]
    for message in recipe["messages"]:
        if message.get("role")!="tool" or not isinstance(message.get("content"),str):
            continue
        try:
            body=json.loads(message["content"])
        except ValueError:
            continue
        if not isinstance(body,dict) or body.get("agent_action_ref")!=action_ref:
            continue
        if body.get("terminal_receipt_ref")!=action["terminal_receipt_ref"]:
            return None
        kind=body.get("kind")
        if kind=="managed_native_plugin_result/v1":
            if (message.get("tool_call_id")!=action["tool_call_id"]
                    or serialized_managed_json(body)!=serialized_managed_json(expected)):
                return None
            states.append("full")
        elif kind=="managed_output_page/v1":
            try:
                validate_managed_output_page(body)
            except ValueError:
                return None
            offset,text=body["offset_chars"],body["content"]
            if body["total_chars"]!=len(source) or text!=source[offset:offset+len(text)]:
                return None
            # The stock renderer permits a cursor exactly at EOF. Its valid
            # empty page proves only the locator, never a visible source slice.
            states.append("eof_reference" if offset==len(source) and not text else
                "full" if offset==0 and text==source else "bounded")
        elif kind=="tool_result_reference/v1":
            # Exactly the compact.py bound_tool_result_groups page locator.
            if (set(body)!={"kind","result_kind","agent_action_ref","terminal_receipt_ref",
                    "reader","offset_chars","total_chars"}
                    or body["result_kind"]!="managed_output_page/v1"
                    or body["reader"]!=MANAGED_OUTPUT_READER
                    or type(body["offset_chars"]) is not int
                    or type(body["total_chars"]) is not int
                    or body["total_chars"]!=len(source)
                    or not 0<=body["offset_chars"]<=len(source)):
                return None
            states.append("eof_reference" if body["offset_chars"]==len(source) else "reference")
        # Other exact locators, e.g. an archive or mirror, are not equivalent
        # to this particular stock renderer/page projection.
    return next((state for state in ("full","bounded","reference","eof_reference") if state in states),None)

def _provider_submission(r, provider, owner):
    """Only exact stock attempt event facts, using original event-field authority."""
    events=[]
    for kind,fields in _PROOF_EVENTS.items():
        if not kind.startswith("provider_attempt_"):
            continue
        if kind not in {d.name for d in r.core.catalog.definitions() if d.category=="event"}:
            continue
        rows=r.event_rows(kind,fields,owner)
        if rows is None:
            return "UNKNOWN"
        events.extend(x for x in rows if x["payload"].get("provider_attempt_ref")==_local(provider)
            and x["payload"].get("provider_attempt_id")==_local(provider)["logical_id"])
    from .agent_result_inspection import _submission
    return _submission(events).upper()


def _round_metadata(r,refs):
    try:
        data=_review_selected_facts(r,refs)
    except RegistryReadSessionError as exc:
        if exc.code not in _SEPARATE:
            raise
        r.final_recheck()
        # Do not signal presence for an undisclosed exact selection.
        return {"state":"UNAVAILABLE","requested_neutral":_local(refs["neutral"]),
                "requested_attempt":_local(refs["attempt"]),"actions":[]}
    # No action content is read by the existing round-only review. Remove the
    # single-pair placeholder; all selected action proofs are below.
    data.pop("registered_action",None)
    data.pop("selected_registered_read_inclusion",None)
    data.pop("source_cut",None)
    data.pop("schema_version",None)
    owner=data["invocation"]["invocation_ref"]["logical_id"]
    bound=refs.get("provider") if data["provider_call"].get("selected_attempt_provider_binding")=="REGISTERED_EXACT_STRONG_RELATION" else None
    if bound is not None:
        data["provider_call"]["provider_submission"]=_provider_submission(r,bound,owner)
    data.update(state="REGISTERED_SELECTION",actions=[])
    r.final_recheck()
    return data


def _round_targets(r,refs,data,targets,inspect):
    if data.get("state")!="REGISTERED_SELECTION":
        return
    owner=data["invocation"]["invocation_ref"]["logical_id"]
    bound=refs.get("provider") if data["provider_call"].get("selected_attempt_provider_binding")=="REGISTERED_EXACT_STRONG_RELATION" else None
    result=[]
    for action in targets:
        pair={"action_ref":_local(action),"registered_action":{"state":"UNKNOWN"},
              "registered_projection":dict(_UNKNOWN,reason="METADATA_ONLY" if not inspect else "UNAVAILABLE")}
        try:
            pair["registered_action"]=_selected_action_facts(r,action,data["neutral"],owner)
            if inspect and bound is not None:
                pair["registered_projection"]=r.proof(action,refs["neutral"],data["invocation"],bound)
            elif inspect:
                pair["registered_projection"]=dict(_UNKNOWN,reason="SELECTED_ATTEMPT_PROVIDER_NOT_ESTABLISHED")
        except RegistryReadSessionError as exc:
            if exc.code not in _SEPARATE:
                raise
            # Fail only the selected target; still require original source
            # access before returning any other legally selected targets.
            r.final_recheck()
            pair["registered_projection"]=dict(_UNKNOWN,reason="SELECTED_TARGET_UNAVAILABLE")
        result.append(pair)
    data["actions"]=result
    r.final_recheck()


def _projection_kind(item):
    p=item["registered_projection"]
    if p.get("state")==_FULL_READ:
        return "full_requested_read_slice"
    if p.get("state")=="REGISTERED_RECIPE_PROJECTION" and p.get("projection") in ("full","bounded","reference"):
        return p["projection"]
    return "unknown"


def _compare(rounds,targets):
    if len(rounds)!=2:
        return {"state":"NOT_REQUESTED","targets":[]}
    b,c=rounds
    unknown={"state":"ADJACENCY_NOT_ESTABLISHED","targets":[]}
    if b.get("state")!="REGISTERED_SELECTION" or c.get("state")!="REGISTERED_SELECTION":
        return unknown
    bn,cn=b["neutral"],c["neutral"]
    bt=b["registered_turn"].get("event",{}).get("payload",{})
    bp=(bt.get("agent_turn_id"),bt.get("agent_turn_version_id"))
    # Consecutive numbers alone are insufficient: the exact prior recorded
    # turn and same original actual invocation, binding, firing and loop.
    if (bn.get("invocation_kind")!="normal_turn" or cn.get("invocation_kind")!="normal_turn"
            or b["invocation"]!=c["invocation"] or b["firing"]!=c["firing"]
            or b["loop"]["agent_loop_ref"]["logical_id"]!=c["loop"]["agent_loop_ref"]["logical_id"]
            or type(bn.get("turn_sequence")) is not int
            or cn.get("turn_sequence")!=bn["turn_sequence"]+1
            or not all(type(v) is str for v in bp)
            or b["registered_turn"].get("state")!="REGISTERED"):
        return unknown
    exact_prior={"entity_type":"agent_turn/v1","logical_id":bp[0],"version_id":bp[1]}
    if exact_prior not in cn.get("prior_turn_refs",[]):
        return unknown
    rows=[]
    for target,old,new in zip(targets,b["actions"],c["actions"],strict=True):
        old_kind,new_kind=_projection_kind(old),_projection_kind(new)
        old_action=old["registered_action"].get("record")
        new_action=new["registered_action"].get("record")
        state="UNKNOWN"
        # EOF-only locators may identify the original action, but contain no
        # text that could be newly incorporated or carried between recipes.
        eof_only=any(item["registered_projection"].get("reason")==_EOF_LOCATOR_REASON
            for item in (old,new))
        if (not eof_only and old_action is not None and new_action is not None
                and old_action.get("agent_action_ref")==new_action.get("agent_action_ref")==_local(target)):
            if old_kind==new_kind and new_kind!="unknown":
                state="REPEATED_IN_ADJACENT_REGISTERED_RECIPES"
            elif (new_kind!="unknown" and new_action.get("agent_turn_ref")==exact_prior
                    and new_action.get("turn_sequence")==bn["turn_sequence"]
                    and new["registered_action"].get("settlement")=="REGISTERED"
                    and new_action.get("state")=="ACTION_APPLIED"
                    and new["registered_action"]["event"]["ordinal"]>b["registered_turn"]["event"]["ordinal"]):
                # This exact action was newly settled after the baseline's
                # registered response, not inferred merely from a missing old
                # projection. It is not a whole-history first observation.
                state="NEWLY_SETTLED_AFTER_BASELINE_AND_OBSERVED_IN_SELECTED_RECIPE"
        rows.append({"action_ref":_local(target),"baseline_projection":old_kind,
            "selected_projection":new_kind,"relationship":state,"wire":"NOT_CHECKED","semantic_use":"UNKNOWN"})
    return {"state":"EXACT_ADJACENT_TURN_LINK_OBSERVED","targets":rows}


def _compose(r,refs,targets,inspect):
    rounds=[_round_metadata(r,row) for row in refs]
    # Establish both selected round scopes before opening any optional body.
    # All selected rounds must belong to one actual invocation, binding,
    # firing and loop. An ungranted round remains unavailable; authorized
    # targets do not borrow that round's evidence.
    known=[x for x in rounds if x["state"]=="REGISTERED_SELECTION"]
    if len(known)==2 and (known[0]["invocation"]!=known[1]["invocation"]
            or known[0]["firing"]!=known[1]["firing"]
            or known[0]["loop"]["agent_loop_ref"]["logical_id"]!=known[1]["loop"]["agent_loop_ref"]["logical_id"]):
        raise RegistryReadSessionError("INVALID_QUERY")
    for row,data in zip(refs,rounds,strict=True):
        _round_targets(r,row,data,targets,inspect)
    r.final_recheck()
    observed={}
    for round_ in rounds:
        for pair in round_["actions"]:
            action=pair["registered_action"]
            event=action.get("event")
            if action.get("settlement")=="REGISTERED" and event is not None:
                observed[event["event_id"]]={"event_id":event["event_id"],
                    "action_ref":pair["action_ref"],"registered_state":action["record"]["state"]}
    result={"schema_version":SCHEMA,"source_cut":r.cut_dict(),
        "material_mode":"EXPLICIT_SELECTED_PROJECTIONS" if inspect else "METADATA_ONLY",
        "rounds":rounds,"comparison":_compare(rounds,targets),
        "observed_unique_registered_settlements":list(observed.values()),
        "physical_dispatch_count":None,"wire":"NOT_CHECKED","semantic_use":"UNKNOWN",
        "task_effect":None,"token_savings":None}
    if len(canonical_json(result))>r.response_limit():
        raise RegistryReadSessionError("LIMIT_EXCEEDED")
    # Single operation-owned final authority/cut fence, no partial results
    # on access change. Bytes remain private and die with the operation.
    r.final_recheck()
    return result


def investigate_selected_turns(session,selection):
    """Existing opted-in v3 independent Reader, one internal SourceCut."""
    if not enabled(session):
        raise RegistryReadSessionError("UNSUPPORTED_ENTRY_TYPE")
    sid,refs,targets,inspect=_validate_selection(selection,session.limits)
    with session._temporary_cut(sid) as cut:
        r=_ScopedReview(session,cut,refs[0]["run"],refs[0]["neutral"])
        r._investigation_materials={}
        try:
            return _compose(r,refs,targets,inspect)
        finally:
            r._investigation_materials.clear()


class _LocalReview:
    """Only trusted direct local Run; never obtains Observer or writer authority."""
    def __init__(self,run_dir,catalog,sid,run):
        from .registry._registry import _RegistryCore
        from .registry.resource_service import _ResourceServiceKernel
        from .registry.run_authority import RunReadCut, read_run_execution
        from .collaboration.sources import get_local_source_identity
        if not isinstance(run_dir,Path) or not isinstance(catalog,SchemaCatalog):
            raise TypeError("trusted local Run and stock catalog required")
        self.core=_RegistryCore(run_dir.resolve(),create=False,read_only=True,catalog=catalog)
        self.kernel=_ResourceServiceKernel(self.core)
        self.cut=RunReadCut.capture(self.core)
        self.read=read_run_execution(self.core,self.kernel,cut=self.cut)
        identity=get_local_source_identity(self.core)
        if (run.ref!=self.read.run_ref or
                (identity is None and sid!="local-unbound") or
                (identity is not None and (sid!=identity.source_id or
                    identity.task_ref!=self.read.task_ref or identity.native_run_ref!=self.read.run_ref))):
            raise RegistryReadSessionError("NOT_DISCLOSED")
        self.sid=sid;self.task=str(self.cut.task_id)
        self.materials={};self.limits=ReadLimits()
    
    def task_ref(self):return _ref_payload(self.read.task_ref)
    def cut_dict(self):
        return {"source_id":self.sid,"scope":"one_explicit_existing_local_run_current_canonical_cut",
            "head_ordinal":self.cut.physical_head,"writer_epoch":self.cut.writer_epoch,
            "run_ref":_ref_payload(self.read.run_ref)}
    def final_recheck(self):self.cut.assert_unchanged(self.core)
    def response_limit(self):return self.limits.max_response_bytes

    def object_row(self,ref):
        if ref.source_id!=self.sid:raise RegistryReadSessionError("NOT_DISCLOSED")
        row=self.core.event_store.object_row_for_view(self.cut.view,ref.ref.version_id)
        if row is None or (row["object_type"],row["logical_id"],row["version_id"])!=(
                ref.ref.entity_type,str(ref.ref.entity_id),str(ref.ref.version_id)):
            raise RegistryReadSessionError("NOT_PRESENT_AT_CUT")
        return row

    def _record(self,ref,owner=None):
        row=self.object_row(ref)
        if owner is not None and row["producer_invocation_id"]!=owner:
            raise RegistryReadSessionError("NOT_PRESENT_AT_CUT")
        obj=self.kernel._exact_object_for_view(self.cut.view,ref.ref,expected_type=ref.ref.entity_type)
        body=json.loads(canonical_json(obj.metadata))
        ident=_SELF.get(ref.ref.entity_type)
        if ident and (len(ident)==1 and body.get(ident[0])!=_local(ref)
                or len(ident)==2 and tuple(body.get(k) for k in ident)!=(
                    str(ref.ref.entity_id),str(ref.ref.version_id))):
            raise RegistryReadSessionError("INTEGRITY_FAILED")
        self.final_recheck()
        return body

    def record(self,ref,required,*,public=None,owner=None):
        body=self._record(ref,owner)
        if not set(required)<=set(body):
            raise RegistryReadSessionError("NOT_PRESENT_AT_CUT")
        # Same old finite selected-review projection. Never release raw
        # arguments, contents, configuration or unselected producer metadata.
        return {k:deepcopy(body[k]) for k in dict.fromkeys((*required,*(public or ()))) if k in body}

    def event_rows(self,kind,fields,owner):
        rows=self.core.event_store.events_for_view(self.cut.view,event_types=(kind,),producer_invocation_id=owner)
        result=[_authorized_event_fact(e,kind,fields,owner,task=self.task,
            ordinal=self.cut.physical_head,catalog=self.core.catalog) for e in rows]
        self.final_recheck()
        return result

    def provider_binding(self,attempt,provider,owner):
        """Reuse the identical stock original publication/endpoint verifier.
        Only this already trusted Run and the exact requested endpoints.
        """
        store=self.core.event_store
        try:
            a,p=self.object_row(attempt),self.object_row(provider)
            # Existing canonical version-selected relation API, not all-source scan.
            rels=store.relation_rows_for_view(self.cut.view,version_id=attempt.ref.version_id,
                relation_type="derived_from",endpoint="source")
            objects={str(attempt.ref.version_id):a,str(provider.ref.version_id):p}
            events={}
            for row in (a,p,*rels):
                e=store.event_by_id(TypedId.parse(row["published_event_id"],expected="event"))
                if e is None: return False
                events[str(e.event_id)]=e
            keys={}
            for tx in {a["transaction_id"],p["transaction_id"]}:
                commits=store.events_for_view(self.cut.view,event_types=("transaction_committed/v1",),aggregate_id=tx)
                if len(commits)!=1:return False
                e=commits[0]
                with store.connection_scope() as db:
                    row=db.execute("SELECT task_id,idempotency_key,status,writer_epoch FROM transactions WHERE transaction_id=?",(tx,)).fetchone()
                if (row is None or row["status"]!="committed" or row["task_id"]!=self.task
                        or not row["idempotency_key"] or row["idempotency_key"]!=e.idempotency_key
                        or row["writer_epoch"]!=e.writer_fencing_epoch):
                    return False
                keys[tx]=row["idempotency_key"];events[str(e.event_id)]=e
            result=_exact_provider_binding(SimpleNamespace(objects=objects,events=tuple(events.values()),
                relations=rels,publication_transaction_keys=keys),self.task,self.cut.physical_head,attempt,provider,owner)
            self.final_recheck()
            return result
        except (RegistryReadSessionError,ValueError,KeyError,TypeError,AttributeError):
            self.final_recheck()
            return False

    def proof(self,action,neutral,invocation,provider):
        if action is None:return dict(_UNKNOWN,reason="NO_SUPPORTED_SELECTED_ACTION")
        if action.ref.entity_type=="agent_action/v2":
            from .selected_read_inclusion import _project_selected_at_cut
            owner=invocation["invocation_ref"]["logical_id"]
            if self._record(action,owner).get("tool_name")!="read_file":
                return dict(_UNKNOWN,reason="NO_SUPPORTED_SELECTED_ACTION")
            result=_project_selected_at_cut(self.core,self.kernel,self.cut,self.read,action.ref.version_id,
                neutral.ref.version_id,investigation_materials=self.materials)
            if result.get("inclusion")==_FULL_READ and any(p.get("provider_attempt_ref")==_local(provider)
                    for p in result.get("proofs",())):
                return {"state":_FULL_READ,"included_entire_source":result.get("included_entire_source"),
                    "wire":"NOT_CHECKED","semantic_use":"UNKNOWN"}
            return dict(_UNKNOWN,reason="CANONICAL_INCLUSION_NOT_ESTABLISHED")
        # v3 registered projection uses the existing native tool renderer
        # identity matcher. It is not the ordinary-read source-slice proof.
        # Observer path intentionally cannot reach this trusted local method.
        return self._managed_projection(action,neutral,invocation,provider)

    def _managed_projection(self,action,neutral,invocation,provider):
        from .collaboration.material_read_policy import require_untracked_material_read,MaterialReadPolicyError
        from .registry.errors import UnknownResourceVersion,ResourceIntegrityFault
        from .registry.object_store import ObjectIntegrityError
        from .registry.publication import _version_from_payload
        from .registry.event_store import RegistryCorruptError
        from cpn.plugins.managed_tools import managed_call_receipt_refs, LEGACY_RECEIPT_SCHEMA_VERSION
        from cpn.plugins.managed_tools import RECEIPT_SCHEMA_VERSION,VERSIONED_RECEIPT_SCHEMA_VERSION
        from cpn.plugins.api import canonical as plugin_json
        owner=invocation["invocation_ref"]["logical_id"]
        no_proof=dict(_UNKNOWN,reason="CANONICAL_INCLUSION_NOT_ESTABLISHED")
        try:
            a=self._record(action,owner);n=self._record(neutral,owner);p=self._record(provider,owner)
            self.core.catalog.validate_instance("agent_action/v3",category="object",instance=a)
            if (a.get("outcome")!="returned" or a.get("state")!="ACTION_APPLIED"
                    or a.get("model_visible_result_ref") is not None
                    or a.get("non_delivery_reason")!="provider_delivery_not_recorded"
                    or not a.get("terminal_receipt_ref")
                    or n.get("invocation_kind")!="normal_turn"
                    or n.get("invocation_ref")!=invocation["invocation_ref"]
                    or n.get("operation_binding_ref")!=invocation["operation_binding_ref"]
                    or p.get("invocation_ref")!=invocation["invocation_ref"]
                    or p.get("operation_binding_ref")!=invocation["operation_binding_ref"]
                    or p.get("request_resource_ref")!=n.get("request_resource_ref")
                    or a.get("agent_turn_ref") not in n.get("prior_turn_refs",())
                    or a["agent_loop_ref"]["logical_id"]!=n["agent_loop_ref"]["logical_id"]
                    or type(n.get("turn_sequence")) is not int
                    or a["turn_sequence"]>=n["turn_sequence"]):
                return no_proof
            af=_selected_action_facts(self,action,n,owner)
            if (af.get("settlement")!="REGISTERED"
                    or af["event"]["payload"].get("expected_revision")!=a.get("expected_revision")):
                return no_proof
            origin=[x for x in self.event_rows("agent_turn_recorded/v2",TURN_FIELDS,owner)
                if x["payload"].get("agent_turn_id")==a["agent_turn_ref"]["logical_id"]
                and x["payload"].get("agent_turn_version_id")==a["agent_turn_ref"]["version_id"]
                and x["payload"].get("sequence")==a["turn_sequence"]
                and x["payload"].get("agent_loop_id")==a["agent_loop_ref"]["logical_id"]]
            if len(origin)!=1:
                return no_proof
            # Exactly two already-located original resources, not a second
            # result reference (v3's model_visible_result_ref is always null).
            # The receipt is a native managed receipt, not an AgentLoop input:
            # use the existing exact canonical object path, as stock managed
            # receipt inspection does. General consumer _prepared_reference
            # is only appropriate for the registered request recipe.
            receipt_raw,request_raw=a["terminal_receipt_ref"],n["request_resource_ref"]
            receipt_ref,request_ref=map(_resource_from_payload,(receipt_raw,request_raw))
            if receipt_ref==request_ref:
                return no_proof
            refs=(receipt_ref,request_ref)
            for ref in refs:
                require_untracked_material_read(self.core,ref,purpose="selected_read_inclusion")
            receipt=self.kernel._exact_object_for_view(self.cut.view,receipt_ref.as_version_ref(),
                expected_type="resource_version/v1")
            request=self.kernel._prepared_reference(request_ref,view=self.cut.view)
            rm,qm=(json.loads(canonical_json(obj.metadata)) for obj in (receipt,request))
            self.core.catalog.validate_instance("resource_version/v1",category="object",instance=rm)
            for raw,obj,meta in ((receipt_raw,receipt,rm),(request_raw,request,qm)):
                if (meta.get("task_ref")!=self.task_ref() or meta.get("producer_ref")!=invocation["invocation_ref"]
                        or meta.get("media_type")!="application/json"
                        or meta.get("resource_id")!=raw["resource_id"]
                        or meta.get("resource_version_id")!=raw["resource_version_id"]
                        or meta.get("size")!=obj.size
                        or obj.size>self.limits.max_material_bytes):
                    return no_proof
            if receipt.size+request.size>self.limits.to_dict()["max_material_closure_bytes"]:
                return no_proof
            lifetime=rm["lifetime_ref"]
            lease=self._record(_ref(self.sid,lifetime,("operation_execution_lease/v1",)),owner)
            if (lease["operation_execution_lease_ref"]!=lifetime
                    or lease["invocation_ref"]!=invocation["invocation_ref"]):
                return no_proof
            key,known_refs=managed_call_receipt_refs(_version_from_payload(lifetime),
                _version_from_payload(invocation["own_transition_firing_ref"]),a["action_identity_key"])
            rp=rm.get("reference_provenance",{});qp=qm.get("reference_provenance",{})
            if (known_refs["returned"]!=receipt_ref
                    or _resource_from_payload(a["started_receipt_ref"])!=known_refs["started"]
                    or rm["origin_kind"]!="managed_native_plugin_invocation"
                    or rm["origin"]["primary_ref"]!=lifetime
                    or rm["origin"]["secondary_ref"]!=invocation["invocation_ref"]
                    or rm["descriptors"]!={"managed_plugin_call":key,"phase":"returned"}
                    or rp.get("invocation_ref")!=invocation["invocation_ref"]
                    or rp.get("operation_binding_ref")!=invocation["operation_binding_ref"]
                    or qm.get("origin_kind")!="provider_request"
                    or qm.get("content_schema_ref")!="registry_v1/logical_provider_request_recipe/v1"
                    or qp.get("operation_binding_ref")!=invocation["operation_binding_ref"]
                    or qp.get("agent_loop_ref")!=n["agent_loop_ref"]):
                return no_proof
            store=self.core.event_store
            def publication(ref,kind):
                return store.object_publication_event(ref.version_id,object_type=kind)
            re=publication(receipt_ref.as_version_ref(),"resource_version/v1")
            qe=publication(request_ref.as_version_ref(),"resource_version/v1")
            ne=publication(neutral.ref,"llm_invocation_spec/v1")
            if (any(str(e.producer_invocation_id)!=owner for e in (re,qe,ne))
                    or not origin[0]["ordinal"]<re.ordinal<af["event"]["ordinal"]<qe.ordinal<=ne.ordinal<=self.cut.physical_head):
                return no_proof

            def material(ref,obj):
                # Both current material policies precede either cache hit or
                # registered read; no borrowed scope for a different target.
                for raw in refs:
                    require_untracked_material_read(self.core,raw,purpose="selected_read_inclusion")
                self.final_recheck()
                mk=("managed_exact",str(ref.resource_id),str(ref.resource_version_id))
                data=self.materials.get(mk)
                if data is None:
                    data=self.core.object_store.read_registered(obj,max_bytes=self.limits.max_material_bytes)
                    if len(data)!=obj.size:
                        raise ValueError("registered material size differs")
                    if sum(map(len,self.materials.values()))+len(data)<=self.limits.to_dict()["max_material_closure_bytes"]:
                        self.materials[mk]=data
                self.final_recheck()
                return data

            rb=material(receipt_ref,receipt);rd=json.loads(rb)
            if (not isinstance(rd,dict) or plugin_json(rd)!=rb
                    or rd.get("schema_version") not in (LEGACY_RECEIPT_SCHEMA_VERSION,
                        RECEIPT_SCHEMA_VERSION,VERSIONED_RECEIPT_SCHEMA_VERSION)
                    or rd.get("state")!="returned" or rd.get("leaf_scope") is not None
                    or rd.get("caller_execution_ref")!=lifetime
                    or rd.get("caller_firing_ref")!=invocation["own_transition_firing_ref"]
                    or rd.get("producer_invocation_ref")!=invocation["invocation_ref"]
                    or rd.get("call_id")!=a["action_identity_key"]
                    or rd.get("started_receipt_ref")!=a["started_receipt_ref"]
                    or rd.get("registration",{}).get("key")!=a["registration_key"]
                    or rd.get("selector")!=a["selector"]
                    or "output" not in rd or plugin_json(rd["output"])!=plugin_json(a["output"])
                    or plugin_json(rd.get("arguments"))!=plugin_json(a["arguments"])
                    or (rd["schema_version"]!=LEGACY_RECEIPT_SCHEMA_VERSION and
                        rd.get("admitted_at_utc")!=a["admitted_at_utc"])):
                return no_proof
            qb=material(request_ref,request);recipe=json.loads(qb)
            self.core.catalog.validate_schema_ref("registry_v1/logical_provider_request_recipe/v1",recipe)
            if (canonical_json(recipe)!=qb
                    or recipe["source_prompt_ref"]!=n.get("semantic_prompt_resource_ref")
                    or recipe["tool_catalog_ref"]!=n.get("tool_catalog_ref")):
                return no_proof
            state=_exact_managed_recipe_projection(_local(action),a,recipe)
            for ref in refs:
                require_untracked_material_read(self.core,ref,purpose="selected_read_inclusion")
            self.final_recheck()
            if state is None:
                return no_proof
            return {"state":"REGISTERED_RECIPE_PROJECTION",
                "projection":"reference" if state=="eof_reference" else state,
                "reason":_EOF_LOCATOR_REASON if state=="eof_reference" else "exact_registered_managed_projection",
                "wire":"NOT_CHECKED","semantic_use":"UNKNOWN"}
        except (MaterialReadPolicyError,UnknownResourceVersion,ObjectIntegrityError,ResourceIntegrityFault,
                RegistryCorruptError,RegistryReadSessionError,SchemaGovernanceError,ValueError,TypeError,KeyError):
            self.final_recheck()
            return dict(_UNKNOWN,reason="SELECTED_CURRENT_MATERIAL_UNAVAILABLE")

def investigate_local_selected_turns(run_dir:Path,*,catalog,selection):
    """Trusted direct original Registry, one current RunReadCut; no new grant."""
    sid,refs,targets,inspect=_validate_selection(selection,ReadLimits())
    r=_LocalReview(run_dir,catalog,sid,refs[0]["run"])
    try:
        return _compose(r,refs,targets,inspect)
    finally:
        r.materials.clear()


__all__=("investigate_selected_turns","investigate_local_selected_turns")
