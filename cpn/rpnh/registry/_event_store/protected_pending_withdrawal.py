"""Exact protected retained-edit withdrawal; no new graph authority."""
from __future__ import annotations

import json

from ..event_store import RegistryConflict, verified_adoption_head, verified_checkpoint_head
from ..models import TypedRelation, VersionRef
from ..publication import _stable_id, _version_from_payload
from ..schema_catalog import canonical_json
from ..strict_contracts import ref_payload
from ..user_collaboration import DECISION, PROJECT, SESSION, RECEIPT, check_handle
from .material_control import (OWNER_SCHEMA, canonical_rows, control_body,
                               row_ref)
from .collaboration_descriptors import descriptor_store, exact_prepared
from .user_collaboration import exact, require_owner, session_document, _decision, check_replay
from .material_not_admitted import _transaction_id

ACTION = "protected_pending_adopt_retract"
PROTOCOL = "rpnh/protected_pending_adopt_retract/v1"
MARKER = "protected_pending_withdrawal_id"

def fail(detail):
    raise RegistryConflict("protected pending withdrawal: " + detail)

def require(condition, detail):
    if not condition:
        fail(detail)

def same(left, right):
    return canonical_json(left) == canonical_json(right)

def _strict_ref(value, kind):
    require(type(value) is dict and set(value) == {"entity_type", "logical_id", "version_id"}
            and all(type(v) is str and v for v in value.values())
            and value["entity_type"] == kind, "exact " + kind + " reference required")
    ref = _version_from_payload(value)
    require(ref_payload(ref) == value, "reference is not exact")
    return ref

def _selection(value):
    require(type(value) is dict and set(value) == {
        "command_id", "decision_ref", "owner_command_ref", "candidate_record_ref",
        "candidate_ref", "latest_result_ref"} and type(value["command_id"]) is str
        and bool(value["command_id"]), "exact selected pending edit required")
    _strict_ref(value["decision_ref"], DECISION)
    for key in ("owner_command_ref", "candidate_record_ref", "candidate_ref", "latest_result_ref"):
        _strict_ref(value[key], "resource_version/v1")

def validate_params(params):
    require(type(params) is dict and set(params) == {
        "project_ref", "task_ref", "run_ref", "branch_ref", "head_ref", "runtime_ref",
        "checkpoint_ref", "accepted_receipt_ref", "cut", "old", "next", "continue_next"},
        "exact current protected request fields required")
    for key, kind in (("project_ref", PROJECT), ("task_ref", "task/v1"),
                      ("run_ref", "native_run_identity/v1"),
                      ("branch_ref", "collaboration_branch/v1"),
                      ("head_ref", "collaboration_net_revision/v1"),
                      ("runtime_ref", "net_instance/v1"),
                      ("checkpoint_ref", "marking_checkpoint/v1"),
                      ("accepted_receipt_ref", RECEIPT)):
        _strict_ref(params[key], kind)
    require(type(params["cut"]) is list and len(params["cut"]) == 2
            and all(type(x) is int and x >= 0 for x in params["cut"]), "exact physical cut required")
    _selection(params["old"])
    require(type(params["continue_next"]) is bool, "explicit next choice required")
    if params["continue_next"]:
        _selection(params["next"])
        require(params["old"]["command_id"] != params["next"]["command_id"],
                "the successor must be a distinct original pending edit")
    else:
        require(params["next"] is None, "no successor may be implicit")

def validate_command(command_id, actor):
    prefix = "project-entry:" + actor + ":retract-pending-adopt:"
    require(type(command_id) is str and command_id.startswith(prefix), "original qualified withdrawal command required")
    raw = command_id[len(prefix):]
    require(bool(raw) and len(raw) <= 160 and raw.strip() == raw
            and not any(ord(c) < 32 for c in raw), "stable printable withdrawal command required")

def command_key(command_id, params):
    return "owner:" + params["old"]["command_id"] + ":result:protected-withdrawal:" + command_id

def suffix(command_id):
    return "protected-withdrawal:" + command_id

def creation(command_id, params):
    return canonical_json({"owner_command": ACTION, "command_id": command_id, "params": params})

def authorize(store, db, task_id, session, params):
    from ..user_collaboration import check_session
    check_session(store, session)
    project = exact(store, db, task_id, params["project_ref"], PROJECT)
    doc = exact(store, db, task_id, ref_payload(session.ref), SESSION)
    require(doc["data"]["actor"] == session.actor
            and doc["data"]["owner"] is True, "exact current Owner actor required")
    require_owner(store, db, task_id, project, doc)
    require(params["task_ref"]["logical_id"] == str(task_id), "different project task")
    return project, doc

def _meta(db, key):
    row = db.execute("SELECT value FROM registry_meta WHERE key=?", (key,)).fetchone()
    if row is None:
        fail("original Registry metadata is missing: " + key)
    return row[0]

def _bootstrap(db):
    return json.loads(_meta(db, "bootstrap_command_ref"))

def _get_control(store, db, task_id, ref, *, kind, command_id, principal, task_ref):
    item = exact_prepared(db, descriptor_store(store), task_id, ref)
    body = control_body(store, item)
    bootstrap = _bootstrap(db)
    require(body["kind"] == kind and body["command_id"] == command_id
            and body["source"] == principal and item.metadata.get("task_ref") == task_ref
            and item.metadata.get("origin_kind") == "private_system"
            and item.metadata.get("producer_ref") == bootstrap
            and item.metadata.get("lifetime_ref") == bootstrap,
            "selected original OwnerControl identity differs")
    return item, body

def _selected_latest(store, db, task_id, choice, status, params, principal):
    rows = canonical_rows(store, db, task_id, conditions=
        "AND json_extract(o.metadata_json,'$.content_schema_ref')=? "
        "AND json_extract(o.metadata_json,'$.descriptors.owner_control_kind')='result' "
        "AND json_extract(o.metadata_json,'$.descriptors.command_id')=?",
        parameters=(OWNER_SCHEMA, choice["command_id"]))
    require(bool(rows) and same(row_ref(rows[-1]), choice["latest_result_ref"]),
            "original latest pending result changed")
    _, result = _get_control(store, db, task_id, choice["latest_result_ref"],
        kind="result", command_id=choice["command_id"], principal=principal, task_ref=params["task_ref"])
    require(result["data"].get("status") == status
            and result["data"].get("owner_command_ref") == choice["owner_command_ref"]
            and result["data"].get("candidate_ref") == choice["candidate_ref"]
            and result["lineage"] == [choice["owner_command_ref"], choice["candidate_ref"]],
            "selected pending result differs from original status/provenance")
    return result

def _validate_choice(store, db, task_id, choice, status, params, session, project, principal, *, authored=None):
    result = _selected_latest(store, db, task_id, choice, status, params, principal)
    _, candidate = _get_control(store, db, task_id, choice["candidate_record_ref"],
        kind="candidate", command_id=choice["command_id"], principal=principal, task_ref=params["task_ref"])
    _, command = _get_control(store, db, task_id, choice["owner_command_ref"],
        kind="command", command_id=choice["command_id"], principal=principal, task_ref=params["task_ref"])
    original_action = {"session_ref": session["self_ref"], "actor": session["data"]["actor"],
                       "kind": "adopt", "action_ref": choice["decision_ref"]}
    require(same(candidate["data"].get("user_collaboration"), original_action)
            and candidate["data"].get("base_net_ref") == params["runtime_ref"]
            and command["data"].get("base_net_ref") == params["runtime_ref"]
            and command["data"].get("candidate_ref") == choice["candidate_ref"]
            and command["data"].get("owner_principal_ref") == principal
            and command["data"].get("command") == "edit"
            and command["target"] == result["target"]
            and command["lineage"] == [choice["candidate_ref"]],
            "pending command/candidate differs from original protected action")
    authority = exact(store, db, task_id, command["data"]["control_authority_ref"],
                      "user_authority_decision/v1")
    require(authority.get("status") == "effective"
            and authority.get("user_principal_ref") == principal
            and params["task_ref"] in authority.get("governed_artifact_refs", ())
            and authority.get("authority_kind") in {"scope", "architecture"},
            "original selected command lacks its exact Owner control authority")
    decision = exact(store, db, task_id, choice["decision_ref"], DECISION)
    data = decision["data"]
    require(decision["project_ref"] == project["self_ref"]
            and decision["session_ref"] == session["self_ref"]
            and data["operation"] == "adopt"
            and data["accepted_receipt_ref"] == params["accepted_receipt_ref"]
            and data["expected_branch_ref"] == params["branch_ref"]
            and data["expected_head_ref"] == params["head_ref"]
            and data["result_revision_ref"] == params["head_ref"]
            and data["expected_runtime_ref"] == params["runtime_ref"],
            "pending decision differs from the current exact accepted base")
    _decision(store, db, task_id, project, data)
    if authored is None:
        revision = exact(store, db, task_id, data["result_revision_ref"])
        definition = revision["definition_ref"]["ref"]
        if "resource_id" in definition:
            definition = {"entity_type":"resource_version/v1", "logical_id":definition["resource_id"],
                          "version_id":definition["resource_version_id"]}
        authored = json.loads(descriptor_store(store).read_registered(
            exact_prepared(db, descriptor_store(store), task_id, definition)))
    require(same(candidate["data"].get("candidate"), authored),
            "pending candidate differs from the exact approved author definition")
    declared = exact_prepared(db, descriptor_store(store), task_id, choice["candidate_ref"])
    require(declared.metadata.get("task_ref") == params["task_ref"]
            and declared.metadata.get("content_schema_ref") == "rpnh/executable_net/v1",
            "original selected candidate declaration is not exact")
    return result, authored

def validate_current(store, db, task_id, session, params):
    project, session_doc = authorize(store, db, task_id, session, params)
    principal = session_doc["data"]["target_principal_ref"]
    head = db.execute("SELECT COALESCE(MAX(ordinal),0) FROM events").fetchone()[0]
    require(params["cut"] == [head, int(_meta(db, "writer_epoch"))], "selected current cut changed")
    require(json.loads(_meta(db, "native_run_ref")) == params["run_ref"], "current run differs")
    run = exact(store, db, task_id, params["run_ref"], "native_run_identity/v1")
    require(run["task_ref"] == params["task_ref"], "current run task differs")
    rows = canonical_rows(store, db, task_id, object_type="run_execution_authority/v1")
    require(bool(rows) and len({r["logical_id"] for r in rows}) == 1, "current run authority lineage absent")
    authority = exact(store, db, task_id, row_ref(rows[-1]), "run_execution_authority/v1")
    require(authority.get("run_execution_authority_ref") == row_ref(rows[-1])
            and authority.get("run_ref") == params["run_ref"] and authority.get("task_ref") == params["task_ref"]
            and authority.get("status") == "running" and authority.get("terminal_evidence_ref") is None
            and authority.get("latest_checkpoint_ref") == params["checkpoint_ref"],
            "original current run is not this live pending authority")
    net = _version_from_payload(params["runtime_ref"])
    require(verified_adoption_head(store, store.catalog, task_id, _db=db) == net
            and verified_checkpoint_head(store, store.catalog, task_id, net, _db=db)
                == _version_from_payload(params["checkpoint_ref"])
            and db.execute("SELECT 1 FROM firing_publications WHERE state='PROVISIONAL' LIMIT 1").fetchone() is None,
            "original current net/checkpoint must be drained")
    old, authored = _validate_choice(store, db, task_id, params["old"], "NEEDS_MARKING_DECISION",
                          params, session_doc, project, principal)
    if params["continue_next"]:
        _validate_choice(store, db, task_id, params["next"], "REGISTERED",
                         params, session_doc, project, principal, authored=authored)
    # Exact synchronous HOST minting selects the actual queue head and optional next.
    # The transaction independently proves both selected durable status/authority facts.
    return old, principal

def _lineage(params):
    old = params["old"]
    return [old["owner_command_ref"], old["candidate_ref"], old["candidate_record_ref"],
            old["latest_result_ref"], old["decision_ref"]]

def effect_data(command_id, params, action, transaction_id):
    old = params["old"]
    return {"protocol": PROTOCOL, "status": "RETRACTED", "withdrawal_command_id": command_id,
            "owner_command_ref": old["owner_command_ref"], "candidate_ref": old["candidate_ref"],
            "withdrawal_transaction_id": str(transaction_id),
            "selection": params, "user_action": action.material()}

def descriptors(command_id):
    return {MARKER: command_id}

def read_existing(store, db, task_id, action, command_id, params):
    authorize(store, db, task_id, action.session, params)
    validate_command(command_id, action.session.actor)
    require(action.kind == ACTION and action.creation == creation(command_id, params)
            and ref_payload(action.reference) == params["old"]["decision_ref"],
            "exact withdrawal action changed")
    rows = canonical_rows(store, db, task_id, conditions=
        "AND json_extract(o.metadata_json,'$.descriptors." + MARKER + "')=?",
        parameters=(command_id,))
    physical = db.execute("SELECT version_id FROM objects WHERE object_type='resource_version/v1' "
        "AND json_extract(metadata_json,'$.descriptors." + MARKER + "')=?", (command_id,)).fetchall()
    key_suffix = ":result:" + suffix(command_id)
    commitments = db.execute("SELECT transaction_id,status FROM transactions WHERE task_id=? "
        "AND substr(idempotency_key,-length(?))=? AND substr(idempotency_key,1,6)='owner:'",
        (str(task_id), key_suffix, key_suffix)).fetchall()
    if not rows:
        require(not physical and not commitments, "withdrawal identity has an unresolved original fact")
        # A prepared/unknown transaction is not the absence of a withdrawal.
        existing = db.execute("SELECT * FROM transactions WHERE task_id=? AND idempotency_key=?",
                              (str(task_id), command_key(command_id, params))).fetchone()
        require(existing is None, "withdrawal transaction exists without its unique committed result")
        return None
    require(len(rows) == len(physical) == len(commitments) == 1
            and physical[0]["version_id"] == rows[0]["version_id"]
            and commitments[0]["transaction_id"] == rows[0]["transaction_id"]
            and commitments[0]["status"] == "committed",
            "withdrawal identity has conflicting or incomplete original results")
    item = exact_prepared(db, descriptor_store(store), task_id, row_ref(rows[0]))
    body = control_body(store, item)
    row = db.execute("SELECT t.* FROM objects o JOIN transactions t ON t.transaction_id=o.transaction_id "
        "WHERE o.version_id=?", (str(item.version_id),)).fetchone()
    require(row is not None and row["status"] == "committed"
            and row["task_id"] == str(task_id)
            and row["idempotency_key"] == command_key(command_id, params)
            and same(body["data"], effect_data(command_id, params, action, row["transaction_id"]))
            and body["kind"] == "result" and body["command_id"] == params["old"]["command_id"]
            and same(body["lineage"], _lineage(params)),
            "withdrawal stable identity was reused or its exact commitment differs")
    check_replay(store, db, task_id, row, action)
    return {**body["data"], "result_ref": row_ref(rows[0])}

def _inventory(item, lineage, bootstrap, transaction_id, key, relations, events):
    result_ref = VersionRef(item.object_type, item.logical_id, item.version_id)
    resource_refs = [r for r in lineage if r["entity_type"] == "resource_version/v1"]
    expected = [TypedRelation(_stable_id("relation", key, item.version_id, "produced_by"),
                 "produced_by", result_ref, _version_from_payload(bootstrap), system_owned=True)]
    expected.extend(TypedRelation(_stable_id("relation", key, item.version_id,
                     "derived_from_resource", index), "derived_from", result_ref,
                     _version_from_payload(ref), system_owned=True)
                    for index, ref in enumerate(resource_refs))
    want = {r.relation_id:r for r in expected}
    require(len(relations) == len(want) and all(want.get(r.relation_id) == r for r in relations)
            and len({r.relation_id for r in relations}) == len(want), "unrelated withdrawal relations")
    def endpoint(ref):
        return {"entity_type":ref.entity_type,"entity_id":str(ref.entity_id),"version_id":str(ref.version_id)}
    inventory = {("object_version_published/v1", str(item.logical_id)): (
        "object:" + str(item.logical_id), item.object_type,
        {"logical_id":str(item.logical_id), "version_id":str(item.version_id), "object_type":item.object_type,
         "size":item.size,"media_type":item.media_type,"schema_ref":item.schema_ref,
         "storage_locator":item.storage_locator,"metadata":dict(item.metadata)})}
    for rel in expected:
        inventory[("relation_published/v1", str(rel.relation_id))] = (
            "relation:"+str(rel.relation_id), "typed_relation/v1",
            {"relation_id":str(rel.relation_id),"relation_type":rel.relation_type,
             "source":endpoint(rel.source),"target":endpoint(rel.target),"strength":rel.strength,"metadata":{}})
    inventory[("transaction_committed/v1", str(transaction_id))] = (
        "transaction:"+str(transaction_id), "transaction",
        {"object_count":1,"relation_count":len(expected),"fact_count":1+len(expected)})
    require(len(events) == len(inventory)
            and len({(e.event_type,e.aggregate_id) for e in events}) == len(inventory),
            "unrelated withdrawal event inventory")
    for e in events:
        wanted = inventory.get((e.event_type,e.aggregate_id))
        require(wanted is not None and e.stream_id == wanted[0] and e.aggregate_type == wanted[1]
                and same(e.payload,wanted[2]) and e.criticality == "authoritative"
                and e.producer_principal == "framework" and e.producer_invocation_id is None
                and e.payload_schema_ref == "registry_v1/" + e.event_type
                and e.idempotency_key == key and e.command_id == key
                and not getattr(e,"task_control",False)
                and getattr(e,"task_control_sequence",None) is None
                and e.causation_event_id is None and not e.parent_event_ids, "unrelated withdrawal event")

def validate_action(store, db, *, task_id, transaction_id, idempotency_key, objects, events,
                    relations, action, existing, controls):
    check_handle(store, action)
    require(action.kind == ACTION and action.creation is not None and action.reference is not None,
            "trusted exact protected withdrawal action required")
    req = json.loads(action.creation)
    require(type(req) is dict and set(req) == {"owner_command","command_id","params"}
            and req["owner_command"] == ACTION and type(req["command_id"]) is str
            and bool(req["command_id"]), "exact withdrawal creation required")
    cmd, params = req["command_id"], req["params"]
    validate_params(params)
    require(action.creation == creation(cmd,params)
            and ref_payload(action.reference) == params["old"]["decision_ref"]
            and idempotency_key == command_key(cmd,params)
            and str(transaction_id) == _transaction_id(task_id,idempotency_key),
            "exact single withdrawal transaction identity differs")
    prior = read_existing(store,db,task_id,action,cmd,params)
    if existing is not None:
        require(prior is not None, "replay requires original withdrawal result")
        return True
    require(prior is None, "withdrawal identity is already committed")
    old, principal = validate_current(store,db,task_id,action.session,params)
    require(len(objects) == 1 and len(controls) == 1, "exactly one withdrawal effect allowed")
    item, body = controls[0]
    bootstrap = _bootstrap(db)
    require(body["kind"] == "result" and body["command_id"] == params["old"]["command_id"]
            and body["source"] == principal and body["target"] == old["target"]
            and same(body["data"],effect_data(cmd,params,action,transaction_id))
            and same(body["lineage"],_lineage(params))
            and item.producer_invocation_id is None and item.metadata.get("producer_ref") == bootstrap
            and item.metadata.get("lifetime_ref") == bootstrap and item.metadata.get("origin_kind") == "private_system"
            and item.metadata.get("task_ref") == params["task_ref"]
            and item.metadata.get("round_ref") is None and item.metadata.get("net_ref") is None
            and item.metadata.get("descriptors") == {MARKER:cmd,"owner_control_kind":"result",
                   "command_id":params["old"]["command_id"]}, "withdrawal result differs from exact original authority")
    _inventory(item,_lineage(params),bootstrap,transaction_id,idempotency_key,relations,events)
    return True
