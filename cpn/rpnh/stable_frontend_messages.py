"""Opt-in, selected ordinary frontend message references.

The normal local owner remains the only writer. No wider permission, ledger,
automatic retry or replacement of the original ordinary request boundary.
"""
from __future__ import annotations

import json
import re

PROFILE_SCHEMA = "rpnh/stable_frontend_message_worker_spec/v1"
REFERENCE_SCHEMA = "rpnh/selected_frontend_message_reference/v1"
COMMAND_PREFIX = "rpnh:frontend-message:v1:"
CONTEXT_DESCRIPTOR = "selected_frontend_message_context"
_ID = re.compile(r"[A-Za-z0-9._:-]{1,160}\Z")
_SESSION = re.compile(r"ses_[0-9a-f]{32}\Z")


def session_literal(value):
    if type(value) is not str or not _SESSION.fullmatch(value):
        raise ValueError("selected ordinary frontend session identity is invalid")
    return value


def request_literal(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError("explicit message identity is required")
    return value


def native_message_id(session, request_id):
    # Literal injective domain. The original Native task is a separate scope.
    session, request_id = session_literal(session), request_literal(request_id)
    return COMMAND_PREFIX + str(len(session)) + ":" + session + ":" + request_id


def reserved_id(value):
    return type(value) is str and value.startswith(COMMAND_PREFIX)


def explicit_from_key(key):
    if type(key) is not str or not key.startswith("explicit:"):
        raise ValueError("explicit message identity is required")
    return request_literal(key[len("explicit:"):])


def is_selected_message_action(name, arguments):
    if name != "rpnh-task":
        return False
    import shlex
    try:
        fields = shlex.split(arguments)
    except ValueError:
        return False  # The original command parser rejects invalid quoting.
    return len(fields) >= 2 and fields[1] in {"message", "message-prepare", "message-receipt"}


def _source_identity(core):
    # The owned Registry itself, not a request-supplied path or locator.
    directory = core.root.stat()
    database = core.event_store.path.stat()
    return [directory.st_dev, directory.st_ino, database.st_dev, database.st_ino]


def _reference_shape(reference):
    if type(reference) is not dict or set(reference) != {
            "schema_version", "session", "request_id", "task_ref", "run_ref",
            "principal_ref", "bootstrap_ref", "original_input_ref", "generation",
            "source_identity"} or reference["schema_version"] != REFERENCE_SCHEMA:
        raise ValueError("exact prepared message reference required")
    session_literal(reference["session"])
    request_literal(reference["request_id"])
    if (type(reference["generation"]) is not int or reference["generation"] < 0
            or type(reference["source_identity"]) is not list
            or len(reference["source_identity"]) != 4
            or any(type(x) is not int or x < 0 for x in reference["source_identity"])):
        raise ValueError("invalid selected message reference")
    for key, kind in (("task_ref", "task/v1"), ("run_ref", "native_run_identity/v1"),
                      ("principal_ref", "principal/v1"), ("bootstrap_ref", "bootstrap_command/v1"),
                      ("original_input_ref", "resource_version/v1")):
        ref = reference[key]
        if (type(ref) is not dict or set(ref) != {"entity_type", "logical_id", "version_id"}
                or ref["entity_type"] != kind
                or any(type(ref[f]) is not str or not ref[f] for f in ("logical_id", "version_id"))):
            raise ValueError("invalid selected message authority reference")
    return reference


def _current_context(core, session, request_id, *, owner=None, expected=None):
    from .registry.resource_service import _ResourceServiceKernel
    from .registry.run_authority import read_run_execution
    from .registry.strict_contracts import ref_payload
    from .registry.publication import _version_from_payload
    from .registry._event_store.collaboration_descriptors import readable_descriptor

    read = read_run_execution(core, _ResourceServiceKernel(core),
        expected_task_ref=(owner.identity.task_ref if owner is not None else
                           _version_from_payload(expected["task_ref"])),
        expected_run_ref=(owner.identity.run_ref if owner is not None else
                          _version_from_payload(expected["run_ref"])))
    kernel = _ResourceServiceKernel(core)

    def exact(ref, kind):
        p = kernel._exact_object_for_view(read.cut.view, ref, expected_type=kind)
        return readable_descriptor(core.object_store, p, max_bytes=p.size, strict=True)

    cp = exact(read.checkpoint_ref, "marking_checkpoint/v1")
    design = exact(_version_from_payload(cp["team_design_root_ref"]), "team_design_root/v1")
    if design["task_ref"] != ref_payload(read.task_ref):
        raise ValueError("selected owner design differs from actual run")
    principal = _version_from_payload(design["owner_principal_ref"])
    bootstrap = _version_from_payload(json.loads(core.event_store.get_meta("bootstrap_command_ref")))
    if owner is not None:
        if (owner._core is not core or owner.principal_ref != principal
                or owner.bootstrap_ref != bootstrap
                or core.read_only or core.writer_epoch != read.cut.writer_epoch):
            raise ValueError("selected current owner authority differs")
        original = owner.original_input_ref.as_version_ref()
    else:
        # This path is only for a caller already holding the selected actual
        # same-owner read authority. Verify the saved original input relation
        # at the same source; do not recover a new intent or find other tasks.
        if core.read_only is not True:
            raise ValueError("independent selected read requires a read-only Core")
        original = _version_from_payload(expected["original_input_ref"])
        # The original immutable-genesis relation is the source contract used
        # by stock resume. Filter its actual canonical relation rows precisely
        # by role and literal target instead of opening arbitrary material.
        store = core.event_store
        with store.connection_scope() as db:
            predicate = store._canonical_member_sql(member_kind="relation",
                member_identity_sql="r.relation_id", published_event_sql="e.ordinal")
            relations = db.execute("SELECT r.target_json FROM relations r JOIN events e "
                "ON e.event_id=r.published_event_id WHERE " + predicate +
                " AND e.task_id=? AND json_extract(r.metadata_json,'$.authority_role')='immutable_genesis' "
                "AND json_extract(r.target_json,'$.entity_type')='resource_version/v1'",
                (read.cut.physical_head,) * 4 + (str(core.task_id),)).fetchall()
        matches = [(target["entity_id"], target["version_id"])
                   for target in (json.loads(row["target_json"]) for row in relations)]
        if list(dict.fromkeys(matches)) != [(str(original.entity_id), str(original.version_id))]:
            raise ValueError("original selected immutable input authority differs")
    result = {
        "schema_version": REFERENCE_SCHEMA,
        "session": session_literal(session),
        "request_id": request_literal(request_id),
        "task_ref": ref_payload(read.task_ref), "run_ref": ref_payload(read.run_ref),
        "principal_ref": ref_payload(principal), "bootstrap_ref": ref_payload(bootstrap),
        "original_input_ref": ref_payload(original),
        "generation": read.execution_generation, "source_identity": _source_identity(core),
    }
    if expected is not None and _reference_shape(expected) != result:
        raise ValueError("selected native message reference no longer matches")
    read.cut.assert_unchanged(core)
    return result, read


def prepare(control, arguments):
    if set(arguments) != {"session", "request_id"}:
        raise ValueError("message preparation requires one explicit session and identity")
    session = control.stable_message_session
    if session is None or arguments["session"] != session:
        raise ValueError("selected ordinary message profile is unavailable")
    reference, _ = _current_context(control.owner._core, session, arguments["request_id"],
                                     owner=control.owner)
    return {"status": "PREPARED", "reference": reference}


def _intent(control, arguments):
    if set(arguments) != {"reference", "target", "body"}:
        raise ValueError("exact prepared message reference and intent required")
    reference = _reference_shape(arguments["reference"])
    target, text = arguments["target"], arguments["body"]
    if type(target) is not str or not target or type(text) is not str:
        raise ValueError("owner message requires a symbolic target and text")
    if (control.stable_message_session is None
            or reference["session"] != control.stable_message_session):
        raise ValueError("selected message profile differs")
    _ref, read = _current_context(control.owner._core, reference["session"],
        reference["request_id"], owner=control.owner, expected=reference)
    return reference, target, text, read


def _selected_pair(core, read, reference, target, text, *, delivery=False):
    from .registry._event_store.material_control import canonical_rows, row_ref, control_body, OWNER_SCHEMA
    from .registry._event_store.collaboration_descriptors import exact_prepared
    from .registry.schema_catalog import canonical_json
    store = core.event_store
    command_id = native_message_id(reference["session"], reference["request_id"])
    transaction_key = f"owner:{command_id}:result:submission"
    bootstrap = reference["bootstrap_ref"]

    def need(value):
        if not value:
            raise ValueError("original selected message evidence conflicts or is unavailable")

    def record(db, row, kind, *, selected=False):
        ref = row_ref(row)
        p = exact_prepared(db, core.object_store, core.task_id, ref)
        body = control_body(store, p)
        md = p.metadata
        need(body["kind"] == kind and body["source"] == reference["principal_ref"] and
             md["task_ref"] == reference["task_ref"] and md["origin_kind"] == "private_system"
             and md["producer_ref"] == bootstrap and md["lifetime_ref"] == bootstrap
             and md["origin"] == {"kind": "private_system", "primary_ref": bootstrap,
                                   "secondary_ref": bootstrap}
             and md["reference_provenance"]["derived_from_refs"] ==
                 sorted(body["lineage"], key=canonical_json))
        if selected:
            tx = db.execute("SELECT idempotency_key,status FROM transactions WHERE transaction_id=?",
                            (row["transaction_id"],)).fetchone()
            need(tx is not None and tx["idempotency_key"] == transaction_key
                 and tx["status"] == "committed"
                 and md["descriptors"].get(CONTEXT_DESCRIPTOR) == canonical_json(reference).decode("utf-8")
                 and body["command_id"] == command_id)
        return ref, body, row["transaction_id"]

    def rows(db, kind, identity, *, selected=False):
        result = canonical_rows(store, db, core.task_id,
            conditions="AND json_extract(o.metadata_json,'$.content_schema_ref')=? "
                "AND json_extract(o.metadata_json,'$.descriptors.owner_control_kind')=? "
                "AND json_extract(o.metadata_json,'$.descriptors.command_id')=?",
            parameters=(OWNER_SCHEMA, kind, identity))
        need(len(result) <= 1)
        return [record(db, row, kind, selected=selected) for row in result]

    read.cut.assert_unchanged(core)
    proof = None
    with store.connection_scope() as db:
        db.execute("BEGIN")
        try:
            need(db.execute("SELECT COALESCE(MAX(ordinal),0) FROM events").fetchone()[0]
                 == read.cut.physical_head)
            messages = rows(db, "message", command_id, selected=True)
            results = rows(db, "result", command_id, selected=True)
            if not messages and not results:
                # Both canonical kinds absent is necessary, not by itself a
                # promise of no prior action. Never rebind a reserved native
                # transaction or noncanonical/orphan resource.
                prior = db.execute(
                    "SELECT 1 FROM transactions WHERE task_id=? AND idempotency_key IN (?,?) LIMIT 1",
                    (str(core.task_id), transaction_key, f"owner:{command_id}:message:")).fetchone()
                extra = db.execute(
                    "SELECT 1 FROM objects o JOIN events e ON e.event_id=o.published_event_id "
                    "WHERE e.task_id=? AND o.object_type='resource_version/v1' "
                    "AND json_extract(o.metadata_json,'$.content_schema_ref')=? "
                    "AND json_extract(o.metadata_json,'$.descriptors.command_id')=? "
                    "AND json_extract(o.metadata_json,'$.descriptors.owner_control_kind') IN ('message','result') LIMIT 1",
                    (str(core.task_id), OWNER_SCHEMA, command_id)).fetchone()
                need(prior is None and extra is None)
                out = None
            else:
                need(len(messages) == len(results) == 1)
                message_ref, message, mt = messages[0]
                result_ref, result, rt = results[0]
                need(mt == rt and message["target"] == target and message["data"] == {"body": text}
                     and message["lineage"] == [reference["original_input_ref"]]
                     and result["target"] == target and result["lineage"] == [message_ref]
                     and set(result["data"]) == {"status", "message_ref"}
                     and result["data"]["message_ref"] == message_ref
                     and result["data"]["status"] in {"QUEUED", "TARGET_DELETED", "TARGET_UNRECEIVABLE"})
                out = {"status": result["data"]["status"], "message_ref": message_ref,
                       "result_ref": result_ref}
                if delivery:
                    out["original_submission_status"] = out["status"]
                    out["delivery_status"] = "not-observed"
                    out["request_inputs_status"] = "not-observed"
                    receipts = canonical_rows(store, db, core.task_id, conditions=
                        "AND json_extract(o.metadata_json,'$.content_schema_ref')=? "
                        "AND json_extract(o.metadata_json,'$.descriptors.owner_control_kind')='receipt' "
                        "AND EXISTS (SELECT 1 FROM json_each(o.metadata_json,'$.reference_provenance.derived_from_refs') j "
                        "WHERE json_extract(j.value,'$.entity_type')=? AND json_extract(j.value,'$.logical_id')=? "
                        "AND json_extract(j.value,'$.version_id')=?)",
                        parameters=(OWNER_SCHEMA, message_ref["entity_type"], message_ref["logical_id"], message_ref["version_id"]))
                    delivered = []
                    for row in receipts:
                        candidate = record(db, row, "receipt")
                        if candidate[1]["data"].get("status") == "DELIVERED":
                            delivered.append(candidate)
                    need(len(delivered) <= 1)
                    if delivered:
                        delivery_ref, receipt, _ = delivered[0]
                        data = receipt["data"]
                        need(receipt["target"] == target and receipt["lineage"] == [message_ref]
                             and data["message_ref"] == message_ref)
                        invocation, request_id, observed_id = (data["invocation_ref"], data["request_id"],
                                                               data["observed_read_event_id"])
                        boundary_id = "request:" + invocation["version_id"] + ":" + request_id
                        boundaries = rows(db, "receipt", boundary_id)
                        boundary_ref = grant = None
                        if boundaries:
                            boundary_ref, boundary, _ = boundaries[0]
                            q = boundary["data"]
                            need(boundary["target"] == target and q["status"] == "REQUEST_INPUTS"
                                 and q["invocation_ref"] == invocation and q["request_id"] == request_id)
                            selected = [x for x in q["resources"] if x["resource_ref"] == message_ref
                                        and x["observed_read_event_id"] == observed_id]
                            need(len(selected) == 1 and text in q["messages"])
                            grant = selected[0]["grant_ref"]
                        proof = (delivery_ref, invocation, request_id, observed_id, boundary_ref, grant)
            if proof is not None:
                delivery_ref, invocation, request_id, observed_id, boundary_ref, grant = proof
                # Read this original event at the already opened canonical cut.
                # The stock authority predicate is identical to canonical_events,
                # but the exact receipt has already selected its event identity.
                upper = read.cut.physical_head
                predicate = store._canonical_member_sql(member_kind="event",
                    member_identity_sql="e.event_id", published_event_sql="e.ordinal")
                chosen = db.execute(
                    "SELECT e.* FROM events e WHERE e.ordinal>0 AND e.ordinal<=? "
                    "AND e.event_id=? AND e.task_id=? AND e.event_type=? "
                    "AND e.producer_invocation_id=? AND " + predicate,
                    (upper, observed_id, str(core.task_id), "observed_read/v1",
                     invocation["logical_id"], upper, upper, upper, upper)).fetchall()
                need(len(chosen) == 1)
                payload = store._row_to_envelope(chosen[0]).payload
                need(payload.get("task_ref") == reference["task_ref"]
                     and payload.get("actor_invocation_ref") == invocation
                     and payload.get("resource_ref") == {"resource_id": out["message_ref"]["logical_id"],
                                           "resource_version_id": out["message_ref"]["version_id"]}
                     and payload.get("boundary") == "parent_receipt"
                     and type(payload.get("authorization_ref")) is dict
                     and (boundary_ref is None or payload["authorization_ref"] == grant)
                     and type(payload.get("resource_byte_count")) is int and payload["resource_byte_count"] > 0)
                out.update(delivery_status="DELIVERED", delivery_ref=delivery_ref,
                           observed_read_event_id=observed_id, invocation_ref=invocation,
                           request_id=request_id, observed_grant_ref=payload["authorization_ref"],
                           request_inputs_status=("frozen" if boundary_ref is not None else "not-observed"),
                           request_inputs_ref=boundary_ref, actual_model_request="not-claimed")
        finally:
            db.execute("ROLLBACK")
    read.cut.assert_unchanged(core)
    return out


def submit(control, arguments, command_id):
    from .registry.strict_contracts import ref_payload
    reference, target, text, read = _intent(control, arguments)
    if command_id != native_message_id(reference["session"], reference["request_id"]):
        raise ValueError("selected native command identity differs")
    core = control.owner._core
    prior = _selected_pair(core, read, reference, target, text)
    if prior is not None:
        return {**prior, "original_receipt": True}
    # No retry of an unknown. Pair is absent in the current owner's exact cut;
    # normal existing target contract applies only to this first submission.
    if read.status != "running":
        raise ValueError("new selected message requires the current running owner")
    status = control.receiver(target) or "QUEUED"
    read.cut.assert_unchanged(core)
    tx = core.begin(idempotency_key=f"owner:{command_id}:result:submission")
    from .registry.schema_catalog import canonical_json
    descriptors = {CONTEXT_DESCRIPTOR: canonical_json(reference).decode("utf-8")}
    message = control.publish("message", command_id, target, {"body": text},
        lineage=(control.owner.original_input_ref.as_version_ref(),),
        transaction=tx, descriptors=descriptors)
    result = control.publish("result", command_id, target,
        {"status": status, "message_ref": ref_payload(message.as_version_ref())},
        lineage=(message.as_version_ref(),), suffix="submission", transaction=tx,
        descriptors=descriptors)
    tx.commit()
    return {"status": status, "message_ref": ref_payload(message.as_version_ref()),
            "result_ref": ref_payload(result.as_version_ref()), "original_receipt": False}


def receipt(control, arguments):
    reference, target, text, read = _intent(control, arguments)
    result = _selected_pair(control.owner._core, read, reference, target, text, delivery=True)
    return result if result is not None else {"status": "UNKNOWN", "selected_effect": "not-observed"}


def independent_receipt(core, reference, *, target, body):
    """Only the chosen original read-only source under existing owner authority."""
    _reference_shape(reference)
    _, read = _current_context(core, reference["session"], reference["request_id"],
                               expected=reference)
    result = _selected_pair(core, read, reference, target, body, delivery=True)
    return result if result is not None else {"status": "UNKNOWN", "selected_effect": "not-observed"}
