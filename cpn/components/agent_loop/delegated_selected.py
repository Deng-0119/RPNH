"""Selected private stock leaf: exact material navigation and managed read.

This is an Owner-side dispatch path, not a new grant, Actor, or Reader.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from collections.abc import Mapping
from cpn.rpnh.registry.publication import _resource_from_payload, _ref_payload
from cpn.rpnh.registry.resource_service import _resource_payload
from cpn.rpnh.registry.schema_catalog import canonical_json
from cpn.rpnh.registry.errors import (
    ResourceIntegrityFault, ResourcePayloadSchemaViolation,
    UnauthorizedResourceDelivery, UnknownResourceVersion,
)
from cpn.rpnh.runtime_policy import DELEGATED_LEAF_CAPABILITY_FIELD as FIELD, DELEGATED_LEAF_CAPABILITY_MODE as MODE

def selected_policy(service, execution, context, loop, backend):
    """Compare the real stock bound port and immutable backend, not a tool hint."""
    from cpn.components.execution_services import ExecutionServices
    from cpn.llm_adapters.factory import BoundLLMInputPort
    from cpn.llm_adapters.local_process import LocalProcessInputPort
    from cpn.rpnh.runtime_policy import runtime_policy_from_document
    stock = getattr(service.invoke_tool, "__self__", None)
    actual = None
    if (type(stock) is ExecutionServices
            and getattr(service.invoke_tool, "__func__", None) is ExecutionServices._invoke_registered_tool):
        actual = stock._selected_input_port(execution)
    real = getattr(actual, "execution_policy", {})
    real_runtime = real.get("runtime", {}) if isinstance(real, Mapping) else {}
    selection = backend.get("selection", {})
    runtime = selection.get("runtime", {}) if isinstance(selection, Mapping) else {}
    enabled = isinstance(runtime, Mapping) and FIELD in runtime
    actual_enabled = isinstance(real_runtime, Mapping) and FIELD in real_runtime
    if not enabled and not actual_enabled:
        return None
    if (not enabled or not actual_enabled or runtime[FIELD] != MODE
            or real_runtime[FIELD] != MODE
            or backend.get("model") != loop.model_condition
            or type(actual) is not BoundLLMInputPort
            or type(actual._port) is not LocalProcessInputPort
            or hasattr(actual, "_public_identity_bytes")
            or selection.get("adapter_kind") != "local_process"
            or selection.get("normal_history_reasoning_replay", False) is not False
            or real.get("adapter_kind") != "local_process"
            or real.get("normal_history_reasoning_replay", False) is not False
            or canonical_json(dict(real_runtime)) != canonical_json(dict(runtime))):
        raise ResourceIntegrityFault("selected leaf differs from its actual private stock binding")
    return runtime_policy_from_document(runtime, allow_registered_input_history=True,
        allow_registry_catalog_delivery=True, allow_mcp_semantic_mirror=True,
        allow_delegated_leaf_capability=True)

def _managed(service, context, name):
    from cpn.plugins.managed_tools import ManagedPluginInvocationService, PluginError
    from cpn.plugins.api import json_copy
    binding = service._managed_tool_bindings(context).get(name)
    if binding is None or binding["effect"] not in {"pure", "external_read"}:
        return None
    _b, _c, operation = service._declared(context)
    host = getattr(service, "managed_plugin_services", {}).get(
        operation.declaration.config.get("semantic_node_id"))
    if type(host) is not ManagedPluginInvocationService:
        return None
    try:
        declaration = host.catalog.declaration(name)
    except PluginError:
        return None
    # Match the admitted visible name, exact key, selector and actual effect.
    if (declaration.registration_key != binding["registration_key"]
            or declaration.selector != binding["selector"]
            or declaration.effect != binding["effect"]
            or declaration.max_result_bytes != binding["max_result_bytes"]
            or any(json_copy(declaration.identity.get(k)) != json_copy(v) for k,v in binding.items()
                   if k in {"binding_identity", "binding_digest",
                            "plugin_catalog_identity", "plugin_catalog_digest"})):
        return None
    return host, declaration

def _native(service, execution, name):
    from cpn.components.execution_services import resolve_registered_tool
    from cpn.components.agent_loop.action_execution import OPTIONAL_TOOL_BINDINGS
    registered = service.owner.registration.declaration("tool", name)
    impl, expected = OPTIONAL_TOOL_BINDINGS[name]
    if registered["identity"] != expected["identity"] or registered["contracts"] != expected["contracts"]:
        raise ValueError("selected leaf native tool is not the stock declaration")
    implementation = resolve_registered_tool(service.owner, service.kernel, service.repository,
        execution, name, identity=registered["identity"], contracts=registered["contracts"])
    if implementation is not impl:
        raise ValueError("selected leaf native tool is not the stock implementation")
    return implementation

def selected_tools(service, execution, context, catalog, tools):
    """Only the proven selected branch, default parent and legacy leaf untouched."""
    bindings = service._managed_tool_bindings(context)
    result = []
    for tool in tools:
        name = tool["name"]
        if name not in catalog.tool_names:
            continue
        if name in bindings:
            if _managed(service, context, name) is not None:
                result.append(tool)
        elif name in {"read_file", "search_text"}:
            try:
                _native(service, execution, name)
            except ValueError:
                continue
            result.append(tool)
    return tuple(result)

def navigation(service, execution, context, loop, selected):
    """Exact already selected Located input/settled workspace/live extension metadata."""
    from cpn.rpnh.workspace_settlement import _workspace_resource_state
    originals = {item.resource_ref: item.port_id for item in execution.operation.inputs}
    remaining = set(selected) - originals.keys()
    if remaining:
        # Existing exact revision map; no file/body scan and no workspace materialization.
        paths = _workspace_resource_state(service.core, loop.workspace_base_revision_ref)
        for path, ref in paths.items():
            if ref in remaining:
                service._strict_relative_path(path)
                originals[ref] = "workspace_file"
    rows = []
    for ref in selected:
        try:
            label = originals.get(ref)
            if label is None and service.kernel._live_firing_resource_extension_allows(
                    context, context.operation_binding_ref, ref):
                label = "same_firing_extension"
            if label is None:
                raise ValueError("selected ref has no stock locator")
            service.kernel._authorize_resource(
                context, context.operation_binding_ref, ref, metadata_only=True)
            header = service.kernel._firing_header(context, ref)
            # None/unsupported media remains truthful unavailable, not another version.
            if not (header.media_type == "application/json" or
                    str(header.media_type).startswith("text/")):
                raise ValueError("selected ref is not a text input")
            rows.append({"resource_ref": _resource_payload(ref), "state": "selected_locator",
                         "semantic_name": label, "path": service._input_path(ref),
                         "media_type": header.media_type})
        except (ValueError, UnauthorizedResourceDelivery, UnknownResourceVersion):
            rows.append({"resource_ref": _resource_payload(ref), "state": "selected_unavailable",
                         "reason": "no_current_authorized_exact_locator"})
    return tuple(rows)

def _decoded(payload, metadata):
    # Same native read interpretation. Input bytes have already passed original authority.
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("read_file requires registered UTF-8 text") from exc
    schema_less_workspace = (metadata.get("origin_kind") == "workspace_write"
                             and metadata.get("content_schema_ref") is None)
    if not schema_less_workspace:
        if metadata.get("media_type") == "application/json":
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ResourceIntegrityFault("registered JSON read is not valid JSON") from exc
            if isinstance(data, str):
                text = data
        elif not str(metadata.get("media_type", "")).startswith("text/"):
            raise ValueError("read_file requires a registered text resource")
    return text

def _read_page(text, arguments, fact, max_bytes):
    offset = arguments.get("offset_chars", 0)
    end = min(len(text), offset + arguments.get("max_chars", 32768))
    # Binary-search actual canonical JSON length, not UTF-8 slicing or guessed tokens.
    def page(n):
        current = offset+n
        return {**fact, "content": text[offset:current], "offset_chars": offset,
                "next_offset_chars": current if current < len(text) else None,
                "total_chars": len(text)}
    n = max(0, end-offset)
    if len(canonical_json(page(0))) > max_bytes:
        return {"kind": "selected_leaf_result_not_delivered", "reason": "existing_context_byte_bound"}
    low, high = 0, n
    while low < high:
        mid=(low+high+1)//2
        if len(canonical_json(page(mid))) <= max_bytes:
            low=mid
        else:
            high=mid-1
    if n and not low:
        return {"kind": "selected_leaf_result_not_delivered", "reason": "existing_context_byte_bound"}
    return page(low)

def _search_page(payload, arguments, fact, max_bytes):
    from .tool_projection import bounded_agent_text_search_projection
    page = bounded_agent_text_search_projection(payload, arguments)
    # Preserve original match indices, counts and forward cursor. Never false zero.
    matches = page["matches"]
    for n in range(len(matches), -1, -1):
        if matches and not n:
            break
        output = {**page, "matches": matches[:n]}
        if n < len(matches):
            output["next_offset_match"] = page["offset_match"] + n
        output = {**fact, **output}
        if len(canonical_json(output)) <= max_bytes:
            return output
    return {"kind": "selected_leaf_result_not_delivered", "reason": "existing_context_byte_bound"}

def bounded_history_notice(message, max_bytes):
    """Truthful no-body notice if even original result metadata exceeds page bound."""
    if len(canonical_json(message)) <= max_bytes:
        return message
    return {"kind":"selected_leaf_result_not_delivered",
            "reason":"existing_context_byte_bound"}


@dataclass(frozen=True)
class LeafManagedMember:
    """Exact private Owner capability, not an ordinary parent action or model argument."""
    call: object
    scope: object


@dataclass
class PendingLeafManagedBatch:
    """Owner's paused generator; only the outer original service runs work/waits."""
    owner: object
    settlement_scope: tuple
    members: tuple
    continuation: object
    admitted: dict = field(default_factory=dict)
    finished: set = field(default_factory=set)
    actual_results: dict = field(default_factory=dict)
    consumed: bool = False


@dataclass(frozen=True)
class LeafInterrupted:
    """Real owner interruption; translate only on the outer worker side."""


def managed_member(service, context, prepared, tool_call, validation):
    """Derive from this exact canonical raw member and original binding only."""
    from cpn.plugins.managed_tools import _LeafManagedScope
    from cpn.plugins.managed_scheduler import ManagedToolCall
    if validation.tool_name not in prepared.request.allowed_tool_names:
        raise ResourceIntegrityFault("selected leaf member outside its exact catalog")
    managed = _managed(service, context, validation.tool_name)
    if managed is None:
        return None
    _host, decl = managed
    scope = _LeafManagedScope(prepared.request.parent_action_ref,
        prepared.request.child_session_id, prepared.attempt.invocation_ref,
        prepared.attempt.attempt_ref, prepared.leaf_turn_sequence,
        tool_call.tool_call_ordinal, tool_call.tool_call_id)
    return LeafManagedMember(ManagedToolCall(tool_call.tool_call_ordinal,
        validation.tool_name, scope.worker_id(), validation.arguments,
        decl.registration_key), scope)


def _live_pending(service, pending, call=None):
    """Same trusted single Owner, actual paused turn and exact original member."""
    if (type(pending) is not PendingLeafManagedBatch or pending.owner is not service
            or pending.consumed):
        raise ResourceIntegrityFault("selected leaf continuation crossed its Owner")
    execution, loop, turn, action, prepared, response_bytes, prior_leaf_steps, key = pending.settlement_scope
    execution = service._execution(execution, loop)
    service._current(loop)
    if (turn != service.hydrate_current_agent_turn_v1(loop)
            or action not in service.prepare_agent_turn_actions_v1(loop, turn)
            or prepared.prepared_context.loop != loop):
        raise ResourceIntegrityFault("selected leaf continuation crossed its original turn")
    if call is None:
        return execution, loop
    members = tuple(m for m in pending.members if m.call == call)
    if len(members) != 1:
        raise ResourceIntegrityFault("selected leaf scheduler crossed exact raw member")
    member = members[0]
    context = service._context(loop)
    managed = _managed(service, context, call.name)
    if managed is None or managed[1].registration_key != call.registration_key:
        raise ResourceIntegrityFault("selected leaf current managed registration changed")
    host, declaration = managed
    policy = service._managed_scheduler_scope(execution, loop)
    if policy is not None:
        policy.validate_declaration(declaration)
    return execution, member, host


def prepare_managed_member(service, pending, call):
    """Owner admission only; never starts a physical worker or waits on Future."""
    execution, member, host = _live_pending(service, pending, call)
    if call.call_id in pending.admitted:
        raise ResourceIntegrityFault("selected leaf scheduler repeated a member admission")
    # The original HOST service retains authorization, started receipt and
    # durable exact replay/conflict rules under this private leaf scope.
    from cpn.plugins.managed_tools import ManagedPluginInvocationReconciliationRequired
    try:
        admitted = host._prepare_leaf_member(call.name, execution=execution,
            arguments=call.arguments, registration_key=call.registration_key, leaf_scope=member.scope)
    except Exception as exc:
        pending.actual_results[call.call_id] = (None, exc)
        raise
    except BaseException as exc:
        # Do not let an abnormal Owner callback signal strand its Future.
        # Admission state is not established; original scheduler must stop.
        fault = ManagedPluginInvocationReconciliationRequired("selected leaf Owner admission observation lost")
        pending.actual_results[call.call_id] = (None, fault)
        raise fault from exc
    pending.admitted[call.call_id] = admitted
    return admitted


def finish_managed_member(service, pending, call, admitted, completion):
    """Owner observation/terminal receipt only; physical work is outside."""
    _execution, member, host = _live_pending(service, pending, call)
    if pending.admitted.get(call.call_id) is not admitted or call.call_id in pending.finished:
        raise ResourceIntegrityFault("selected leaf completion crossed its actual admission")
    material = json.loads(admitted.receipt_material)
    from cpn.plugins.api import json_copy
    if (material["call_id"] != call.call_id or material["registration"]["key"] != call.registration_key
            or material["arguments"] != json_copy(call.arguments)
            or material.get("leaf_scope") != member.scope.document()):
        raise ResourceIntegrityFault("selected leaf completion differs from scoped receipt material")
    pending.finished.add(call.call_id)
    from cpn.plugins.managed_tools import ManagedPluginInvocationReconciliationRequired
    try:
        result = host.finish(admitted, completion)
    except Exception as exc:
        pending.actual_results[call.call_id] = (None, exc)
        raise
    except BaseException as exc:
        fault = ManagedPluginInvocationReconciliationRequired("selected leaf Owner terminal observation lost")
        pending.actual_results[call.call_id] = (None, fault)
        raise fault from exc
    pending.actual_results[call.call_id] = (result, None)
    return result


def validate_observed_batch(pending, batch):
    """Validate original actual callback outcomes; never wait inside Owner."""
    from cpn.plugins.managed_tools import ManagedInvocationObservation, PreparedManagedInvocation
    for item in batch.outcomes:
        if item.call_id in pending.actual_results:
            result, error = pending.actual_results[item.call_id]
            if result != item.result or error is not item.error or item.not_started:
                raise ResourceIntegrityFault("selected leaf scheduler returned changed actual Owner observation")
        elif item.call_id in pending.admitted:
            admitted = pending.admitted[item.call_id]
            if isinstance(admitted, ManagedInvocationObservation):
                # Original scheduler or outer caller observed a real existing
                # Future. It must be terminal, never block in this callback.
                if not admitted.future.done():
                    raise ResourceIntegrityFault("selected leaf existing observation still pending")
            elif isinstance(admitted, PreparedManagedInvocation) and not batch.reconciliation_required:
                raise ResourceIntegrityFault("selected leaf claim lacks actual Owner terminal observation")
        elif not item.not_started and not batch.reconciliation_required:
            # Pre-admission current authority checks can reject without a
            # claim; they may not report a successful result.
            if item.error is None or item.result is not None:
                raise ResourceIntegrityFault("selected leaf result lacks an original Owner admission")


def blocked_batch(service, execution, loop, prepared, members, batch):
    """Owner returns the original provisional block, never raises BaseException here."""
    from cpn.plugins.managed_tools import ManagedPluginInvocationReconciliationRequired
    unknown = next((o for o in batch.outcomes if isinstance(o.error, ManagedPluginInvocationReconciliationRequired)), None)
    if unknown is None and not batch.reconciliation_required:
        return None
    member = next((m for m in members if unknown is not None and m.call.call_id == unknown.call_id), members[0])
    evidence = getattr(unknown.error, "evidence", None) if unknown is not None else None
    receipt = evidence.get("terminal_receipt_ref") if isinstance(evidence, Mapping) else None
    exact = _resource_from_payload(receipt).as_version_ref() if receipt is not None else prepared.attempt.attempt_ref
    return service.register_operation_execution_block(
        execution, block_kind="submission_reconciliation",
        operation_or_tool_identity=member.call.registration_key,
        error_code="managed_outcome_reconciliation_required",
        error_message=canonical_json({"leaf_scope":member.scope.document(),
            "actual_unknown_receipt":receipt}).decode("utf-8"),
        boundary="managed_native_plugin", consecutive_count=1,
        exact_error_ref=exact, retry_not_before_utc=None)


def render_managed_member(member, outcome, limit):
    """Only the actual original scheduler/Owner result becomes child history."""
    from cpn.plugins.managed_tools import ManagedPluginInvocationConflict, ManagedPluginInvocationFailed
    from cpn.plugins.api import PluginError
    if (outcome.ordinal != member.call.ordinal or outcome.call_id != member.call.call_id):
        raise ResourceIntegrityFault("selected leaf result crossed raw member identity")
    scope = member.scope
    if outcome.error is not None:
        exc = outcome.error
        if isinstance(exc, ManagedPluginInvocationConflict):
            raise exc
        if isinstance(exc, ManagedPluginInvocationFailed) and isinstance(exc.evidence, Mapping):
            fact = {k:v for k,v in exc.evidence.items() if k != "output"}
            fact.update(kind="selected_leaf_managed_result/v1", scope=scope.document())
            return "rejected", fact, fact
        if isinstance(exc, (PluginError, ValueError)) or outcome.not_started:
            fact = {"kind":"selected_leaf_managed_unavailable/v1",
                    "scope":scope.document(), "outcome":"no_new_dispatch" if outcome.not_started else "failed_without_terminal_evidence"}
            return "rejected", fact, fact
        # Hard framework/authority failures are not ordinary successful tools.
        if isinstance(exc, Exception):
            raise exc
        raise ResourceIntegrityFault("selected leaf managed worker raised a non-Exception signal")
    result = outcome.result
    if not isinstance(result, Mapping) or result.get("call_id") != member.call.call_id:
        raise ResourceIntegrityFault("selected leaf returned no exact managed result")
    fact = {k:v for k,v in result.items() if k != "output"}
    fact.update(kind="selected_leaf_managed_result/v1", scope=scope.document())
    message = {**fact, "output":result["output"], "delivery":"full"}
    if len(canonical_json(message)) > limit:
        fact["delivery"] = "returned_but_not_delivered_full"
        message = dict(fact)
    else:
        fact["delivery"] = "full"
    return "applied", fact, message


def execute_member(service, execution, context, loop, prepared, tool_call, validation,
                   key, limit, navigation_rows):
    """Owner-only selected native exact read; managed members suspend elsewhere."""
    name, args = validation.tool_name, validation.arguments
    if name not in prepared.request.allowed_tool_names:
        raise ResourceIntegrityFault("selected leaf member outside its exact catalog")
    if getattr(service, "ordered_effect_interruption_requested", lambda: False)():
        result = {"kind": "delegated_tool_error/v1", "code": "owner_interrupted_before_dispatch"}
        return "rejected", result, result
    if name not in {"read_file", "search_text"}:
        raise ValueError("selected leaf capability unavailable; use the authorized parent")
    _native(service, execution, name)
    paths = [r for r in navigation_rows if r.get("state") == "selected_locator"
             and r.get("path") == args["path"]]
    if len(paths) != 1:
        raise ValueError("selected leaf path must be an exact authorized selected input")
    ref = _resource_from_payload(paths[0]["resource_ref"])
    if ref not in prepared.request.readable_resource_refs or ref not in prepared.request.discoverable_resource_refs:
        raise ResourceIntegrityFault("selected leaf locator crossed its original selected refs")
    try:
        service.kernel._authorize_resource(
            context, context.operation_binding_ref, ref, metadata_only=False)
        qualified = service.kernel._firing_prepared(context, ref)
        # Validate the exact native read interpretation before creating delivery receipt.
        original = service.kernel._read_firing_registered(context, ref, prepared=qualified)
        if name == "read_file":
            _decoded(original, qualified.metadata)
        else:
            original.decode("utf-8")
        terminal, _, delivered = service._deliver(context, ref, "tool_result", key)
    except (UnauthorizedResourceDelivery, UnknownResourceVersion, UnicodeDecodeError):
        raise ValueError("selected leaf exact material is unavailable")
    delivery = service.mechanical_lifecycle.acknowledged_delivery_ref(terminal)
    fact = {"kind": "registered_file_read/v1" if name == "read_file" else "registered_text_search/v1",
            "path": args["path"], "resource_ref": _resource_payload(ref),
            "use_receipt_ref": _ref_payload(delivery)}
    if name == "read_file":
        result = _read_page(_decoded(delivered, qualified.metadata), args, fact, limit)
        fact.update({k:v for k,v in result.items() if k in {
            "offset_chars", "next_offset_chars", "total_chars"}})
    else:
        result = _search_page(delivered, args, fact, limit)
        fact.update({k:v for k,v in result.items() if k in {
            "offset_match", "next_offset_match", "total_matches"}})
    fact["delivery"] = ("bounded_page" if result.get("kind") == fact["kind"]
                        else "selected_not_delivered")
    return "applied", fact, result
