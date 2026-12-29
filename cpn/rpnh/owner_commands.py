"""Immutable owner messages and request-boundary read resources.

Execution owns this port. Clients submit JSON commands over the local channel;
they neither create a Registry writer nor alter a submitted request.
"""
from __future__ import annotations

import json

from .registry.identities import TypedId, new_id
from .registry.models import VersionRef
from .registry.publication import _version_from_payload
from .registry.resource_service import _ResourceServiceKernel, _publish_private_system
from .registry.resources import (
    AcknowledgeResourceDelivery, AuthorizeResourceRelease, PrepareResourceDelivery,
    PrivateSystemOrigin, PublishResource, ResourceVersionRef,
)
from .registry.schema_catalog import canonical_json
from .registry.strict_contracts import ref_payload

SCHEMA = "rpnh/owner_control/v1"
_SUBMISSION_STATUSES = frozenset(("QUEUED", "TARGET_DELETED", "TARGET_UNRECEIVABLE"))
_SUBMISSION_UNKNOWN = "SUBMISSION_UNRESOLVED"
_MESSAGE_PROFILE_META = "owner_message_selection_profile"
_MESSAGE_PROFILE_PRESERVE = "preserve_submission_rejection/v1"


def _read_message_resume_profile(core):
    """A run's original choice, never a new caller-controlled resume option."""
    value = core.event_store.get_meta(_MESSAGE_PROFILE_META)
    if value is None:
        return False
    if value != _MESSAGE_PROFILE_PRESERVE:
        raise ValueError("unsupported owner message selection profile; no resume")
    return True


def _require_supported_message_profile_resume(core):
    """The pending-edit recovery entry still has no selected profile authority."""
    if _read_message_resume_profile(core):
        raise ValueError("owner message selection profile requires a qualified resume HOST; no writer opened")


class OwnerControl:
    def __init__(self, owner, *, preserve_submission_rejection=False):
        self.owner = owner
        self._preserve_submission_rejection = preserve_submission_rejection
        self.pending_edit = None
        self.stable_message_session = None
        from .owner_edits import OwnerEdits
        self.edits = OwnerEdits(owner)
        from .owner_materials import OwnerMaterials
        self.materials = OwnerMaterials(owner)

    def edit(self, arguments, command_id):
        return self.edits.submit(arguments, command_id)

    def publish(self, kind, command_id, target, data, *, lineage=(), transaction=None, suffix="",
                descriptors=None):
        owner = self.owner
        body = {"kind": kind, "command_id": command_id, "source": ref_payload(owner.principal_ref),
                "target": target, "data": data, "lineage": [ref_payload(ref) for ref in lineage]}
        owner._core.catalog.validate_schema_ref(SCHEMA, body)
        resource_lineage = tuple(ResourceVersionRef(ref.entity_id, ref.version_id)
                                 for ref in lineage if ref.entity_type == "resource_version/v1")
        return _publish_private_system(owner._core, owner.identity.task_ref, PublishResource(
            origin=PrivateSystemOrigin(owner.bootstrap_ref), payload=canonical_json(body),
            media_type="application/json", content_schema_ref=SCHEMA,
            summary=f"Owner {kind}", lifetime_ref=owner.bootstrap_ref,
            derived_from=resource_lineage,
            descriptors={**(descriptors or {}), "owner_control_kind": kind, "command_id": command_id},
            idempotency_key=f"owner:{command_id}:{kind}:{suffix}"), transaction=transaction)

    def records(self, kind, *, _reads=None):
        return list(self._owner_records(_reads=_reads, kinds=(kind,)))

    def _owner_records(self, *, _reads=None, kinds=None):
        core = self.owner._core
        if _reads is None:
            rows = core.event_store.canonical_object_rows(object_type="resource_version/v1")
        else:
            # Receipt reads use the existing canonical-member predicate at one
            # fixed Registry cut, without opening another reader or writer.
            if (_reads.store is not core.event_store or _reads.catalog is not core.catalog
                    or _reads.task_id != core.task_id):
                raise TypeError("owner records require their own Registry read cut")
            upper = _reads.db.execute("SELECT COALESCE(MAX(ordinal),0) FROM events").fetchone()[0]
            predicate = core.event_store._canonical_member_sql(member_kind="object",
                member_identity_sql="o.version_id", published_event_sql="published_event.ordinal")
            rows = _reads.db.execute("SELECT o.* FROM objects o JOIN events published_event "
                "ON published_event.event_id=o.published_event_id WHERE " + predicate
                + " AND o.object_type='resource_version/v1' ORDER BY o.rowid", (upper,) * 4).fetchall()
        for row in rows:
            metadata = json.loads(row["metadata_json"])
            if metadata.get("content_schema_ref") != SCHEMA:
                continue
            if _reads is None:
                prepared = core.get_version(row["version_id"])
                body = json.loads(core.object_store.read_registered(prepared))
            else:
                reference = VersionRef("resource_version/v1", TypedId.parse(row["logical_id"]),
                    TypedId.parse(row["version_id"]))
                prepared = _reads.prepared(reference, "resource_version/v1")
                body = _reads.document(reference)
            core.catalog.validate_schema_ref(SCHEMA, body)
            if ((kinds is None or body["kind"] in kinds)
                    and body["source"] == ref_payload(self.owner.principal_ref)
                    and metadata["task_ref"] == ref_payload(self.owner.identity.task_ref)):
                yield ResourceVersionRef(prepared.logical_id, prepared.version_id), body

    def _message_records(self):
        """Group the original canonical Owner traversal once, without persisting a cache."""
        selected = {name: [] for name in ("receipt", "message", "input_revision")}
        submissions = {}
        for ref, body in self._owner_records(kinds=("receipt", "message", "input_revision", "result")):
            kind = body["kind"]
            if kind in selected:
                selected[kind].append((ref, body))
            elif kind == "result":
                data = body["data"]
                # Other owner results (such as edit adoption) are not submissions.
                if "message_ref" in data or data.get("status") in (
                        "QUEUED", "TARGET_DELETED", "TARGET_UNRECEIVABLE"):
                    submissions.setdefault(body["command_id"], []).append(body)
        return selected, submissions

    @staticmethod
    def _submission_disposition(ref, message, submissions):
        candidates = submissions.get(message["command_id"], ())
        if len(candidates) != 1:
            return _SUBMISSION_UNKNOWN
        original = candidates[0]
        exact_ref = ref_payload(ref.as_version_ref())
        data = original["data"]
        status = data.get("status")
        if (type(status) is not str or status not in _SUBMISSION_STATUSES
                or original["target"] != message["target"]
                or set(data) != {"status", "message_ref"}
                or data["message_ref"] != exact_ref
                or original["lineage"] != [exact_ref]):
            return _SUBMISSION_UNKNOWN
        return status

    def receiver(self, target):
        from .registry.module_runtime import hydrate_module_runtime
        _executable, structure, _marking = hydrate_module_runtime(self.owner._core)
        transition = next((item for item in structure.compiled.symbolic.transitions if item.name == target), None)
        if transition is None:
            return "TARGET_DELETED"
        operation = next(item for item in structure.compiled.operations
                         if item.declaration.name == transition.operation)
        if (operation.declaration.request_port is None
                and operation.executor_declaration["contracts"].get("owner_messages") is not True):
            return "TARGET_UNRECEIVABLE"
        return None

    def message(self, arguments, command_id):
        if set(arguments) - {"target", "body", "input_revision"}:
            raise ValueError("message carries undeclared arguments")
        target, text = arguments["target"], arguments["body"]
        if not isinstance(target, str) or not target or not isinstance(text, str):
            raise TypeError("owner message requires a symbolic target and text")
        if "input_revision" in arguments:
            return self._typed_message(target, text, arguments["input_revision"], command_id)
        existing = [(ref, body) for ref, body in self.records("message") if body["command_id"] == command_id]
        data = {"body": text}
        if existing:
            ref, previous = existing[0]
            if len(existing) != 1 or previous["target"] != target or previous["data"] != data:
                raise ValueError("owner command id was reused for different message data")
        else:
            ref = self.publish("message", command_id, target, data,
                lineage=(self.owner.original_input_ref.as_version_ref(),))
        reason = self.receiver(target)
        status = reason or "QUEUED"
        result = self.publish("result", command_id, target,
            {"status": status, "message_ref": ref_payload(ref.as_version_ref())},
            lineage=(ref.as_version_ref(),), suffix="submission")
        return {"status": status, "message_ref": ref_payload(ref.as_version_ref()),
                "result_ref": ref_payload(result.as_version_ref())}

    def _typed_previous(self, target, data, command_id):
        """Only observe the original exact compound receipt, never repair old pieces."""
        from .registry.identities import fresh_bootstrap_resource_id
        owner = self.owner
        core = owner._core
        store = core.event_store
        publication_keys = (
            ("typed", f"{command_id}:input"),
            ("message", f"owner:{command_id}:message:"),
            ("input_revision", f"owner:{command_id}:input_revision:"),
            ("result", f"owner:{command_id}:result:submission"),
        )
        rows = {
            kind: store.object_rows_by_logical(fresh_bootstrap_resource_id(
                core.task_id, owner.bootstrap_ref.version_id, key))
            for kind, key in publication_keys
        }
        if not any(rows.values()):
            return None
        if any(len(items) != 1 for items in rows.values()):
            raise ValueError("existing typed owner command acceptance is incomplete or uncertain")
        task_ref = ref_payload(owner.identity.task_ref)
        bootstrap = ref_payload(owner.bootstrap_ref)
        original = ref_payload(owner.original_input_ref.as_version_ref())
        source = ref_payload(owner.principal_ref)
        selected = {}
        for kind, items in rows.items():
            row = items[0]
            version_id = TypedId.parse(row["version_id"])
            if (row["object_type"] != "resource_version/v1"
                    or store.canonical_object_row(version_id) is None):
                raise ValueError("existing typed owner command acceptance is not canonical")
            prepared = core.get_version(version_id)
            metadata = prepared.metadata
            if (str(prepared.logical_id) != row["logical_id"]
                    or metadata.get("task_ref") != task_ref
                    or metadata.get("branch_id") != core.branch_id
                    or metadata.get("producer_ref") != bootstrap
                    or metadata.get("lifetime_ref") != bootstrap
                    or metadata.get("origin_kind") != "private_system"):
                raise ValueError("existing typed owner command authority differs")
            payload = core.object_store.read_registered(prepared)
            reference = ref_payload(ResourceVersionRef(
                prepared.logical_id, prepared.version_id).as_version_ref())
            descriptors = metadata.get("descriptors", {})
            ancestry = metadata["reference_provenance"]["derived_from_refs"]
            if kind == "typed":
                declaration = data["input_revision"]
                if (not isinstance(declaration, dict)
                        or set(declaration) != {"schema_id", "value", "summary"}
                        or descriptors.get("owner_input_command_id") != f"{command_id}:input"
                        or metadata.get("content_schema_ref") != declaration["schema_id"]
                        or metadata.get("summary") != declaration["summary"]
                        or payload != canonical_json(declaration["value"])
                        or len(ancestry) not in (1, 2) or original not in ancestry):
                    raise ValueError("owner command id was reused for different typed input")
                selected[kind] = (reference, None)
                continue
            body = json.loads(payload)
            core.catalog.validate_schema_ref(SCHEMA, body)
            if (metadata.get("content_schema_ref") != SCHEMA
                    or descriptors.get("owner_control_kind") != kind
                    or descriptors.get("command_id") != command_id
                    or body["kind"] != kind or body["command_id"] != command_id
                    or body["source"] != source or body["target"] != target
                    or sorted(body["lineage"], key=canonical_json) != sorted(ancestry, key=canonical_json)):
                raise ValueError("owner command id was reused for different message authority or target")
            selected[kind] = (reference, body)
        typed_ref, _ = selected["typed"]
        message_ref, message = selected["message"]
        _, marker = selected["input_revision"]
        result_ref, result = selected["result"]
        if (message["data"] != data or message["lineage"] != [original]
                or marker["data"] != {"input_authority_ref": typed_ref, "message_ref": message_ref}
                or marker["lineage"] != [message_ref, typed_ref, original]
                or result["data"].get("message_ref") != message_ref
                or set(result["data"]) != {"status", "message_ref"}
                or result["data"]["status"] not in ("QUEUED", "TARGET_DELETED", "TARGET_UNRECEIVABLE")
                or result["lineage"] != [message_ref]):
            raise ValueError("existing typed owner command acceptance differs")
        return {"status": result["data"]["status"], "message_ref": message_ref,
                "result_ref": result_ref}

    def _typed_message(self, target, text, declaration, command_id):
        data = {"body": text, "input_revision": declaration}
        prior = self._typed_previous(target, data, command_id)
        if prior is not None:
            return prior
        # One existing Registry transaction is the acceptance boundary for the
        # four original publications; no prospective state before its commit.
        owner = self.owner
        tx = owner._core.begin(idempotency_key=f"owner:{command_id}:result:submission")
        with tx.stage_payloads():
            revision = self.publish_input(declaration, command_id=f"{command_id}:input",
                derived_from=(self.current_input(), owner.original_input_ref), transaction=tx)
            message = self.publish("message", command_id, target, data,
                lineage=(owner.original_input_ref.as_version_ref(),), transaction=tx)
            self.publish("input_revision", command_id, target,
                {"input_authority_ref": ref_payload(revision.as_version_ref()),
                 "message_ref": ref_payload(message.as_version_ref())},
                lineage=(message.as_version_ref(), revision.as_version_ref(),
                         owner.original_input_ref.as_version_ref()), transaction=tx)
            status = self.receiver(target) or "QUEUED"
            result = self.publish("result", command_id, target,
                {"status": status, "message_ref": ref_payload(message.as_version_ref())},
                lineage=(message.as_version_ref(),), suffix="submission", transaction=tx)
        tx.commit()
        owner.current_input_ref = revision
        return {"status": status, "message_ref": ref_payload(message.as_version_ref()),
                "result_ref": ref_payload(result.as_version_ref())}

    def publish_input(self, declaration, *, command_id, derived_from=(),
                      transaction=None, descriptors=None):
        """Explicit JSON owner input, through normal registered schema authority."""
        if (not isinstance(declaration, dict)
                or set(declaration) != {"schema_id", "value", "summary"}
                or not isinstance(declaration["schema_id"], str)
                or not isinstance(declaration["summary"], str)):
            raise ValueError("owner input requires schema_id, JSON value and summary")
        owner = self.owner
        schema_id = declaration["schema_id"]
        schema = owner.registration.declaration("schema", schema_id)["schema"]
        from jsonschema import Draft7Validator
        from .registry.schema_catalog import PROTECTED_SCHEMA_REFS
        Draft7Validator(schema).validate(declaration["value"])
        lineage = tuple(dict.fromkeys(derived_from))
        return _publish_private_system(owner._core, owner.identity.task_ref, PublishResource(
            origin=PrivateSystemOrigin(owner.bootstrap_ref), payload=canonical_json(declaration["value"]),
            media_type="application/json", content_schema_ref=schema_id,
            content_schema_authority_ref=(None if schema_id in PROTECTED_SCHEMA_REFS
                else owner.schema_gateway.schema_refs[schema_id]),
            summary=declaration["summary"], lifetime_ref=owner.bootstrap_ref,
            derived_from=lineage, descriptors={**(descriptors or {}), "owner_input_command_id": command_id},
            idempotency_key=command_id), transaction=transaction)

    def current_input(self):
        """Prospective authority is derived from immutable registered revisions."""
        return self._current_input(self.records("input_revision"))

    def _current_input(self, revisions):
        if not revisions:
            return self.owner.original_input_ref
        ref = _version_from_payload(revisions[-1][1]["data"]["input_authority_ref"])
        return ResourceVersionRef(ref.entity_id, ref.version_id)

    def pending_messages(self):
        """Read-only exact receipts; deleted targets are visible, never rerouted."""
        if self._preserve_submission_rejection:
            selected, submissions = self._message_records()
            delivered = {body["data"].get("message_ref", {}).get("version_id")
                         for _ref, body in selected["receipt"]
                         if body["data"].get("status") == "DELIVERED"}
            pending = []
            for ref, body in selected["message"]:
                if str(ref.resource_version_id) in delivered:
                    continue
                status = self._submission_disposition(ref, body, submissions)
                row = {"message_ref": ref_payload(ref.as_version_ref()),
                       "target": body["target"], "status": status}
                if status == "QUEUED":
                    row["status"] = self.receiver(body["target"]) or "QUEUED"
                elif status != _SUBMISSION_UNKNOWN:
                    row["disposition"] = "AUDIT_ONLY"
                pending.append(row)
            return pending
        delivered = {body["data"].get("message_ref", {}).get("version_id")
                     for _ref, body in self.records("receipt") if body["data"].get("status") == "DELIVERED"}
        return [{"message_ref": ref_payload(ref.as_version_ref()), "target": body["target"],
                 "status": self.receiver(body["target"]) or "QUEUED"}
                for ref, body in self.records("message") if str(ref.resource_version_id) not in delivered]

    def deliver(self, context, kernel, resource, key):
        """Ordinary read-grant extension, release and acknowledged exact bytes."""
        core = self.owner._core
        grant = core.capabilities.issue(target_invocation_id=context.invocation_ref.entity_id,
            operation_binding_ref=context.operation_binding_ref, resource_version_ids=(resource.resource_version_id,),
            revocation_condition="invocation closes", idempotency_key=f"{key}:grant")
        row = core._logical_object(grant, "capability_grant/v1")
        grant_ref = VersionRef("capability_grant/v1", grant, TypedId.parse(row["version_id"], expected="grant"))
        core.capabilities.transition(grant, "activate", payload={}, idempotency_key=f"{key}:activate")
        core.capabilities.transition(grant, "allow", payload={}, idempotency_key=f"{key}:allow")
        prepared = kernel.prepare_delivery(context, PrepareResourceDelivery(resource, grant_ref,
            new_id("resource_delivery"), f"{key}:prepare", "parent_receipt", "owner request input"))
        release = kernel.authorize_release(context, AuthorizeResourceRelease(prepared.delivery_ref,
            "parent_receipt", new_id("release_nonce"), f"{key}:release"))
        payload = kernel._consume_authorized_release(context, release)
        boundary = kernel._record_boundary_receipt(context, release, outcome="acknowledged",
            positive_byte_count=len(payload), consumer_evidence="request builder consumed registered owner input",
            idempotency_key=f"{key}:boundary")
        receipt = kernel.acknowledge_delivery(context, AcknowledgeResourceDelivery(release.delivery_ref,
            boundary, "acknowledged", f"{key}:acknowledge"))
        return {"resource_ref": ref_payload(resource.as_version_ref()), "grant_ref": ref_payload(grant_ref),
                "observed_read_event_id": str(receipt.observed_read_event_id)}, payload

    @staticmethod
    def _partial_request_prior(invocation, target, request_id, key, receipts, message_rows):
        """Select only already-read records; soundness/authorization checked later."""
        from .registry.event_store import RegistryConflict

        def require(value):
            if not value:
                raise RegistryConflict(
                    "RECOVERY_REQUIRED: owner request has incomplete or conflicting original delivery")

        if not receipts:
            return {}
        expected = {f"{key}:{ref.resource_version_id}:delivered": (ref, body)
                    for ref, body in message_rows if body["target"] == target}
        prior = {}
        for receipt_ref, body in receipts:
            data = body["data"]
            command = body["command_id"]
            selected = expected.get(command)
            same = (data.get("status") == "DELIVERED"
                    and data.get("invocation_ref") == invocation
                    and data.get("request_id") == request_id)
            if selected is None and not same:
                continue
            require(selected is not None and same)
            resource, message = selected
            version = str(resource.resource_version_id)
            message_ref = ref_payload(resource.as_version_ref())
            require(version not in prior and body["target"] == target
                    and body["lineage"] == [message_ref]
                    and data.get("message_ref") == message_ref
                    and type(data.get("observed_read_event_id")) is str
                    and data["observed_read_event_id"]
                    and set(data) == {"status", "message_ref", "request_id",
                                      "invocation_ref", "observed_read_event_id"})
            prior[version] = (resource, message, receipt_ref, body)
        return prior

    def _partial_request_selections(self, context, kernel, target, request_id, key,
                                    receipts, message_rows, delivered, reason, *, submissions=None,
                                    selected_revisions=None):
        """One still-live incomplete request only; original receipts, no new delivery."""
        from .registry.event_store import RegistryConflict

        def require(value):
            if not value:
                raise RegistryConflict(
                    "RECOVERY_REQUIRED: owner request has incomplete or conflicting original delivery")

        invocation = ref_payload(context.invocation_ref)
        prior = self._partial_request_prior(invocation, target, request_id, key, receipts, message_rows)
        if not prior:
            return None
        require(reason is None)
        if submissions is not None:
            # Selected message profile never re-exposes a negative or unresolved submission.
            # Establish this from the same original selection before rehydration.
            for resource, message, _receipt_ref, _body in prior.values():
                require(self._submission_disposition(resource, message, submissions) == "QUEUED")

        owner, core = self.owner, self.owner._core
        store = core.event_store
        firing = context.own_transition_firing_ref
        view = store.firing_view(firing_version_id=firing.version_id,
                                 invocation_version_id=context.invocation_ref.version_id)
        upper = view.canonical.through_ordinal
        # This recovery lane covers the original-input case proven by A.
        # Fresh requests retain the original prospective revised-input route.
        if submissions is None:
            input_authority = self.current_input()
        else:
            require(selected_revisions is not None)
            input_authority = self._current_input(selected_revisions)
        require(input_authority == owner.original_input_ref)
        selections = {}
        first_ordinal = None
        for version, (resource, message, receipt_ref, body) in prior.items():
            selected, ordinal = self._rehydrate_request_delivery(
                context, kernel, view, resource, message, receipt_ref, body, key)
            selections[version] = selected
            first_ordinal = ordinal if first_ordinal is None else min(first_ordinal, ordinal)
        for receipt_ref, body in receipts:
            data = body["data"]
            if data.get("status") == "DELIVERED":
                version = data.get("message_ref", {}).get("version_id")
                if version in prior:
                    require(receipt_ref == prior[version][2])
            if (data.get("invocation_ref") != invocation
                    or data.get("status") not in {"DELIVERED", "REQUEST_INPUTS"}):
                continue
            if data.get("request_id") == request_id:
                # The unique valid full receipt already returned above.
                require(data["status"] != "REQUEST_INPUTS")
                continue
            # Only an already-read, same-invocation receipt is considered.
            # The original object publication event, not rowid or clock,
            # orders it relative to the first acknowledged partial.
            kernel._exact_object_for_view(
                view.canonical, receipt_ref.as_version_ref(), expected_type="resource_version/v1")
            event = store.object_publication_event(
                receipt_ref.resource_version_id, object_type="resource_version/v1")
            require(type(event.ordinal) is int and 0 < event.ordinal <= upper
                    and event.ordinal < first_ordinal)

        pending = []
        for ref, body in message_rows:
            version = str(ref.resource_version_id)
            if body["target"] != target or (version in delivered and version not in prior):
                continue
            # An incomplete typed revision is a different authority problem,
            # even when current_input still happens to be the original.
            require(set(body["data"]) == {"body"})
            if version not in delivered:
                pending.append(f"{key}:{ref.resource_version_id}")
        # Check only this recovery's intended fresh deliveries and its
        # prospective input. The original boundary API's durable key is
        # :boundary:boundary-receipt; retain the original material replay
        # guard's argument spelling too. Neither authorizes a new operation.
        suffixes = (":grant", ":activate", ":allow", ":prepare", ":release",
                    ":boundary", ":boundary:boundary-receipt", ":acknowledge")
        with store.connection_scope() as db:
            def prior_transaction(keys):
                marks = ",".join("?" for _ in keys)
                return db.execute(
                    "SELECT 1 FROM transactions WHERE task_id=? "
                    f"AND idempotency_key IN ({marks}) LIMIT 1",
                    (str(core.task_id), *keys)).fetchone() is not None
            # Optional turn execution uses these original exact request keys.
            # An existing/uncertain key cannot authorize rebuilding input.
            require(not prior_transaction(tuple(request_id + s for s in
                                                (":recipe", ":call", ":provider"))))
            for prefix in (*pending, key + ":input-authority"):
                require(not prior_transaction(tuple(prefix + s for s in suffixes)))
        kernel._revalidate_invocation(context, boundary="resource-delivery")
        require(store.max_ordinal() == upper
                and store.writer_epoch == core.writer_epoch)
        return selections

    def _rehydrate_request_delivery(self, context, kernel, view, resource, message,
                                    receipt_ref, receipt, key):
        """Prove an old acknowledged input under current authority, without I/O replay."""
        from .registry.event_store import RegistryConflict

        def require(value):
            if not value:
                raise RegistryConflict(
                    "RECOVERY_REQUIRED: original owner request delivery is not exactly acknowledged")

        owner, core = self.owner, self.owner._core
        store = core.event_store
        bootstrap = ref_payload(owner.bootstrap_ref)
        task = ref_payload(context.task_ref)
        inv = ref_payload(context.invocation_ref)
        firing = ref_payload(context.own_transition_firing_ref)
        pair = {"resource_id": str(resource.resource_id),
                "resource_version_id": str(resource.resource_version_id)}
        message_ref = ref_payload(resource.as_version_ref())
        prefix = f"{key}:{resource.resource_version_id}"
        upper = view.canonical.through_ordinal

        def control_metadata(prepared, body, kind):
            md = prepared.metadata
            require(md.get("content_schema_ref") == SCHEMA
                    and md.get("task_ref") == task
                    and md.get("branch_id") == core.branch_id
                    and md.get("origin_kind") == "private_system"
                    and md.get("origin", {}).get("primary_ref") == bootstrap
                    and md.get("producer_ref") == bootstrap
                    and md.get("lifetime_ref") == bootstrap
                    and md.get("descriptors", {}).get("owner_control_kind") == kind
                    and md.get("descriptors", {}).get("command_id") == body["command_id"]
                    and body["source"] == ref_payload(owner.principal_ref))
        require(store.canonical_object_row(
            resource.resource_version_id, through_ordinal=upper) is not None)
        original = kernel._firing_prepared(context, resource, view=view)
        control_metadata(original, message, "message")
        require(message["kind"] == "message"
                and message["lineage"] == [ref_payload(owner.original_input_ref.as_version_ref())]
                and type(message["data"].get("body")) is str)
        record = kernel._exact_object_for_view(
            view.canonical, receipt_ref.as_version_ref(), expected_type="resource_version/v1")
        control_metadata(record, receipt, "receipt")
        require(receipt["kind"] == "receipt" and receipt["command_id"] == prefix + ":delivered"
                and receipt["target"] == message["target"] and receipt["lineage"] == [message_ref])
        publication = store.object_publication_event(
            receipt_ref.resource_version_id, object_type="resource_version/v1")

        observed_id = TypedId.parse(receipt["data"]["observed_read_event_id"], expected="event")
        observed = store.event_by_id(observed_id)
        require(observed is not None and observed.event_type == "observed_read/v1"
                and observed.idempotency_key == prefix + ":acknowledge:observed-read")
        op = observed.payload
        delivery_id = TypedId.parse(op["delivery_id"], expected="resource_delivery")
        # Exact original delivery, not every event in the invocation.
        terminals = store.list_events_by_aggregate(str(delivery_id), event_types=(
            "resource_delivery_acknowledged/v1", "resource_delivery_failed/v1",
            "resource_delivery_unknown/v1"))
        require(len(terminals) == 1
                and terminals[0].event_type == "resource_delivery_acknowledged/v1")
        ack = terminals[0]
        require(ack.idempotency_key == prefix + ":acknowledge"
                and ack.transaction_id == observed.transaction_id)
        same_tx = store.list_events_by_transaction(str(ack.transaction_id))
        reads = [event for event in same_tx if event.event_type == "observed_read/v1"]
        require(len(reads) == 1 and reads[0].event_id == observed.event_id)
        with store.connection_scope() as db:
            txn = db.execute(
                "SELECT task_id,status,idempotency_key FROM transactions WHERE transaction_id=?",
                (str(ack.transaction_id),)).fetchone()
            require(txn is not None and txn["task_id"] == str(core.task_id)
                    and txn["status"] == "committed"
                    and txn["idempotency_key"] == prefix + ":acknowledge")
            canonical = store._canonical_member_sql(member_kind="event",
                member_identity_sql="e.event_id", published_event_sql="e.ordinal")
            for event in (ack, observed):
                require(event.task_id == core.task_id and event.branch_id == core.branch_id
                        and event.task_round_id == context.task_round_ref.entity_id
                        and event.net_instance_id == context.net_instance_ref.entity_id
                        and event.producer_invocation_id == context.invocation_ref.entity_id
                        and event.producer_principal == str(context.principal_ref.entity_id)
                        and event.aggregate_id == str(delivery_id)
                        and event.aggregate_type == "resource_delivery/v1"
                        and type(event.ordinal) is int and 0 < event.ordinal <= upper)
                if ("event", str(event.event_id)) not in view.temporary_members:
                    member = db.execute(
                        "SELECT 1 FROM events e WHERE e.event_id=? AND " + canonical,
                        (str(event.event_id), upper, upper, upper, upper)).fetchone()
                    require(member is not None)
        require(ack.ordinal < observed.ordinal < publication.ordinal <= upper)

        ap = ack.payload
        require(ap.get("outcome") == "acknowledged"
                and op.get("origin") == context.origin
                and op.get("task_ref") == task
                and op.get("task_branch_ref") == ref_payload(context.task_branch_ref)
                and op.get("task_round_ref") == ref_payload(context.task_round_ref)
                and op.get("net_ref") == ref_payload(context.net_instance_ref)
                and op.get("actor_invocation_ref") == inv
                and op.get("accounting_parent_ref") == ref_payload(context.accounting_parent_invocation_ref)
                and op.get("node_ref") == (ref_payload(context.own_node_ref) if context.own_node_ref else None)
                and op.get("activation_ref") == (ref_payload(context.activation_ref or context.authorization_lifetime_activation_ref)
                                                   if (context.activation_ref or context.authorization_lifetime_activation_ref) else None)
                and op.get("firing_ref") == firing and op.get("resource_ref") == pair
                and op.get("boundary") == "parent_receipt"
                and op.get("transaction_id") == str(ack.transaction_id)
                and op.get("witness_ref") == ap.get("witness_ref")
                and op.get("boundary_receipt_ref") == ap.get("boundary_receipt_ref")
                and type(op.get("resource_byte_count")) is int
                and op["resource_byte_count"] == original.size)
        grant_ref = _version_from_payload(op["authorization_ref"])
        grant = kernel._exact_object_for_view(
            view, grant_ref, expected_type="capability_grant/v1").metadata
        require(grant.get("resource_version_ids") == [str(resource.resource_version_id)])
        auth_ref = _version_from_payload(ap["delivery_ref"])
        term_ref = _version_from_payload(ap["terminal_delivery_ref"])
        boundary_ref = _version_from_payload(ap["boundary_receipt_ref"])
        witness_ref = _version_from_payload(ap["witness_ref"])
        def delivery(reference, state):
            value = kernel._exact_object_for_view(
                view, reference, expected_type="resource_delivery/v1").metadata
            require(reference.entity_id == delivery_id
                    and value.get("delivery_id") == str(delivery_id)
                    and value.get("delivery_version_id") == str(reference.version_id)
                    and value.get("state") == state
                    and value.get("context_ref") == inv
                    and value.get("accounting_parent_ref") == ref_payload(context.accounting_parent_invocation_ref)
                    and value.get("resource_ref") == pair
                    and value.get("resource_byte_count") == original.size
                    and value.get("authorization_ref") == ref_payload(grant_ref)
                    and value.get("boundary") == "parent_receipt"
                    and value.get("purpose") == "owner request input")
            return value
        authorized = delivery(auth_ref, "release_authorized")
        terminal = delivery(term_ref, "acknowledged")
        prepared_ref = _version_from_payload(authorized["previous_delivery_ref"])
        prepared = delivery(prepared_ref, "prepared")
        require(prepared.get("previous_delivery_ref") is None
                and prepared.get("witness_ref") is None
                and prepared.get("boundary_receipt_ref") is None
                and authorized.get("witness_ref") == ref_payload(witness_ref)
                and authorized.get("boundary_receipt_ref") is None
                and terminal.get("previous_delivery_ref") == ref_payload(auth_ref)
                and terminal.get("witness_ref") == ref_payload(witness_ref)
                and terminal.get("boundary_receipt_ref") == ref_payload(boundary_ref))
        boundary = kernel._exact_object_for_view(
            view, boundary_ref, expected_type="delivery_boundary_receipt/v1").metadata
        require(boundary.get("receipt_id") == str(boundary_ref.entity_id)
                and boundary.get("receipt_version_id") == str(boundary_ref.version_id)
                and boundary.get("delivery_ref") == ref_payload(auth_ref)
                and boundary.get("outcome") == "acknowledged"
                and boundary.get("boundary") == "parent_receipt"
                and boundary.get("resource_byte_count") == original.size
                and type(boundary.get("positive_byte_count")) is int
                and boundary["positive_byte_count"] == original.size
                and boundary.get("witness_ref") == ref_payload(witness_ref))
        witness = kernel._exact_object_for_view(
            view, witness_ref, expected_type="resource_release_witness/v1").metadata
        require(witness.get("witness_id") == str(witness_ref.entity_id)
                and witness.get("witness_version_id") == str(witness_ref.version_id)
                and witness.get("delivery_ref") == ref_payload(prepared_ref)
                and witness.get("resource_ref") == pair
                and witness.get("resource_byte_count") == original.size
                and witness.get("context_ref") == inv
                and witness.get("authorization_ref") == ref_payload(grant_ref)
                and witness.get("boundary") == "parent_receipt")

        # Preserve the mature replay's exact preparation identity and the
        # original publication closure without calling the ACK path again.
        # Every row below was already selected through the current view.
        expected_keys = {
            str(grant_ref.version_id): prefix + ":grant",
            str(prepared_ref.version_id): prefix + ":prepare",
            str(auth_ref.version_id): prefix + ":release",
            str(witness_ref.version_id): prefix + ":release",
            str(boundary_ref.version_id): prefix + ":boundary:boundary-receipt",
            str(term_ref.version_id): prefix + ":acknowledge",
            str(receipt_ref.resource_version_id): f"owner:{prefix}:delivered:receipt:",
        }
        require(len(expected_keys) == 7)
        marks = ",".join("?" for _ in expected_keys)
        with store.connection_scope() as db:
            rows = db.execute(
                "SELECT o.version_id,o.transaction_id,t.task_id,t.status,t.idempotency_key "
                "FROM objects o JOIN transactions t ON t.transaction_id=o.transaction_id "
                f"WHERE o.version_id IN ({marks})", tuple(expected_keys)).fetchall()
        require(len(rows) == len(expected_keys)
                and all(row["task_id"] == str(core.task_id) and row["status"] == "committed"
                        and row["idempotency_key"] == expected_keys[row["version_id"]]
                        for row in rows)
                and next(row["transaction_id"] for row in rows
                         if row["version_id"] == str(term_ref.version_id)) == str(ack.transaction_id)
                and next(row["transaction_id"] for row in rows
                         if row["version_id"] == str(receipt_ref.resource_version_id))
                    == str(publication.transaction_id))

        # The completed read is old evidence, NOT a new release. A new
        # prospective freeze must nevertheless obey today's exact grant,
        # invocation, consumer and availability checks.
        kernel._authorize_resource(context, grant_ref, resource, metadata_only=False)
        return ({"resource_ref": message_ref, "grant_ref": ref_payload(grant_ref),
                 "observed_read_event_id": str(observed.event_id)}, publication.ordinal)

    def request_boundary(self, context, request_id):
        """Select/deliver feedback once BEFORE assembling this new request.

        The immutable boundary resource is the request's input selection. An
        existing request id returns its old selection, never backfilled text.
        Caller publishes its normal request using these ordinary read receipts.
        """
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("new request identity is required")
        owner, core = self.owner, self.owner._core
        kernel = _ResourceServiceKernel(core)
        from .registry.firing_authority import canonical_invocation
        canonical = canonical_invocation(core, kernel, context.invocation_ref)
        if canonical.context != context:
            raise ValueError("request boundary context differs from exact Registry invocation")
        context = canonical.context
        from .registry.firing_authority import verify_transition_firing
        firing = verify_transition_firing(core, kernel, canonical)
        key = f"request:{context.invocation_ref.version_id}:{request_id}"
        if self._preserve_submission_rejection:
            evidence, submissions = self._message_records()
            receipt_records = evidence["receipt"]
        else:
            evidence = submissions = None
            receipt_records = self.records("receipt")
        previous = [(ref, body) for ref, body in receipt_records
                    if body["command_id"] == key and body["data"].get("status") == "REQUEST_INPUTS"]
        if previous:
            if len(previous) != 1:
                raise ValueError("request input boundary has conflicting evidence")
            return previous[0][1]["data"]
        reason = self.receiver(firing.transition_id)
        receipts = self.records("receipt") if evidence is None else receipt_records
        delivered = {body["data"].get("message_ref", {}).get("version_id")
                     for _ref, body in receipts
                     if body["data"].get("status") == "DELIVERED"}
        message_rows = self.records("message") if evidence is None else evidence["message"]
        selected_revisions = None if evidence is None else evidence["input_revision"]
        recovered = self._partial_request_selections(
            context, kernel, firing.transition_id, request_id, key, receipts,
            message_rows, delivered, reason, submissions=submissions, selected_revisions=selected_revisions)
        inputs, messages, failures = [], [], []
        for ref, body in message_rows:
            if body["target"] != firing.transition_id:
                continue
            version = str(ref.resource_version_id)
            if recovered is not None and version in recovered:
                inputs.append(recovered[version])
                messages.append(body["data"]["body"])
                continue
            if version in delivered:
                continue
            if evidence is not None:
                status = self._submission_disposition(ref, body, submissions)
                if status == _SUBMISSION_UNKNOWN:
                    failures.append({"message_ref": ref_payload(ref.as_version_ref()), "reason": status})
                    continue
                if status != "QUEUED":
                    # The original negative submission remains available to its Owner.
                    # Do not hand its body, grant, or a made-up receipt to this firing.
                    continue
            if reason:
                failures.append({"message_ref": ref_payload(ref.as_version_ref()), "reason": reason})
                continue
            prefix = f"{key}:{ref.resource_version_id}"
            selected, payload = self.deliver(context, kernel, ref, prefix)
            message_data = json.loads(payload)
            inputs.append(selected)
            messages.append(message_data["data"]["body"])
            self.publish("receipt", f"{prefix}:delivered", firing.transition_id,
                {"status": "DELIVERED", "message_ref": ref_payload(ref.as_version_ref()),
                 "request_id": request_id, "invocation_ref": ref_payload(context.invocation_ref),
                 "observed_read_event_id": selected["observed_read_event_id"]}, lineage=(ref.as_version_ref(),))
        current_input = (self.current_input() if evidence is None else
                         self._current_input(evidence["input_revision"]))
        if current_input != owner.original_input_ref:
            selected, _payload = self.deliver(context, kernel, current_input, f"{key}:input-authority")
            inputs.append(selected)
        result = {"status": "REQUEST_INPUTS", "request_id": request_id,
                  "invocation_ref": ref_payload(context.invocation_ref), "resources": inputs,
                  "messages": messages, "undeliverable": failures,
                  "input_authority_ref": ref_payload(current_input.as_version_ref())}
        self.publish("receipt", key, firing.transition_id, result,
                     lineage=(owner.original_input_ref.as_version_ref(),))
        return result


__all__ = ("OwnerControl",)
