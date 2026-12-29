"""Trusted finite independent review of one selected canonical execution.

No writer, provider, runtime callback, raw database access or event export.
The existing ObserverReadScope remains task/type/field (not invocation) scoped.
Only this explicitly opted-in catalog enables the review.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path

from ..registry.identities import TypedId
from ..registry.models import VersionRef
from ..registry.resources import ResourceVersionRef
from ..registry.schema_catalog import TypeDefinition, canonical_json
from .references import SourceQualifiedVersionRef, SourceQualifiedResourceRef
from .registry_read_contracts import RegistryReadSessionError
from .registry_typed_readers import TypedReaderCatalog, TypedReadError, descriptor_at, prepared_at, wire_ref

PROFILE = 'rpnh/registry_read_host_config/v3'
SCHEMA = 'rpnh/selected_execution_review/v1'
# Fixed stock schema fields only. No prompt/arguments, model, arbitrary output,
# credential/config, plugin or raw-event projection.
PUBLIC_FIELDS = {
    'llm_invocation_spec/v1': ('llm_invocation_ref','invocation_ref','operation_binding_ref','agent_loop_ref',
        'invocation_kind','turn_sequence','request_resource_ref','semantic_prompt_resource_ref','tool_catalog_ref','prior_turn_refs'),
    'llm_invocation_attempt/v1': ('llm_invocation_attempt_ref','llm_invocation_ref','attempt_ordinal','prior_attempt_ref'),
    'llm_call_spec/v2': ('llm_call_ref','invocation_ref','operation_binding_ref','agent_loop_ref','turn_sequence',
        'request_resource_ref','terminal_delivery_ref','prior_turn_refs'),
    'llm_call_spec/v3': ('llm_call_ref','invocation_ref','operation_binding_ref','invocation_kind','request_resource_ref','terminal_delivery_ref'),
    'provider_attempt_spec/v1': ('provider_attempt_ref','llm_call_ref','invocation_ref','operation_binding_ref',
        'request_resource_ref','terminal_delivery_ref','prior_attempt_ref'),
    'provider_payload_materialization_receipt/v1': ('provider_payload_materialization_receipt_ref','provider_attempt_ref',
        'llm_call_ref','request_recipe_ref','terminal_delivery_ref','byte_count'),
    'agent_action/v2': ('agent_action_ref','agent_loop_ref','agent_turn_ref','turn_sequence','tool_call_ordinal','tool_call_id',
        'tool_name','state','result_refs','tool_error_ref'),
    'agent_action/v3': ('agent_action_ref','agent_loop_ref','agent_turn_ref','turn_sequence','tool_call_ordinal','tool_call_id',
        'tool_name','state','result_refs','tool_error_ref','model_visible_result_ref','terminal_receipt_ref'),
    'agent_loop/v1': ('agent_loop_ref','invocation_ref','operation_binding_ref','state','revision','next_turn_sequence'),
    'resource_delivery/v1': ('delivery_id','delivery_version_id','state','previous_delivery_ref','resource_ref','resource_byte_count',
        'authorization_ref','context_ref','boundary','witness_ref','boundary_receipt_ref'),
    'delivery_boundary_receipt/v1': ('receipt_id','receipt_version_id','delivery_ref','witness_ref','boundary',
        'outcome','positive_byte_count','resource_byte_count'),
}
_SELF = {kind: (fields[0],) for kind, fields in PUBLIC_FIELDS.items()}
_SELF['resource_delivery/v1'] = ('delivery_id','delivery_version_id')
_SELF['delivery_boundary_receipt/v1'] = ('receipt_id','receipt_version_id')
_NUMBERS = {'turn_sequence','tool_call_ordinal','attempt_ordinal','byte_count','resource_byte_count','positive_byte_count',
    'revision','next_turn_sequence'}
_RESOURCE_REFS = {'request_resource_ref','semantic_prompt_resource_ref','tool_catalog_ref','resource_ref','model_visible_result_ref',
    'request_recipe_ref'}
def _field_kind(field):
    if field in _NUMBERS: return 'number'
    if field.endswith('_refs'): return 'array'
    if field.endswith('_ref'): return 'ref'
    return 'string'

class SelectedExecutionReaderCatalog(TypedReaderCatalog):
    version = 'rpnh/typed_reader_catalog/selected_execution_review/v1'
    entry_types = tuple(sorted(set(TypedReaderCatalog.entry_types) | set(PUBLIC_FIELDS)))

    def fields(self, entry_type):
        if entry_type not in PUBLIC_FIELDS:
            return super().fields(entry_type)
        return {f: _field_kind(f) for f in PUBLIC_FIELDS[entry_type]}

    def default_index_projection(self, entry_type):
        return _SELF[entry_type] if entry_type in _SELF else super().default_index_projection(entry_type)

    def default_record_projection(self, entry_type):
        return _SELF[entry_type] if entry_type in _SELF else super().default_record_projection(entry_type)

    def read_exact(self, core, entry_ref, *, snapshot, projection=None):
        _, local = wire_ref(entry_ref)
        kind = local['entity_type']
        if kind not in PUBLIC_FIELDS:
            return super().read_exact(core, entry_ref, snapshot=snapshot, projection=projection)
        fields = self.default_record_projection(kind) if projection is None else tuple(projection)
        if len(set(fields)) != len(fields) or set(fields) - set(PUBLIC_FIELDS[kind]):
            raise TypedReadError('INVALID_PROJECTION')
        body = _checked_descriptor(core, entry_ref, snapshot)
        return {f: deepcopy(body[f]) for f in fields if f in body}


def selected_schema_data(documents, definitions, paths):
    """Exact inert stock optional schema data. No runtime plugin/callback import."""
    docs, types, locs = dict(documents), {x.name:x for x in definitions}, dict(paths)
    source = Path(__file__).resolve().parents[2] / 'schemas' / 'registry_v1'
    # Same declarations as optional_agent_loop_schema_data, only necessary
    # schema types from the installed product; never a guessed agent_turn object.
    for name, category in (('agent_loop/v1','object'),('agent_action/v2','object'),
            ('agent_action/v3','object'),('agent_action_settled/v1','event')):
        family, version = name.split('/')
        d = json.loads((source / f'{family}.{version}.schema.json').read_text(encoding='utf-8'))
        definition = TypeDefinition(name, category, 'optional-agent-loop', d['$id'],
            'authoritative' if category == 'event' else None, 'writer-only','permanent',
            'registry-reference-replay','exact-schema-and-reference-validation')
        if d['$id'] in docs and docs[d['$id']] != d or name in types and types[name] != definition:
            raise ValueError('selected review schema conflict')
        docs[d['$id']] = d
        types[name] = definition
    return docs, tuple(types[k] for k in sorted(types)), locs


def _checked_descriptor(core, ref, snapshot):
    _, local = wire_ref(ref)
    row = snapshot.objects.get(local['version_id'])
    if row is None:
        raise TypedReadError('NOT_PRESENT_AT_CUT')
    if row['schema_ref'] != 'registry_v1/' + local['entity_type']:
        raise TypedReadError('INTEGRITY_FAILED')
    b = descriptor_at(core, ref, snapshot)
    if local['entity_type'] in _SELF:
        fields = _SELF[local['entity_type']]
        if len(fields) == 1:
            if b.get(fields[0]) != local:
                raise TypedReadError('INTEGRITY_FAILED')
        elif (b.get(fields[0]),b.get(fields[1])) != (local['logical_id'],local['version_id']):
            raise TypedReadError('INTEGRITY_FAILED')
    return b


def _ref(sid, value, expected=None):
    if type(value) is not dict or set(value) != {'entity_type','logical_id','version_id'} or (
            expected is not None and value['entity_type'] not in expected):
        raise RegistryReadSessionError('INVALID_REFERENCE')
    return SourceQualifiedVersionRef(sid, VersionRef(value['entity_type'],TypedId.parse(value['logical_id']),
        TypedId.parse(value['version_id'])))


def _resource(sid, value):
    if not isinstance(value,dict) or set(value) != {'resource_id','resource_version_id'}:
        raise RegistryReadSessionError('INVALID_REFERENCE')
    return SourceQualifiedResourceRef(sid, ResourceVersionRef(TypedId.parse(value['resource_id'],expected='resource'),
        TypedId.parse(value['resource_version_id'],expected='resource_version')))


def _local(ref):
    return ref.to_dict()['ref']


_REQUIRED = {
    'run': ('native_run_identity/v1',),
    'neutral': ('llm_invocation_spec/v1',),
    'attempt': ('llm_invocation_attempt/v1',),
}
_OPTIONAL = {
    'action': ('agent_action/v2','agent_action/v3'),
    'call': ('llm_call_spec/v2','llm_call_spec/v3'),
    'provider': ('provider_attempt_spec/v1',),
    'materialization': ('provider_payload_materialization_receipt/v1',),
    'terminal': ('run_terminal_evidence/v1',),
}
TURN_FIELDS = ('agent_loop_id','agent_turn_id','agent_turn_version_id','sequence','llm_invocation_ref',
    'llm_invocation_attempt_ref','response_resource_ref','response_size')
SETTLEMENT_FIELDS = ('agent_loop_id','agent_turn_id','agent_action_id','tool_call_ordinal','tool_call_id',
    'tool_name','settlement','expected_revision')
_HEADERS = ('event_id','ordinal','transaction_id','task_id','producer_invocation_id','aggregate_id','aggregate_type')
_PROOF = {
    'invocation/v1': ('invocation_ref','task_ref','own_transition_firing_ref','operation_binding_ref'),
    'agent_loop/v1': ('agent_loop_ref','invocation_ref','operation_binding_ref'),
    'agent_action/v2': ('agent_action_ref','agent_action_id','agent_loop_ref','agent_turn_ref','turn_sequence','tool_call_ordinal',
        'tool_call_id','tool_name','raw_arguments','arguments','expected_revision','state','result_refs','tool_error_ref','result_metadata'),
    'agent_action/v3': ('agent_action_ref','agent_loop_ref','agent_turn_ref','tool_call_id','tool_name','raw_arguments'),
    'llm_invocation_spec/v1': ('llm_invocation_ref','invocation_ref','operation_binding_ref','agent_loop_ref','invocation_kind',
        'turn_sequence','request_resource_ref','prior_turn_refs'),
    'llm_call_spec/v2': ('llm_call_ref','invocation_ref','operation_binding_ref','agent_loop_ref','turn_sequence',
        'request_resource_ref','prior_turn_refs','terminal_delivery_ref'),
    'provider_attempt_spec/v1': ('provider_attempt_ref','llm_call_ref','invocation_ref','operation_binding_ref',
        'request_resource_ref','terminal_delivery_ref'),
    'resource_delivery/v1': PUBLIC_FIELDS['resource_delivery/v1'],
    'delivery_boundary_receipt/v1': PUBLIC_FIELDS['delivery_boundary_receipt/v1'],
}
_PROOF_EVENTS = {
    'agent_turn_recorded/v2': TURN_FIELDS,
    'agent_action_settled/v1': (*SETTLEMENT_FIELDS,'arguments','raw_arguments'),
    'resource_delivery_acknowledged/v1': ('terminal_delivery_ref','boundary_receipt_ref'),
    'provider_attempt_submission_observed/v1': ('provider_attempt_id','provider_attempt_ref'),
    'provider_attempt_proven_submitted/v1': ('provider_attempt_id','provider_attempt_ref'),
    'provider_attempt_submission_not_permitted/v1': ('provider_attempt_id','provider_attempt_ref'),
    'provider_attempt_proven_not_submitted/v1': ('provider_attempt_id','provider_attempt_ref'),
    'provider_attempt_cancelled_before_submission/v1': ('provider_attempt_id','provider_attempt_ref'),
    'provider_attempt_submission_unknown/v1': ('provider_attempt_id','provider_attempt_ref'),
    'provider_attempt_owner_interrupted/v1': ('provider_attempt_id','provider_attempt_ref','submission_state'),
}
# Explicitly scope-derived disclosure, not a stock stored field or index field.
# This name is only consulted for the opt-in proof; ordinary grant issuance is
# unchanged and a missing grant cannot be inferred or expanded.
PROOF_DISCLOSURE = 'selected_registered_read_inclusion'
_RELATION_FIELDS = ('relation_id','relation_type','source','target','strength')
_RELATION_KIND = 'relation_published/v1'

def _endpoint(ref):
    value = _local(ref)
    return {'entity_type':value['entity_type'],'entity_id':value['logical_id'],'version_id':value['version_id']}

def _authorized_event_fact(e, kind, fields, owner, *, task, ordinal, catalog):
    # Input is already selected by canonical producer and existing authority.
    if (str(e.task_id) != task or e.ordinal > ordinal
            or e.payload_schema_ref != 'registry_v1/' + kind or e.criticality != 'authoritative'):
        raise RegistryReadSessionError('INTEGRITY_FAILED')
    catalog.validate_instance(kind,category='event',instance=json.loads(canonical_json(e.payload)))
    if kind.startswith('agent_'):
        coherent = e.aggregate_type=='agent_loop' and e.aggregate_id==e.payload.get('agent_loop_id')
    elif kind.startswith('provider_attempt_'):
        coherent = e.aggregate_type=='provider_attempt' and e.aggregate_id==e.payload.get('provider_attempt_id')
    elif kind=='resource_delivery_acknowledged/v1':
        coherent = e.aggregate_type=='resource_delivery/v1' and e.aggregate_id==(e.payload.get('terminal_delivery_ref') or {}).get('logical_id')
    else:
        coherent=False
    if not coherent:
        raise RegistryReadSessionError('INTEGRITY_FAILED')
    r = {'event_id':str(e.event_id),'ordinal':e.ordinal,'transaction_id':str(e.transaction_id),
        'task_id':str(e.task_id),'producer_invocation_id':owner,'aggregate_id':str(e.aggregate_id),
        'aggregate_type':e.aggregate_type,'event_type':kind,
        'payload':{f:json.loads(canonical_json(e.payload[f])) for f in fields if f in e.payload}}

    return r


def _exact_provider_binding(snapshot, task, ordinal, attempt, provider, owner):
    """Original canonical endpoint/publication proof, shared without alteration.
    The caller first establishes its own original read authority.
    """
    a = snapshot.objects.get(str(attempt.ref.version_id))
    p = snapshot.objects.get(str(provider.ref.version_id))
    if a is None or p is None:
        return False
    for row,ref in ((a,attempt),(p,provider)):
        raw=_local(ref)
        if (row['object_type']!=raw['entity_type'] or row['logical_id']!=raw['logical_id']
                or row['version_id']!=raw['version_id'] or row['producer_invocation_id']!=owner):
            return False
    # The snapshot already has bounded canonical relations; inspect
    # only after the Owner’s explicit original event scope is checked.
    source,target=_endpoint(attempt),_endpoint(provider)
    rows=[]
    for row in snapshot.relations:
        if row['relation_type']!='derived_from': continue
        left=json.loads(row['source_json'])
        if left!=source: continue
        right=json.loads(row['target_json'])
        if right.get('entity_type')!='provider_attempt_spec/v1': continue
        rows.append((row,right))
        if len(rows)>1: return False
    if len(rows)!=1:
        return False
    edge,right=rows[0]
    if (right!=target or edge['strength']!='strong'
            or edge['transaction_id']!=a['transaction_id']):
        return False
    # Both original publications, the original relation publication
    # and the committing transaction must actually exist at this cut.
    keys=(str(a['published_event_id']),str(p['published_event_id']),str(edge['published_event_id']))
    if len(set(keys))!=3: return False
    observed={}
    commits={}
    duplicate=False
    txs={a['transaction_id'],p['transaction_id']}
    for event in snapshot.events:
        ident=str(event.event_id)
        if ident in keys:
            if ident in observed: duplicate=True
            observed[ident]=event
        if event.event_type=='transaction_committed/v1' and str(event.transaction_id) in txs:
            tx=str(event.transaction_id)
            if tx in commits: duplicate=True
            commits[tx]=event
    if duplicate or set(observed)!=set(keys) or set(commits)!=txs:
        return False
    def valid_event(ev,kind,aggregate_type,aggregate_id,transaction,producer,stream):
        return (ev.event_type==kind and ev.criticality=='authoritative'
            and str(ev.task_id)==task and ev.payload_schema_ref=='registry_v1/'+kind
            and str(ev.transaction_id)==transaction
            and ev.aggregate_type==aggregate_type and ev.aggregate_id==aggregate_id
            and ev.stream_id==stream and 0<ev.ordinal<=ordinal
            and (ev.producer_invocation_id is None if producer is None else str(ev.producer_invocation_id)==producer))
    for row,key in ((a,keys[0]),(p,keys[1])):
        ev=observed[key]
        if not valid_event(ev,'object_version_published/v1',row['object_type'],row['logical_id'],
                row['transaction_id'],owner,'object:'+row['logical_id']):
            return False
        if (ev.payload.get('object_type'),ev.payload.get('logical_id'),ev.payload.get('version_id')) != (
                row['object_type'],row['logical_id'],row['version_id']):
            return False
    event=observed[keys[2]]
    if not valid_event(event,_RELATION_KIND,'typed_relation/v1',edge['relation_id'],
            edge['transaction_id'],owner,'relation:'+edge['relation_id']):
        return False
    if ({k:event.payload.get(k) for k in _RELATION_FIELDS} !=
            {'relation_id':edge['relation_id'],'relation_type':'derived_from',
            'source':source,'target':target,'strength':'strong'}):
        return False
    if observed[keys[0]].ordinal>=event.ordinal or observed[keys[1]].ordinal>=event.ordinal:
        return False
    for tx,commit in commits.items():
        if (not valid_event(commit,'transaction_committed/v1','transaction',tx,tx,None,'transaction:'+tx)
                or tx not in snapshot.publication_transaction_keys
                or any(ev.ordinal>=commit.ordinal for ev in observed.values() if str(ev.transaction_id)==tx)):
            return False

    return True


class _ScopedReview:
    def __init__(self, session, cut, run, neutral):
        self.session, self.cut = session, cut
        self.sid = cut.source_id
        _, _, self.source, self.snapshot = session._read_setup(neutral,cut)
        self.scope = self.source.authority.scope
        self.core = self.source.resolved.core
        self.task = str(self.source.selection.source_ref.ref.entity_id)
        self.retained = 0
        self.rows = 0
        if self.source.authority.kind != 'observer':
            raise RegistryReadSessionError('NOT_DISCLOSED')
        from .sources import get_local_source_identity
        identity = get_local_source_identity(self.core)
        if identity is None or run.ref != identity.native_run_ref or identity.task_ref != self.source.selection.source_ref.ref:
            raise RegistryReadSessionError('NOT_DISCLOSED')

    def task_ref(self):
        return _local(self.source.selection.source_ref)

    def cut_dict(self):
        return self.cut.to_dict()

    def object_row(self, ref):
        return self.snapshot.objects[str(ref.ref.version_id)]

    def final_recheck(self):
        self.session.final_recheck((self.sid,))

    def response_limit(self):
        return self.session.limits.max_response_bytes

    def reserve(self, value):
        self.rows += 1
        self.retained += 256 + 2 * len(canonical_json(value))
        if (self.rows > self.session.limits.max_scan_rows or
                self.retained + self.session._retained_bytes() > self.session.limits.max_scan_bytes):
            raise RegistryReadSessionError('LIMIT_EXCEEDED')

    def record(self, ref, required, *, public=None, owner=None):
        # Existing exact read path authorizes actual field projection before a
        # stored descriptor is opened, uses original type validators and rechecks.
        self.session._authorize(self.sid,ref,'record',required)
        if owner is not None:
            row = self.snapshot.objects.get(str(ref.ref.version_id))
            if row is None or row['producer_invocation_id'] != owner:
                raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
        selection = list(required)
        if public is not None:
            grants = set(self.scope.record_fields.get(ref.ref.entity_type,()))
            selection.extend(f for f in public if f in grants and f not in selection)
        env = self.session.read_exact(entry_ref=ref, at_cut=self.cut, projection=selection)
        result = env['record']
        if not set(required) <= set(result):
            raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
        self.reserve(result)
        return result

    def event_rows(self, kind, fields, owner):
        # An internal canonical snapshot is not authority. Require precise
        # actual Owner-issued event/header grant before inspecting payloads.
        self.session.final_recheck((self.sid,))
        allowed = self.scope.record_fields.get(kind,())
        if not set((*_HEADERS,*fields)) <= set(allowed):
            return None
        result = []
        for e in self.snapshot.events:
            if e.event_type != kind or str(e.producer_invocation_id) != owner:
                continue
            r=_authorized_event_fact(e,kind,fields,owner,task=self.task,
                ordinal=self.cut.head.ordinal,catalog=self.core.catalog)
            self.reserve(r); result.append(r)
        return result

    def provider_binding(self, attempt, provider, owner):
        """Verify one original exact strong neutral-attempt/provider edge.

        Existing Reader scope, not the supplied selection, authorizes the
        finite publication fields. No relation facts or other provider refs
        are returned. A current canonical promoted transaction is not a
        replacement for the original neutral attempt publication transaction.
        """
        self.session.final_recheck((self.sid,))
        if not set((*_HEADERS,*_RELATION_FIELDS)) <= set(self.scope.record_fields.get(_RELATION_KIND,())):
            return False
        try:
            # Endpoints are also separately authorized under their existing
            # record fields; the scoped selection does not create a grant.
            self.session._authorize(self.sid,attempt,'record',('llm_invocation_attempt_ref','llm_invocation_ref','attempt_ordinal'))
            self.session._authorize(self.sid,provider,'record',('provider_attempt_ref','llm_call_ref','invocation_ref',
                'operation_binding_ref','request_resource_ref','terminal_delivery_ref'))
            if not _exact_provider_binding(self.snapshot,self.task,self.cut.head.ordinal,attempt,provider,owner):
                return False
            self.session.final_recheck((self.sid,))
            return True
        except (RegistryReadSessionError,TypedReadError,ValueError,KeyError,TypeError,AttributeError):
            self.session.final_recheck((self.sid,))
            return False

    def proof_rows(self, owner, invocation_ref):
        # Complete same-producer competitor inventory, no lookup by only the
        # selected tool_call_id (which can be duplicated by another action).
        for kind, fields in _PROOF.items():
            if not set(fields) <= set(self.scope.record_fields.get(kind,())):
                raise RegistryReadSessionError('NOT_DISCLOSED')
            ident = _SELF.get(kind,('invocation_ref',))
            if not set(ident) <= set(self.scope.index_fields.get(kind,())):
                raise RegistryReadSessionError('NOT_DISCLOSED')
        pub = {str(e.event_id):e for e in self.snapshot.events if e.event_type=='object_version_published/v1'}
        result = []
        for row in self.snapshot.objects.values():
            kind = row['object_type']
            if kind not in _PROOF or (row['producer_invocation_id'] != owner and
                    row['version_id'] != invocation_ref['version_id']):
                continue
            raw_ref = {'entity_type':kind,'logical_id':row['logical_id'],'version_id':row['version_id']}
            ref = _ref(self.sid,raw_ref)
            self.session._authorize(self.sid,ref,'record',_PROOF[kind])
            self.session._authorize(self.sid,ref,'index',_SELF.get(kind,('invocation_ref',)))
            body = _checked_descriptor(self.core,ref,self.snapshot)
            event = pub.get(str(row['published_event_id']))
            if event is None or event.ordinal > self.cut.head.ordinal:
                raise RegistryReadSessionError('INTEGRITY_FAILED')
            datum = {'ref':raw_ref,'record':{f:deepcopy(body[f]) for f in _PROOF[kind] if f in body},
                'ordinal':event.ordinal,'producer_invocation_id':row['producer_invocation_id'],
                'transaction_id':row['transaction_id']}
            self.reserve(datum); result.append(datum)
        return result

    def proof(self, action, neutral, invocation, provider):
        from cpn.components.agent_loop.content_coverage import (ReadCoverageSnapshot,
            select_read_inclusion_plan,verify_selected_read_inclusion)
        from .material_read_policy import require_untracked_material_read
        unknown = {'state':'UNKNOWN','wire':'NOT_CHECKED','semantic_use':'UNKNOWN'}
        if action is None or action.ref.entity_type != 'agent_action/v2':
            return dict(unknown,reason='NO_SUPPORTED_SELECTED_ACTION')
        owner = invocation['invocation_ref']['logical_id']
        if PROOF_DISCLOSURE not in self.scope.record_fields.get('agent_action/v2',()):
            return dict(unknown,reason='DERIVED_DISCLOSURE_NOT_GRANTED')
        try:
            rows = self.proof_rows(owner,invocation['invocation_ref'])
            events = []
            # Cover every stock submission-state kind present; no guessed event
            # or forged record. A catalog mismatch fails closed.
            registered = {d.name for d in self.core.catalog.definitions() if d.category=='event'}
            for kind, fields in _PROOF_EVENTS.items():
                if kind not in registered:
                    if any(e.event_type==kind for e in self.snapshot.events):
                        raise RegistryReadSessionError('INTEGRITY_FAILED')
                    continue
                r = self.event_rows(kind,fields,owner)
                if r is None:
                    raise RegistryReadSessionError('NOT_DISCLOSED')
                events.extend(r)
            base = ReadCoverageSnapshot(tuple(rows),tuple(events),lambda *_:None,
                invocation['invocation_ref'],invocation['operation_binding_ref'],invocation['own_transition_firing_ref'],
                self.task,self.cut.head.ordinal,self.session.limits.max_material_bytes)
            args = {'action_ref':_local(action),'invocation_ref':_local(neutral),'cutoff':self.cut.head.ordinal}
            plan = select_read_inclusion_plan(base,**args)
            if plan.get('state') != 'selected':
                return dict(unknown,reason='CANONICAL_INCLUSION_NOT_ESTABLISHED')
            # Authorize all three exact refs and current governance/size before
            # *any* original/request/response body read. Do not return the plan.
            resources = {}
            pub = {str(e.event_id):e for e in self.snapshot.events if e.event_type=='object_version_published/v1'}
            req_fields = ('media_type','origin_kind','content_schema_ref')
            for field in ('source_ref','request_resource_ref','origin_response_ref'):
                raw = plan[field]
                ref = _resource(self.sid,raw)
                self.session._authorize(self.sid,ref,'record',req_fields)
                self.session._authorize(self.sid,ref,'material')
                require_untracked_material_read(self.core,ref,purpose='registry_read_session')
                p = prepared_at(self.core,ref,self.snapshot)
                if p.size > self.session.limits.max_material_bytes:
                    raise RegistryReadSessionError('LIMIT_EXCEEDED')
                key = (raw['resource_id'],raw['resource_version_id'])
                resources[key] = (ref,p.size)
                row = self.snapshot.objects[raw['resource_version_id']]
                pe = pub.get(str(row['published_event_id']))
                if pe is None:
                    raise RegistryReadSessionError('INTEGRITY_FAILED')
                rows.append({'ref':{'entity_type':'resource_version/v1','logical_id':key[0],'version_id':key[1]},
                    'record':{f:deepcopy(p.metadata[f]) for f in req_fields if f in p.metadata},
                    'ordinal':pe.ordinal,'producer_invocation_id':row['producer_invocation_id'],'transaction_id':row['transaction_id']})
            if len(resources)!=3 or sum(p[1] for p in resources.values()) > self.session.limits.to_dict()['max_material_closure_bytes']:
                raise RegistryReadSessionError('LIMIT_EXCEEDED')
            self.session.final_recheck((self.sid,))
            def material(raw,lim):
                item=resources.get((raw.get('resource_id'),raw.get('resource_version_id')))
                if item is None or item[1]>lim: return None
                # Revalidate all three permissions/availability on each body
                # access; existing Reader also checks current governance.
                for ref,_ in resources.values():
                    self.session._authorize(self.sid,ref,'material')
                    require_untracked_material_read(self.core,ref,purpose='registry_read_session')
                # Cache is an optional, operation-owned byte reuse map. Every
                # exact target's complete three-resource gate and current
                # policy checks above precede even a cache hit.
                cache=getattr(self,'_investigation_materials',None)
                if cache is not None:
                    self.session.final_recheck((self.sid,))
                key=(raw['resource_id'],raw['resource_version_id'])
                if cache is not None and key in cache:
                    return cache[key] if len(cache[key])<=lim else None
                data=self.session.read_material(resource_ref=item[0],at_cut=self.cut,max_bytes=lim,
                    include_digest=False)['bytes']
                if cache is not None and sum(map(len,cache.values()))+len(data) <= self.session.limits.to_dict()['max_material_closure_bytes']:
                    cache[key]=data
                return data
            result=verify_selected_read_inclusion(replace(base,records=tuple(rows),read_material=material),**args)
            if result.get('state') != 'full_requested_slice_in_registered_submitted_request':
                return dict(unknown,reason='CANONICAL_INCLUSION_NOT_ESTABLISHED')
            # Neutral recipe inclusion is not a claim about one selected
            # provider attempt. If one is supplied, require real matching proof.
            if provider is not None and not any(p.get('provider_attempt_ref') == _local(provider)
                    for p in result.get('evidence',())):
                return dict(unknown,reason='SELECTED_PROVIDER_INCLUSION_NOT_ESTABLISHED')
            return {'state':result['state'],'wire':'NOT_CHECKED','semantic_use':'UNKNOWN',
                'included_entire_source':result.get('included_entire_source')}
        except (RegistryReadSessionError,TypedReadError,ValueError,KeyError,TypeError):
            self.session.final_recheck((self.sid,))
            return dict(unknown,reason='PROOF_SCOPE_OR_EVIDENCE_UNAVAILABLE')


def enabled(session):
    return type(getattr(session,'_catalog',None)) is SelectedExecutionReaderCatalog


def _selection_refs(session, selection):
    """One exact local source, current canonical cut only; optional refs are
    explicitly selected, never guessed from a similar call or model label."""
    if not enabled(session):
        raise RegistryReadSessionError('UNSUPPORTED_ENTRY_TYPE')
    if (type(selection) is not dict or not {'source_id',*_REQUIRED} <= set(selection)
            or set(selection)-{'source_id',*_REQUIRED,*_OPTIONAL,'ordinal'}):
        raise RegistryReadSessionError('INVALID_QUERY')
    if len(canonical_json(selection))>session.limits.max_query_bytes:
        raise RegistryReadSessionError('LIMIT_EXCEEDED')
    if 'ordinal' in selection:
        # Historic generation binding is not established by today's epoch.
        raise RegistryReadSessionError('INVALID_CUT')
    sid=selection['source_id']
    refs={name:_ref(sid,selection[name],kinds) for name,kinds in {**_REQUIRED,**_OPTIONAL}.items() if name in selection}
    return sid,refs

def review_selected_execution(session, selection):
    """Existing one-selection public entry; same exact authorization and cut."""
    sid,refs=_selection_refs(session,selection)
    with session._temporary_cut(sid) as cut:
        return _review_selected_facts(_ScopedReview(session,cut,refs['run'],refs['neutral']),refs)


def _selected_action_facts(r, action_ref, n, owner):
    # The original typed action/settlement association, reusable for multiple
    # selected targets without repeating the same round/provider metadata.
    k=action_ref.ref.entity_type
    action=r.record(action_ref,('agent_action_ref','agent_loop_ref','agent_turn_ref','turn_sequence',
        'tool_call_ordinal','tool_call_id','tool_name','state'),owner=owner,public=PUBLIC_FIELDS[k])
    if not n.get('agent_loop_ref') or action['agent_loop_ref']['logical_id']!=n['agent_loop_ref']['logical_id']:
        raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
    data={'state':'REGISTERED_OBJECT','record':action,'settlement':'UNKNOWN'}
    ss=r.event_rows('agent_action_settled/v1',SETTLEMENT_FIELDS,owner)
    pub=r.object_row(action_ref)
    if ss is not None:
        matches=[e for e in ss if e['transaction_id']==pub['transaction_id']
            and e['payload'].get('agent_action_id')==_local(action_ref)['logical_id']
            and e['payload'].get('agent_turn_id')==action['agent_turn_ref']['logical_id']
            and e['payload'].get('agent_loop_id')==action['agent_loop_ref']['logical_id']
            and all(e['payload'].get(k)==action[k] for k in ('tool_call_ordinal','tool_call_id','tool_name'))
            and e['payload'].get('settlement')==action['state']
            and e['aggregate_id']==action['agent_loop_ref']['logical_id'] and e['aggregate_type']=='agent_loop']
        if len(matches)==1:
            data.update(settlement='REGISTERED',event=matches[0])
    return data


def _review_selected_facts(r,refs):
    """Internal composition only; r owns a verified operation-specific cut.
    Public callers cannot supply a cut or substitute a Reader.
    """
    sid=r.sid
    run=r.record(refs['run'],('run_id','run_version_id','task_ref'))
    if run['task_ref']!=r.task_ref():
        raise RegistryReadSessionError('NOT_DISCLOSED')
    n=r.record(refs['neutral'],('llm_invocation_ref','invocation_ref','operation_binding_ref','agent_loop_ref',
        'turn_sequence','invocation_kind'), public=PUBLIC_FIELDS['llm_invocation_spec/v1'])
    owner=n['invocation_ref']['logical_id']
    r.record(refs['neutral'],('llm_invocation_ref',),owner=owner)
    inv=r.record(_ref(sid,n['invocation_ref'],('invocation/v1',)),
        ('invocation_ref','task_ref','operation_binding_ref','own_transition_firing_ref'))
    if inv['task_ref']!=run['task_ref'] or inv['operation_binding_ref']!=n['operation_binding_ref']:
        raise RegistryReadSessionError('INTEGRITY_FAILED')
    firing=r.record(_ref(sid,inv['own_transition_firing_ref'],('transition_firing/v1',)),
        ('transition_firing_ref','task_ref','operation_binding_ref'))
    if firing['task_ref']!=run['task_ref'] or firing['operation_binding_ref']!=inv['operation_binding_ref']:
        raise RegistryReadSessionError('INTEGRITY_FAILED')
    loop=r.record(_ref(sid,n['agent_loop_ref'],('agent_loop/v1',)),
        ('agent_loop_ref','invocation_ref','operation_binding_ref'),owner=owner)
    if loop['invocation_ref']!=inv['invocation_ref'] or loop['operation_binding_ref']!=inv['operation_binding_ref']:
        raise RegistryReadSessionError('INTEGRITY_FAILED')
    a=r.record(refs['attempt'],('llm_invocation_attempt_ref','llm_invocation_ref','attempt_ordinal'),
        owner=owner, public=PUBLIC_FIELDS['llm_invocation_attempt/v1'])
    if a['llm_invocation_ref']!=_local(refs['neutral']):
        raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
    data={'schema_version':SCHEMA,'source_cut':r.cut_dict(),'task_ref':run['task_ref'],'run':run,
        'neutral':n,'attempt':a,'invocation':inv,'firing':firing,'loop':loop,'generation':'HISTORICAL_ACTION_GENERATION_NOT_ESTABLISHED',
        'registered_turn':{'state':'UNKNOWN'},'registered_action':{'state':'NOT_REQUESTED'},
        'provider_call':{'state':'UNKNOWN'},'materialization':{'state':'NOT_REQUESTED'},
        'wire':'NOT_CHECKED','semantic_use':'UNKNOWN'}
    events=r.event_rows('agent_turn_recorded/v2',TURN_FIELDS,owner)
    if events is not None:
        matches=[e for e in events if e['payload'].get('llm_invocation_ref')==_local(refs['neutral'])
            and e['payload'].get('llm_invocation_attempt_ref')==_local(refs['attempt'])
            and e['payload'].get('agent_loop_id')==(n.get('agent_loop_ref') or {}).get('logical_id')
            and e['payload'].get('sequence')==n['turn_sequence']
            and e['aggregate_id']==e['payload'].get('agent_loop_id') and e['aggregate_type']=='agent_loop']
        if len(matches)==1: data['registered_turn']={'state':'REGISTERED','event':matches[0]}
    if 'action' in refs:
        data['registered_action']=_selected_action_facts(r,refs['action'],n,owner)
    call=None
    bound_provider=None
    if 'call' in refs:
        k=refs['call'].ref.entity_type
        fields=('llm_call_ref','invocation_ref','operation_binding_ref','request_resource_ref')
        if k=='llm_call_spec/v2': fields+=('agent_loop_ref','turn_sequence')
        call=r.record(refs['call'],fields,owner=owner,public=PUBLIC_FIELDS[k])
        if (call['invocation_ref']!=n['invocation_ref'] or call['operation_binding_ref']!=n['operation_binding_ref']
                or call['request_resource_ref']!=n.get('request_resource_ref')):
            raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
        linked=k=='llm_call_spec/v2' and call['agent_loop_ref']==n['agent_loop_ref'] and call['turn_sequence']==n['turn_sequence']
        if k=='llm_call_spec/v2' and not linked:
            raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
        data['provider_call']={'state':'EXACT_V2_RECIPE_ASSOCIATION' if linked else 'V3_NEUTRAL_TURN_UNKNOWN','record':call}
    if 'provider' in refs:
        if call is None: raise RegistryReadSessionError('INVALID_QUERY')
        data['provider_call']['selected_attempt_provider_binding']='UNKNOWN'
        if r.provider_binding(refs['attempt'],refs['provider'],owner):
            p=r.record(refs['provider'],('provider_attempt_ref','llm_call_ref','invocation_ref','operation_binding_ref',
                'request_resource_ref','terminal_delivery_ref'),owner=owner,public=PUBLIC_FIELDS['provider_attempt_spec/v1'])
            if (p['llm_call_ref']!=_local(refs['call']) or p['invocation_ref']!=n['invocation_ref']
                    or p['operation_binding_ref']!=n['operation_binding_ref'] or p['request_resource_ref']!=call['request_resource_ref']
                    or p['terminal_delivery_ref']!=call.get('terminal_delivery_ref')):
                raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
            bound_provider=refs['provider']
            data['provider_call']['selected_provider_attempt']=p
            data['provider_call']['selected_attempt_provider_binding']='REGISTERED_EXACT_STRONG_RELATION'
            data['provider_call']['provider_submission']='UNKNOWN'
    if 'materialization' in refs:
        if 'provider' not in refs: raise RegistryReadSessionError('INVALID_QUERY')
        if bound_provider is None:
            data['materialization']={'state':'UNKNOWN','reason':'SELECTED_ATTEMPT_PROVIDER_NOT_ESTABLISHED'}
        else:
            m=r.record(refs['materialization'],PUBLIC_FIELDS['provider_payload_materialization_receipt/v1'],owner=owner)
            if (m['llm_call_ref']!=_local(refs['call']) or m['provider_attempt_ref']!=_local(bound_provider)
                    or m['request_recipe_ref']!=call['request_resource_ref']
                    or m['terminal_delivery_ref']!=call['terminal_delivery_ref']):
                raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
            data['materialization']={'state':'REGISTERED_RECEIPT_ONLY','record':m}
    if 'terminal' in refs:
        terminal=r.record(refs['terminal'],('terminal_evidence_ref','run_ref','run_outcome'),
            public=('terminal_result_ref','final_result_index_ref','final_checkpoint_ref','terminal_occurrence_ref'))
        if terminal['run_ref']!=_local(refs['run']):
            raise RegistryReadSessionError('NOT_PRESENT_AT_CUT')
        data['terminal_result']={'state':'REGISTERED_TERMINAL_EVIDENCE','record':terminal}
    else:
        data['terminal_result']={'state':'NOT_REQUESTED'}
    # Selected attempt proof requires the exact original provider link;
    # a recipe used by another attempt cannot establish this attempt.
    data['selected_registered_read_inclusion']=(r.proof(refs.get('action'),refs['neutral'],inv,bound_provider)
        if bound_provider is not None else {'state':'UNKNOWN','wire':'NOT_CHECKED','semantic_use':'UNKNOWN',
            'reason':'SELECTED_ATTEMPT_PROVIDER_NOT_ESTABLISHED'})
    r.final_recheck()
    if len(canonical_json(data))>r.response_limit():
        raise RegistryReadSessionError('LIMIT_EXCEEDED')
    return data
