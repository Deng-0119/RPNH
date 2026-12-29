"""Agent action observation, validation, execution, and settlement planning."""

from __future__ import annotations

from .managed_identity import managed_identity_fields

from collections.abc import Mapping
from copy import deepcopy
from contextlib import nullcontext
from dataclasses import dataclass, replace
import json
import mimetypes
import os
from pathlib import Path, PurePosixPath
import stat

from cpn.rpnh.firing_content_contract import FiringContentContractError
from cpn.rpnh.executable_net import load_compiled_net
from cpn.rpnh.llm_contracts import LLMCallAttempt, LLMInputTarget
from cpn.rpnh.response_protocol import (
    PublishedLLMResponse, canonicalize_llm_response_payload,
    observe_registered_llm_response,
)
from cpn.rpnh.registry.errors import (
    ResourceIntegrityFault, ResourcePayloadSchemaViolation,
    StaleAuthorityHead, UnauthorizedResourceDelivery,
)
from cpn.rpnh.registry.firing_authority import canonical_invocation
from cpn.rpnh.registry.identities import TypedId, new_id
from cpn.rpnh.registry.invocations import InvocationLifecycle
from cpn.rpnh.registry.agent_resource_broker import (
    AgentLoopResourceRequest, prepare_agent_resource_request,
    stage_resumed_agent_resource_lifecycle,
)
from cpn.rpnh.registry.models import VersionRef
from cpn.rpnh.registry.operation_execution import verify_operation_execution
from cpn.rpnh.registry.publication import (
    _append_direct_resource_version_publication, _direct_resource_metadata,
    _provider_request_resource_metadata, _ref_payload, _registry_type_catalog_ref,
    _resource_from_payload, _stable_id, _version_from_payload,
)
from cpn.rpnh.registry.resource_service import _resource_payload
from cpn.rpnh.registry.resource_verification import verify_resource
from cpn.rpnh.registry.resources import (
    AcknowledgeResourceDelivery, AddressBindingIntent,
    AgentLoopResourceGrantAuthority, AgentLoopResourceLifecycleAuthority,
    AuthorizeResourceRelease, PetriOutputOrigin, PrepareResourceDelivery,
    PublishResource, ResourceAddress, ResourceVersionRef,
    UnbindResourceAddress, WorkspaceWriteOrigin,
)
from cpn.rpnh.registry.schema_catalog import TypeDefinition, canonical_json

from .compact import build_replacement_history, reduce_tool_messages, should_compact
from .request_envelope_materialization import materialize_agent_request_envelope
from .models import (
    AgentActionRecord, AgentLoopSnapshot, AgentLoopState, AgentTurnRecord,
    LocatedAgentInput,
)
from .service import (
    AgentLengthInterruptionRecord, AgentLoopRegistryPort,
    CompletedAgentContextCompaction, PreparedAgentContextCompaction,
    ParentOwnedDelegatedSubtaskLengthReplay, ParentOwnedDelegatedSubtaskRequest,
    ParentOwnedDelegatedSubtaskResult, ParentOwnedDelegatedSubtaskToolStep,
    PreparedAgentLLMTurn, PreparedAgentTurnContext,
    PreparedParentOwnedDelegatedSubtaskCall, StartAgentLoopCommand,
    _PreparedParentOwnedDelegatedSubtaskContext,
)
from .delegated_history import compact_delegated_subtask_history_after_length
from .tool_catalog import (
    TOOL_ARGUMENT_SCHEMAS, AgentToolCatalog, build_agent_tool_catalog,
    derive_atomic_subtask_tools, parse_agent_tool_catalog,
)
from .tool_validation import (
    AgentToolSyntaxError, ValidatedAgentToolAction,
    validate_agent_tool_observation,
)
from .tool_projection import (
    bounded_agent_action_output_projection, bounded_agent_text_search_projection,
)
from cpn.components.tool_executors import (
    ExecutionEnvironmentIdentity, NumericalToolProfile,
    query_execution_environment_resources,
)


class OptionalAgentCapabilityUnavailable(ResourceIntegrityFault):
    """Typed framework block, not a fabricated successful capability result."""


@dataclass(slots=True)
class _NativeReadProjection:
    """Only the successful locator projection of one owner settlement frame."""

    service: object
    execution: object
    loop: AgentLoopSnapshot
    turn: AgentTurnRecord
    context: object
    located: tuple[LocatedAgentInput, ...] | None = None
    enabled: bool = True

    def matches(self, service, execution, loop, turn):
        return (self.enabled and self.service is service
                and self.execution is execution and self.loop is loop
                and self.turn is turn)

    def clear(self):
        self.located = None

    def disable(self):
        self.clear()
        self.enabled = False

    def project(self, service, execution, loop, context):
        # The selected tool has already performed its own original current
        # invocation read. Only reuse the immutable projection of that scope.
        if (not self.enabled or self.service is not service
                or self.execution is not execution or self.loop is not loop
                or self.context != context):
            self.disable()
            return service._project_workspace(execution, loop)
        if self.located is None:
            self.located = service._project_workspace(execution, loop)
        return self.located


def _read_file(*, service, execution, loop, turn, arguments, idempotency_key,
               _native_read_projection=None):
    if type(_native_read_projection) is _NativeReadProjection:
        if _native_read_projection.matches(service, execution, loop, turn):
            return service._read_input(
                execution, loop, arguments, idempotency_key,
                _native_read_projection=_native_read_projection)
        _native_read_projection.disable()
    return service._read_input(execution, loop, arguments, idempotency_key)

def _write_file(*, service, execution, loop, turn, arguments, idempotency_key):
    return service._write_product(execution, loop, arguments, idempotency_key)

def _submit_candidate(*, service, execution, loop, turn, arguments, idempotency_key):
    from cpn.rpnh.firing_content_contract import (
        get_firing_content_check, preflight_candidate, seal_candidate,
    )
    _, compiled, operation = service._declared(service._context(loop))
    marker = operation.declaration.config.get("firing_content_contract")
    if marker is None:
        raise ValueError("submit_candidate requires a bound firing content contract")
    outcome = arguments.get("outcome_id")
    if outcome is None and len(marker["success_outcomes"]) == 1:
        outcome, = marker["success_outcomes"]
    if outcome not in marker["success_outcomes"]:
        raise ValueError("submit_candidate requires one exact bound success outcome_id")
    products = {}
    for index, item in enumerate(arguments["products"]):
        name = item["output_port_id"]
        if name in products:
            raise ValueError(f"$arguments['products'][{index}]: duplicate output_port_id")
        products[name] = canonical_json(item["content"])
    preflight_candidate(service.core, execution, products=products,
                        selected_outcome_id=outcome)
    authority = seal_candidate(service.core, execution, products=products,
                               selected_outcome_id=outcome,
                               idempotency_key=idempotency_key)
    check_ref, _snapshot = get_firing_content_check(service.core, execution)
    names = {port.port_id: port.name for port in compiled.ports}
    accepted = [{"output_port_id": names[item.port_id],
                 "resource_ref": _resource_payload(item.resource_ref)}
                for item in authority.outputs]
    refs = tuple(item.resource_ref.as_version_ref() for item in authority.outputs)
    return (*refs, check_ref.as_version_ref()), {
        "kind": "content_candidate_accepted/v1", "products": accepted,
        "check_ref": _ref_payload(check_ref.as_version_ref())}


def _workspace(*, service, execution, loop, turn, arguments, idempotency_key):
    return service._run_workspace(execution, loop, arguments, idempotency_key)

def _query_environment_resources(
        *, service, execution, loop, turn, arguments, idempotency_key):
    return service._query_environment_resources(
        execution, loop, arguments, idempotency_key)

def _search_text(
        *, service, execution, loop, turn, arguments, idempotency_key,
        _native_read_projection=None):
    if type(_native_read_projection) is _NativeReadProjection:
        if _native_read_projection.matches(service, execution, loop, turn):
            return service._search_text(
                execution, loop, arguments, idempotency_key,
                _native_read_projection=_native_read_projection)
        _native_read_projection.disable()
    return service._search_text(
        execution, loop, arguments, idempotency_key)

def _read_action_output(
        *, service, execution, loop, turn, arguments, idempotency_key):
    return service._read_action_output(
        execution, loop, turn, arguments, idempotency_key)


def _read_managed_output(
        *, service, execution, loop, turn, arguments, idempotency_key):
    return service._read_managed_output(
        execution, loop, turn, arguments, idempotency_key)


def _read_tool_program_output(
        *, service, execution, loop, turn, arguments, idempotency_key):
    return service._read_tool_program_output(execution, loop, turn, arguments, idempotency_key)


def _run_tool_program(**_kwargs):
    raise ValueError("tool programs require owner preparation and the isolated HOST executor")

def _query_registry_resources(
        *, service, execution, loop, turn, arguments, idempotency_key):
    return service._query_registry_resources(
        execution, loop, arguments, idempotency_key)

def _delegate_leaf(**_kwargs):
    raise ResourceIntegrityFault(
        "delegate_leaf must be resolved by the parent-owned local lifecycle")

def _request_resource(**_kwargs):
    raise ResourceIntegrityFault(
        "request_resource must be resolved by the Registry resource lifecycle")

def _complete_interaction(*, service, execution, loop, turn, arguments, idempotency_key):
    if not loop.written_resource_refs:
        raise ValueError("complete_interaction requires a registered semantic product")
    artifacts = tuple(verify_resource(service.core, service.kernel, execution.operation.canonical, ref)
                      for ref in loop.written_resource_refs)
    outcome_ids = {
        value
        for artifact in artifacts
        for descriptor in artifact.header.descriptor_labels
        if descriptor.name == "output_outcome_id"
        for value in descriptor.values
    }
    if len(outcome_ids) != 1:
        raise ValueError(
            "complete_interaction requires one exact semantic outcome")
    selected_outcome_id, = outcome_ids
    if not isinstance(selected_outcome_id, str):
        raise ValueError("semantic outcome descriptor is not text")
    # Validate the actual declared bundle before accepting completion; the
    # dispatcher, not this tool, subsequently registers operation outputs.
    from cpn.rpnh.registry.operations import register_operation_outputs
    register_operation_outputs(service.repository, execution, artifacts,
                               idempotency_key=idempotency_key + ":validate-bundle",
                               selected_outcome_id=selected_outcome_id)
    return (), {
                "kind": "interaction_completion/v1", "completed": True,
                "selected_outcome_id": selected_outcome_id,
                "written_resource_refs": [_resource_payload(ref) for ref in loop.written_resource_refs]}

_SYNC_WORKSPACE_SCHEMA = deepcopy(TOOL_ARGUMENT_SCHEMAS["workspace"])
_SYNC_WORKSPACE_SCHEMA["properties"]["execution_mode"]["enum"] = ["sync"]
OPTIONAL_TOOL_BINDINGS = {
    name: (implementation, {
        "identity": {"implementation_id": "components.agent_loop.optional_execution." + name,
                     "revision": "v1"},
        "contracts": {"binding_protocol": "optional_agent_tool/v1",
                      "description": description, "arguments": schema},
    })
    for name, implementation, description, schema in (
        ("read_file", _read_file, "Read an exact registered input path; returns a bounded decoded view.",
         TOOL_ARGUMENT_SCHEMAS["read_file"]),
        ("write_file", _write_file,
         "Register one workspace file and its exact semantic Petri output. Use content or one exact visible source_resource_ref. With source_resource_ref only, optional json_replacements applies ordered {pointer,value} replacements to existing RFC 6901 JSON targets (~0 for ~, ~1 for /, empty pointer for root). A JSON-string source containing JSON is decoded once more. Publish the complete edited document without mutating the source; no add/remove operations or code execution. Omit json_replacements for the unchanged whole-resource copy. For a text output, content is direct text; for a structured output, content is one JSON document. output_port_id is the declared symbolic output port; outcome_id is required when the operation declares multiple semantic outcomes.",
        TOOL_ARGUMENT_SCHEMAS["write_file"]),
        ("submit_candidate", _submit_candidate,
         "Submit the complete JSON object product bundle for the bound firing content contract. Use exact declared symbolic output_port_id values and optional outcome_id. Correct rejected candidates before any semantic output is sealed; after acceptance call complete_interaction last.",
         TOOL_ARGUMENT_SCHEMAS["submit_candidate"]),
        ("workspace", _workspace,
         "Run one bounded, network-disabled shell script in this firing's persistent private workspace. Regular files created or changed by the command are versioned in Registry and projected to later agents after this firing settles.",
         _SYNC_WORKSPACE_SCHEMA),
        ("query_environment_resources", _query_environment_resources,
         "Query the immutable package inventory captured for this execution environment.",
         TOOL_ARGUMENT_SCHEMAS["query_environment_resources"]),
        ("search_text", _search_text,
         "Search one exact registered UTF-8 input using bounded literal-match pages.",
         TOOL_ARGUMENT_SCHEMAS["search_text"]),
        ("read_action_output", _read_action_output,
         "Read a bounded stdout or stderr page from an earlier workspace action in this firing.",
         TOOL_ARGUMENT_SCHEMAS["read_action_output"]),
        ("read_managed_output", _read_managed_output,
         "Read one exact returned managed result from this loop without executing it again.",
         TOOL_ARGUMENT_SCHEMAS["read_managed_output"]),
        ("read_tool_program_output", _read_tool_program_output,
         "Read a returned registered tool program result without executing its children.",
         TOOL_ARGUMENT_SCHEMAS["read_tool_program_output"]),
        ("run_tool_program", _run_tool_program,
         "Prepare a selected isolated tool program; its execution runs outside the owner.",
         TOOL_ARGUMENT_SCHEMAS["run_tool_program"]),
        ("query_registry_resources", _query_registry_resources,
         "Search body-free metadata for workspace resources visible to this firing.",
         TOOL_ARGUMENT_SCHEMAS["query_registry_resources"]),
        ("request_resource", _request_resource,
         "Request same-firing read or edit access to one exact Registry resource.",
         TOOL_ARGUMENT_SCHEMAS["request_resource"]),
        ("delegate_leaf", _delegate_leaf,
         "Run one depth-one parent-owned subtask with a nonrecursive tool catalog.",
         TOOL_ARGUMENT_SCHEMAS["delegate_leaf"]),
        ("complete_interaction", _complete_interaction,
         "Complete after the permitted submission tool registers the declared output bundle. Must be the final tool call.",
         TOOL_ARGUMENT_SCHEMAS["complete_interaction"]),
    )
}

EXECUTION_PROVENANCE_SCHEMA = "component/optional_agent_execution_provenance/v1"
EXECUTION_PROVENANCE_DOCUMENT = {
    "$id": EXECUTION_PROVENANCE_SCHEMA, "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object", "additionalProperties": False,
    "properties": {"schema_version": {"const": "optional_agent_execution_provenance/v1"},
        "model": {"type": "string", "minLength": 1}, "backend": {"type": "string", "minLength": 1},
        "timeout_seconds": {"type": "integer", "minimum": 1}, "selection": {"type": "object"},
        "transport_kind": {"type": "string", "minLength": 1},
        "response_protocol": {"type": "string", "minLength": 1}},
    "required": ["schema_version", "model", "backend", "timeout_seconds", "selection",
                 "transport_kind", "response_protocol"],
}


@dataclass(frozen=True)
class PendingManagedAction:
    """An owner-only settlement awaiting one action or its exact read group.

    The gateway advances the iterator; workers only schedule the immutable
    call or group. The owner frame retains staged builtin results until the
    original single batch commit. The first call preserves the old contract.
    """

    call: object
    continuation: object
    scope: tuple
    group: tuple = ()


@dataclass(frozen=True)
class _OrderedExternalRequest:
    """Private owner frame request for exactly the current unresolved action."""
    kind: str
    ordinal: int
    prepared: object


@dataclass
class PendingOrderedExternalAction:
    request: _OrderedExternalRequest
    continuation: object
    scope: tuple
    consumed: bool = False


@dataclass(frozen=True)
class OrderedExternalActionOutcome:
    pending: PendingOrderedExternalAction
    disposition: str
    value: object = None


def _native_read_projection_for(service, execution, loop, turn, actions,
                                catalog, managed_bindings):
    """Eligibility is local, never an authorization or early tool dispatch."""
    if len(actions) < 2:
        return None
    names = set()
    for item in actions:
        validation, call = item.validation, item.tool_call
        if (type(validation) is not ValidatedAgentToolAction
                or call.action_identity_kind != "tool_call_id"
                or validation.tool_call_id != call.tool_call_id
                or validation.tool_name != call.tool_name
                or validation.tool_name not in {"read_file", "search_text"}
                or validation.tool_name not in catalog.tool_names
                or validation.tool_name in managed_bindings):
            return None
        names.add(validation.tool_name)
    from cpn.components.execution_services import ExecutionServices
    from cpn.rpnh.registration import Registration
    from .optional_execution import OptionalAgentLoopRegistryService
    from .workspace import WorkspaceExecutionMixin

    if (type(service) is not OptionalAgentLoopRegistryService
            or type(getattr(service.invoke_tool, "__self__", None))
            is not ExecutionServices
            or getattr(service.invoke_tool, "__func__", None)
            is not ExecutionServices._invoke_registered_tool
            or getattr(service._read_input, "__func__", None)
            is not WorkspaceExecutionMixin._read_input
            or getattr(service._search_text, "__func__", None)
            is not WorkspaceExecutionMixin._search_text
            or getattr(service._project_workspace, "__func__", None)
            is not WorkspaceExecutionMixin._project_workspace):
        return None
    registration = service.owner.registration
    if (type(registration) is not Registration
            or getattr(registration.resolve, "__func__", None)
            is not Registration.resolve
            or getattr(registration.declaration, "__func__", None)
            is not Registration.declaration):
        return None
    try:
        for name in names:
            implementation, expected = OPTIONAL_TOOL_BINDINGS[name]
            registered = registration.declaration("tool", name)
            if (registration.resolve("tool", name) is not implementation
                    or registered["identity"] != expected["identity"]
                    or registered["contracts"] != expected["contracts"]):
                return None
    except Exception:
        # Candidate selection must not move an original future ordinal error
        # earlier. The unchanged ordinal dispatch remains the authority.
        return None
    return _NativeReadProjection(
        service, execution, loop, turn, execution.operation.canonical.context)


class ActionExecutionMixin:
    def prepare_agent_turn_actions_v1(self, loop, turn, *, timing_origin_ns=None):
        self._current(loop)
        return self.mechanical_lifecycle.prepare_turn_actions(
            loop, turn,
            read_response=lambda ref: self.kernel._read_firing_registered(
                self._context(loop), ref),
            tool_argument_schemas=(
                parse_agent_tool_catalog(
                    self._static(
                        self._context(loop),
                        "optional_agent_tool_catalog")[2]
                ).argument_schemas),
            timing_origin_ns=timing_origin_ns)

    def settle_agent_turn_actions_v1(self, loop, turn, actions, *, permitted_tool_names, idempotency_key,
                                    execution=None, timing_evidence=None, delegated_subtask_results=None,
                                    external_tool_results=None, managed_tool_outcomes=None,
                                    tool_program_results=None, managed_turn_continuation=None,
                                    ordered_external_actions=False, ordered_external_outcome=None):
        scope = (loop, turn, idempotency_key, execution)
        if ordered_external_actions:
            from .optional_execution import OptionalAgentLoopRegistryService
            if (type(self) is not OptionalAgentLoopRegistryService
                    or not callable(getattr(self, "ordered_effect_interruption_requested", None))):
                raise ResourceIntegrityFault("ordered external settlement requires the stock owner service")
            scope += (tuple((item.tool_call, item.validation) for item in actions),
                      permitted_tool_names)
        pending = managed_turn_continuation
        if ordered_external_outcome is not None:
            self._execution(execution, loop)
            outcome = ordered_external_outcome
            if (not ordered_external_actions or pending is not None
                    or type(outcome) is not OrderedExternalActionOutcome
                    or type(outcome.pending) is not PendingOrderedExternalAction
                    or outcome.pending.scope != scope or outcome.pending.consumed):
                raise ResourceIntegrityFault("external continuation crossed its exact owner turn")
            pending = outcome.pending
            request = pending.request
            if (request.ordinal < 0 or request.ordinal >= len(actions)
                    or request.prepared != actions[request.ordinal]
                    or outcome.disposition not in {"returned", "not_started", "interrupted"}
                    or (outcome.disposition == "not_started" and outcome.value is not None)
                    or (outcome.disposition == "interrupted" and request.kind == "delegate"
                        and outcome.value is not None)
                    or (outcome.disposition != "returned"
                        and not self.ordered_effect_interruption_requested())):
                raise ResourceIntegrityFault("external continuation differs from its original action")
            pending.consumed = True
            iterator = pending.continuation
        elif pending is not None:
            self._execution(execution, loop)
            if not isinstance(pending, PendingManagedAction) or pending.scope != scope:
                raise ResourceIntegrityFault("managed continuation crossed its exact turn")
            iterator = pending.continuation
            if pending.group:
                supplied = managed_tool_outcomes or {}
                group = pending.group
                if (group[0] != pending.call
                        or set(supplied) != {call.ordinal for call in group}
                        or any(supplied[call.ordinal].ordinal != call.ordinal
                               or supplied[call.ordinal].call_id != call.call_id
                               for call in group)):
                    raise ResourceIntegrityFault(
                        "managed continuation lacks its exact group outcomes")
                outcome = tuple(supplied[call.ordinal] for call in group)
            else:
                outcome = (managed_tool_outcomes or {}).get(pending.call.ordinal)
                if outcome is None or outcome.call_id != pending.call.call_id:
                    raise ResourceIntegrityFault("managed continuation lacks its exact outcome")
        else:
            iterator = self._settle_agent_turn_actions(
                loop, turn, actions, permitted_tool_names=permitted_tool_names,
                idempotency_key=idempotency_key, execution=execution,
                timing_evidence=timing_evidence,
                delegated_subtask_results=delegated_subtask_results,
                external_tool_results=external_tool_results,
                managed_tool_outcomes=managed_tool_outcomes,
                tool_program_results=tool_program_results,
                ordered_external_actions=ordered_external_actions)
        try:
            call = next(iterator) if pending is None else iterator.send(outcome)
        except StopIteration as completed:
            return completed.value
        if type(call) is _OrderedExternalRequest:
            if not ordered_external_actions:
                raise ResourceIntegrityFault("unexpected external owner continuation")
            return PendingOrderedExternalAction(call, iterator, scope)
        if isinstance(call, tuple):
            return PendingManagedAction(call[0], iterator, scope, group=call)
        return PendingManagedAction(call, iterator, scope)

    def _managed_local_pre_yield(self, managed_service, managed_binding,
                                 validation, managed_tool_outcomes):
        """The original node-local pre-yield contract, with its original error."""
        if managed_service is None:
            raise ResourceIntegrityFault(
                "managed tool lacks its node-scoped invocation service")
        declaration = managed_service.catalog.declaration(validation.tool_name)
        if declaration.registration_key != managed_binding.get("registration_key"):
            raise ResourceIntegrityFault(
                "managed service differs from the persisted node binding")
        from cpn.plugins.api import PluginError
        try:
            validated = managed_service.validate_arguments(
                validation.tool_name, validation.arguments)
            if managed_tool_outcomes is not None:
                self.managed_scheduler_policy.validate_declaration(declaration)
        except PluginError as exc:
            return declaration, None, str(exc)
        return declaration, validated, None

    def _mixed_independent_group(self, first, declaration, actions, catalog,
                                 managed_service, managed_bindings, outcomes):
        """Select only actual adjacent locally admissible managed reads.

        Lookahead uses the immutable stored-turn inputs and the same original
        local validation. It neither prepares nor publishes anything. An
        invalid/unknown prospective item remains for its original ordinal,
        which observes its original rejection or error there.
        """
        policy = self.managed_scheduler_policy
        if not getattr(policy, "mixed_independent_managed_reads", False) or policy.max_in_flight < 2:
            return (), {}
        def eligible(call, actual_declaration):
            access = policy._access(call)
            return (actual_declaration.effect in {"pure", "external_read"}
                    and not access.unknown and not access.writes)
        if not eligible(first, declaration):
            return (), {}
        from cpn.plugins.managed_scheduler import ManagedToolCall
        group = [first]
        validated = {}
        for ordinal in range(first.ordinal + 1, len(actions)):
            if ordinal in outcomes:
                break
            action = actions[ordinal]
            validation = action.validation
            call = action.tool_call
            if (not isinstance(validation, ValidatedAgentToolAction)
                    or call.action_identity_kind != "tool_call_id"
                    or validation.tool_name != call.tool_name
                    or validation.tool_name not in catalog.tool_names
                    or validation.tool_name not in managed_bindings):
                break
            try:
                binding = managed_bindings[call.tool_name]
                if binding.get("effect") not in {"pure", "external_read"}:
                    break
                member = ManagedToolCall(
                    ordinal, validation.tool_name, call.action_identity_key,
                    validation.arguments, binding["registration_key"])
                access = policy._access(member)
                if access.unknown or access.writes:
                    break
                selected, selected_validated, error = self._managed_local_pre_yield(
                    managed_service, binding, validation, outcomes)
                if error is not None or not eligible(member, selected):
                    break
            except Exception:
                # A prospective item does not precede the current original
                # item. Leave its real error and settlement to its own ordinal.
                break
            group.append(member)
            validated[ordinal] = (selected, selected_validated)
        return ((tuple(group), validated) if len(group) > 1 else ((), {}))

    def _settle_agent_turn_actions(self, loop, turn, actions, *, permitted_tool_names, idempotency_key,
                                   execution=None, timing_evidence=None, delegated_subtask_results=None,
                                   external_tool_results=None, managed_tool_outcomes=None,
                                   tool_program_results=None,
                                   ordered_external_actions=False):
        execution = self._execution(execution, loop)
        catalog = self.current_agent_tool_catalog_v1(execution)
        if permitted_tool_names != catalog.tool_names or actions != self.prepare_agent_turn_actions_v1(loop, turn):
            # Timing evidence is deliberately excluded from semantic identity.
            if permitted_tool_names != catalog.tool_names or tuple((item.tool_call, item.validation) for item in actions) != tuple(
                    (item.tool_call, item.validation) for item in self.prepare_agent_turn_actions_v1(loop, turn)):
                raise ResourceIntegrityFault("optional action batch differs from exact registered raw turn")
        delegated_subtask_results = dict(delegated_subtask_results or {})
        tool_program_results = dict(tool_program_results or {})
        program_block = None
        if tool_program_results and (len(actions) != 1 or set(tool_program_results) != {
                actions[0].validation.action_id}):
            raise ResourceIntegrityFault("program result differs from its single original action")
        delegated_action_ids = {
            item.validation.action_id for item in actions
            if isinstance(item.validation, ValidatedAgentToolAction)
            and item.validation.tool_name == "delegate_leaf"}
        if (set(delegated_subtask_results) != (set() if ordered_external_actions else delegated_action_ids)
                or (ordered_external_actions and external_tool_results)):
            raise ResourceIntegrityFault(
                "delegated results differ from the exact parent action batch")
        event, = [
            event for event in self.mechanical_lifecycle.turn_events(loop)
            if event.payload["sequence"] == turn.sequence]
        turn_ref = self.mechanical_lifecycle.turn_ref_from_event(event)
        resource_actions = tuple(
            item for item in actions
            if isinstance(item.validation, ValidatedAgentToolAction)
            and item.validation.tool_name == "request_resource")
        if len(actions) == 1 and len(resource_actions) == 1:
            return self._settle_agent_resource_request(
                execution, loop, turn, resource_actions[0],
                turn_ref=turn_ref, idempotency_key=idempotency_key)
        records = []
        error_documents = []
        delegated_terminal_responses = {}
        current = loop
        managed_bindings = self._managed_tool_bindings(self._context(loop))
        _binding, _compiled, declared_operation = self._declared(
            self._context(loop))
        managed_node_id = declared_operation.declaration.config.get(
            "semantic_node_id")
        managed_services = getattr(self, "managed_plugin_services", {})
        managed_service = managed_services.get(managed_node_id)
        reconciliation_required = None
        prevalidated_group_checks = {}
        native_read_projection = None
        if (not delegated_subtask_results and not external_tool_results
                and not tool_program_results and managed_tool_outcomes is None
                and not ordered_external_actions):
            native_read_projection = _native_read_projection_for(
                self, execution, loop, turn, actions, catalog, managed_bindings)
        for ordinal, prepared in enumerate(actions):
            validation = prepared.validation
            call = prepared.tool_call
            if current.state == AgentLoopState.COMPLETED:
                raise ValueError("complete_interaction must be the final tool call")
            refs, metadata, error_ref = (), None, None
            state = AgentLoopState.ACTION_APPLIED
            error = None
            error_code = "arguments_invalid"
            managed_name = call.tool_name
            managed_binding = managed_bindings.get(managed_name, {})
            managed_action = None
            owner_stop_detail = None
            if (reconciliation_required is not None
                    and (managed_tool_outcomes is None or ordinal not in managed_tool_outcomes)):
                error = (
                    "tool was not dispatched after an external-write outcome "
                    "became uncertain")
            elif (ordered_external_actions
                    and (managed_tool_outcomes is None or ordinal not in managed_tool_outcomes)
                    and self.ordered_effect_interruption_requested()):
                owner_stop_detail = ""
            elif (managed_tool_outcomes is not None
                    and ordinal not in managed_tool_outcomes
                    and getattr(self, "managed_plugin_interruption_requested", lambda: False)()):
                error_code = "permission_denied"
                error = "tool was not dispatched after owner interruption"
            elif isinstance(validation, AgentToolSyntaxError):
                error = validation.detail
            elif validation.tool_name not in catalog.tool_names:
                error = "tool not declared in this optional surface"
            elif validation.tool_name == "request_resource":
                error = "request_resource must be the only tool call in its turn"
            elif validation.tool_name == "run_tool_program":
                from .program_execution import CompletedToolProgram, PROGRAM_TYPE
                result = tool_program_results.get(validation.action_id)
                if result is None:
                    error = "run_tool_program requires one action and an explicit paired HOST program policy"
                elif not isinstance(result, CompletedToolProgram):
                    raise ResourceIntegrityFault("program action lacks its registered completion")
                else:
                    metadata = dict(result.metadata)
                    fact = self._program_fact(
                        _version_from_payload(metadata["program_invocation_ref"]), PROGRAM_TYPE)
                    if (fact["status"] != metadata["status"]
                            or fact["output_resource_ref"] != metadata["output_resource_ref"]
                            or fact["agent_action_ref"] != _ref_payload(
                                self.mechanical_lifecycle.action_ref(validation.action_id, idempotency_key))
                            or fact["source"] != validation.arguments["source"]
                            or fact["arguments"] != validation.arguments["arguments"]
                            or metadata["call_count"] != len(fact["call_refs"])):
                        raise ResourceIntegrityFault("program completion crossed its registered parent material")
                    refs = (_resource_from_payload(fact["output_resource_ref"]).as_version_ref(),)
                    if refs != result.result_refs:
                        raise ResourceIntegrityFault("program completion crossed its exact output resource")
                    program_block = result.block_authority
            elif validation.tool_name == "delegate_leaf":
                if ordered_external_actions:
                    outcome = yield _OrderedExternalRequest("delegate", ordinal, prepared)
                    if outcome.disposition == "not_started":
                        owner_stop_detail = ""
                    elif outcome.disposition == "interrupted":
                        owner_stop_detail = " Delegated input interrupted; no terminal delegated result was established."
                    elif outcome.disposition == "returned":
                        result = outcome.value
                    else:
                        raise ResourceIntegrityFault("unknown delegated completion disposition")
                    if owner_stop_detail is not None:
                        result = None
                else:
                    result = delegated_subtask_results.get(validation.action_id)
                if owner_stop_detail is None and (not isinstance(result, ParentOwnedDelegatedSubtaskResult)
                        or result.parent_invocation_ref != loop.invocation_ref
                        or result.parent_agent_loop_ref != self.mechanical_lifecycle.loop_ref(loop)
                        or result.parent_agent_turn_ref != turn_ref
                        or result.action_id != validation.action_id
                        or result.tool_call_id != call.tool_call_id
                        or result.tool_call_ordinal != call.tool_call_ordinal
                        or result.raw_arguments != call.raw_arguments
                        or result.parent_action_ref
                        != self.mechanical_lifecycle.action_ref(
                            validation.action_id, idempotency_key)):
                    raise ResourceIntegrityFault(
                        "delegated result crossed its exact parent action")
                if owner_stop_detail is None:
                    invocation = self.kernel._exact_object(
                        result.llm_invocation_ref,
                        expected_type="llm_invocation_spec/v1").metadata
                    attempt = self.kernel._exact_object(
                        result.llm_invocation_attempt_ref,
                        expected_type="llm_invocation_attempt/v1").metadata
                    successes = tuple(
                        event for event in
                        self.core.event_store.list_events_by_aggregate(
                            str(result.llm_invocation_attempt_ref.entity_id))
                        if event.event_type == "llm_invocation_succeeded/v1")
                    if (len(successes) != 1
                            or invocation.get("invocation_kind")
                            != "delegated_subtask"
                            or invocation.get("child_session_id")
                            != result.child_session_id
                            or invocation.get("local_sequence")
                            != result.local_sequence
                            or attempt.get("llm_invocation_ref")
                            != _ref_payload(result.llm_invocation_ref)
                            or successes[0].payload.get("llm_invocation_ref")
                            != _ref_payload(result.llm_invocation_ref)
                            or successes[0].payload.get(
                                "llm_invocation_attempt_ref")
                            != _ref_payload(result.llm_invocation_attempt_ref)):
                        raise ResourceIntegrityFault(
                            "delegated result lacks its exact successful call closure")
                    response_ref = _resource_from_payload(
                        successes[0].payload["response_resource_ref"])
                    response_payload = self.kernel._read_firing_registered(
                        self._context(loop), response_ref)
                    observed = observe_registered_llm_response(
                        response_payload, PublishedLLMResponse(
                            response_ref, result.llm_invocation_attempt_ref,
                            result.llm_invocation_ref, loop.model_condition,
                            len(response_payload), "llm_response_envelope/v1"))
                    if (observed.tool_calls
                            or not isinstance(observed.text, str)
                            or not observed.text.strip()):
                        raise ResourceIntegrityFault(
                            "delegated parent result is not concrete terminal text")
                    delegated_terminal_responses[validation.action_id] = (
                        result, response_ref, observed.text)
                    refs = (result.result_resource_ref.as_version_ref(),)
                    metadata = {
                        "kind": "parent_owned_delegated_subtask_result/v1",
                        "result_resource_ref": _resource_payload(
                            result.result_resource_ref),
                        "child_session_id": result.child_session_id,
                        "local_sequence": result.local_sequence,
                        "llm_invocation_ref": _ref_payload(
                            result.llm_invocation_ref),
                        "llm_invocation_attempt_ref": _ref_payload(
                            result.llm_invocation_attempt_ref),
                    }
            elif validation.tool_name == "workspace":
                if ordered_external_actions:
                    outcome = yield _OrderedExternalRequest("workspace", ordinal, prepared)
                    result = outcome.value
                    if outcome.disposition == "not_started":
                        owner_stop_detail = ""
                    elif outcome.disposition == "interrupted":
                        if (not isinstance(result, Mapping)
                                or result.get("status") != "interrupted"
                                or type(result.get("command_started")) is not bool
                                or (result.get("exit_code") is not None
                                    and type(result["exit_code"]) is not int)):
                            raise ResourceIntegrityFault("interrupted worker returned no exact mechanical observation")
                        owner_stop_detail = (" Workspace execution returned status=interrupted, "
                            f"command_started={str(result['command_started']).lower()}, "
                            f"exit_code={result['exit_code'] if result['exit_code'] is not None else 'null'}; "
                            "current private workspace restored to its preceding action boundary.")
                    elif outcome.disposition != "returned":
                        raise ResourceIntegrityFault("unknown workspace completion disposition")
                else:
                    result = (external_tool_results or {}).get(validation.action_id)
                expected_fields = {
                    "status", "exit_code", "stdout", "stderr",
                    "output_truncated", "command_started",
                }
                if owner_stop_detail is None:
                    if (not isinstance(result, Mapping)
                            or set(result) != expected_fields):
                        raise ResourceIntegrityFault(
                            "workspace action lacks its worker execution result")
                    refs, metadata = (), {
                        "kind": "workspace_execution/v1", **dict(result)}
                elif result is not None and set(result) != expected_fields:
                    raise ResourceIntegrityFault("interrupted workspace result differs from its mechanical contract")
            elif validation.tool_name in managed_bindings:
                if ordinal in prevalidated_group_checks:
                    # Same immutable turn and selected owner policy; each real
                    # prepare/finish still applies the original authority and
                    # receipt contract. Reuse only the local successful check.
                    declaration, validated = prevalidated_group_checks.pop(ordinal)
                else:
                    declaration, validated, error = self._managed_local_pre_yield(
                        managed_service, managed_binding, validation,
                        managed_tool_outcomes)
                if (error is None and managed_tool_outcomes is not None
                        and ordinal not in managed_tool_outcomes):
                    from cpn.plugins.managed_scheduler import ManagedToolCall
                    first = ManagedToolCall(
                        ordinal, validation.tool_name, call.action_identity_key,
                        validation.arguments, declaration.registration_key)
                    group, local_validations = (), {}
                    if (call.action_identity_kind == "tool_call_id"
                            and validation.tool_name == call.tool_name):
                        group, local_validations = self._mixed_independent_group(
                            first, declaration, actions, catalog,
                            managed_service, managed_bindings,
                            managed_tool_outcomes)
                    if group:
                        group_outcomes = yield group
                        managed_tool_outcomes.update(
                            (item.ordinal, item) for item in group_outcomes)
                        prevalidated_group_checks.update(local_validations)
                    else:
                        outcome = yield first
                        managed_tool_outcomes[ordinal] = outcome
                if error is None and managed_tool_outcomes is not None:
                    outcome = managed_tool_outcomes.get(ordinal)
                    if outcome is None or outcome.call_id != call.action_identity_key:
                        raise ResourceIntegrityFault("managed batch lacks its exact ordinal outcome")
                if error is None:
                    try:
                        if managed_tool_outcomes is None:
                            result = managed_service.invoke(
                                validation.tool_name, execution=execution,
                                call_id=call.action_identity_key,
                                arguments=validation.arguments,
                                interruption_requested=getattr(
                                    self, "managed_plugin_interruption_requested",
                                    lambda: False))
                        else:
                            outcome = managed_tool_outcomes.get(ordinal)
                            if outcome is None or outcome.call_id != call.action_identity_key:
                                raise ResourceIntegrityFault("managed batch lacks its exact ordinal outcome")
                            from .managed_execution import _selected_owner_member_scope
                            from cpn.plugins.managed_scheduler import ManagedToolOutcome
                            member_scope = _selected_owner_member_scope(
                                loop, turn, ordinal, call.action_identity_key,
                                declaration.registration_key)
                            from cpn.plugins.managed_tools import ManagedPluginInvocationService
                            selected_ordinary = type(managed_service) is ManagedPluginInvocationService
                            marked = (selected_ordinary and outcome.error is not None and
                                managed_service._has_selected_preclaim_source(outcome.error, member_scope))
                            if not selected_ordinary and outcome.not_started:
                                # Preserve the original behavior for a different
                                # caller/service, not a new receipt contract.
                                result = None
                                error_code = "managed_not_dispatched"
                                error = "managed call was not dispatched after batch stop"
                            elif outcome.not_started or marked:
                                if (type(outcome) is not ManagedToolOutcome
                                        or outcome.ordinal != ordinal):
                                    raise ResourceIntegrityFault(
                                        "managed batch lacks its actual selected member outcome")
                                _declared, _plugin, _operation, validated_arguments = validated
                                result, preclaim = managed_service._observe_selected_stopped_or_preclaim_member(
                                    execution, declaration, call.action_identity_key,
                                    validated_arguments, member_scope,
                                    preclaim_error=outcome.error if marked else None)
                                if result is None:
                                    error_code = "managed_not_dispatched"
                                    error = ("managed call was not dispatched for this selected request: "
                                             + preclaim + "; only the actual Owner may resolve the account requirement"
                                             if preclaim is not None else
                                             "managed call was not dispatched after batch stop")
                                elif not isinstance(result, Mapping):
                                    raise ResourceIntegrityFault(
                                        "managed selected observation returned no exact durable result")
                            else:
                                key, receipt_refs = managed_service._refs(
                                    execution, call.action_identity_key)
                                # Original normal aggregate comparison remains
                                # strict; worker return is not publication authority.
                                result = managed_service._existing(
                                    execution, declaration, call.action_identity_key,
                                    validation.arguments, key, receipt_refs)
                                if not isinstance(result, Mapping):
                                    raise ResourceIntegrityFault("managed batch returned no durable result")
                                if outcome.error is not None or result != outcome.result:
                                    raise ResourceIntegrityFault("managed batch differs from its durable receipt")
                        if error is None:
                            managed_action = {
                                "provider_name": declaration.name,
                                "registration_key": declaration.registration_key,
                                "selector": declaration.selector,
                                **managed_identity_fields(declaration.identity),
                                "effect": declaration.effect,
                                "outcome": "returned",
                                "request_admission_receipt_ref": result[
                                    "started_receipt_ref"],
                                "admitted_at_utc": result["admitted_at_utc"],
                                "started_receipt_ref": result[
                                    "started_receipt_ref"],
                                "terminal_receipt_ref": result[
                                    "terminal_receipt_ref"],
                                "model_visible_result_ref": None,
                                "non_delivery_reason": (
                                    "provider_delivery_not_recorded"),
                                "output": result["output"],
                                "error": None,
                                "max_result_bytes": declaration.max_result_bytes,
                            }
                            metadata = {
                                "kind": "managed_native_plugin_result/v1",
                                "output": result["output"],
                                "terminal_receipt_ref": result[
                                    "terminal_receipt_ref"],
                            }
                    except Exception as exc:
                        from cpn.plugins.managed_tools import (
                            ManagedPluginInvocationFailed,
                            ManagedPluginInvocationReconciliationRequired,
                        )
                        if not isinstance(exc, (
                                ManagedPluginInvocationFailed,
                                ManagedPluginInvocationReconciliationRequired)):
                            raise
                        evidence = exc.evidence
                        if not isinstance(evidence, Mapping):
                            raise ResourceIntegrityFault(
                                "managed failure lacks exact durable evidence") from exc
                        outcome = evidence["outcome"]
                        managed_action = {
                            "provider_name": declaration.name,
                            "registration_key": declaration.registration_key,
                            "selector": declaration.selector,
                            **managed_identity_fields(declaration.identity),
                            "effect": declaration.effect,
                            "outcome": outcome,
                            "request_admission_receipt_ref": evidence[
                                "started_receipt_ref"],
                            "admitted_at_utc": evidence["admitted_at_utc"],
                            "started_receipt_ref": evidence[
                                "started_receipt_ref"],
                            "terminal_receipt_ref": evidence[
                                "terminal_receipt_ref"],
                            "model_visible_result_ref": None,
                            "non_delivery_reason": (
                                "outcome_unknown" if outcome == "outcome_unknown"
                                else "managed_call_failed"),
                            "output": None,
                            "error": evidence["error"],
                            "max_result_bytes": declaration.max_result_bytes,
                        }
                        error = str(exc)
                        if isinstance(
                                exc,
                                ManagedPluginInvocationReconciliationRequired):
                            reconciliation_required = (
                                declaration, validation.action_id, exc)
            else:
                registered = self.owner.registration.declaration("tool", validation.tool_name)
                # ``current`` is the in-memory projection of actions already
                # evaluated in this batch.  It is not a committed AgentLoop
                # head, so tools which revalidate their loop authority must
                # receive the exact stored loop.  Only the semantic output
                # tools need the staged written-resource projection.
                tool_loop = (
                    current
                    if validation.tool_name in {
                        "write_file", "submit_candidate", "complete_interaction"}
                    else loop)
                if validation.tool_name == "complete_interaction" and ordinal + 1 < len(actions):
                    # Keep the same HOST authority gate, but never validate or
                    # publish a completion bundle at a nonfinal ordinal.
                    from cpn.components.execution_services import resolve_registered_tool
                    resolve_registered_tool(
                        self.owner, self.kernel, self.repository, execution, validation.tool_name,
                        identity=registered["identity"], contracts=registered["contracts"])
                    error = "complete_interaction must be the final tool call"
                else:
                    try:
                        tool_kwargs = {
                            "service": self, "execution": execution, "loop": tool_loop, "turn": turn,
                            "arguments": validation.arguments, "idempotency_key": f"{idempotency_key}:tool:{ordinal}"}
                        if native_read_projection is not None and native_read_projection.enabled:
                            tool_kwargs["_native_read_projection"] = native_read_projection
                        refs, metadata = self.invoke_tool(execution, validation.tool_name,
                            identity=registered["identity"], contracts=registered["contracts"], kwargs=tool_kwargs)
                        if validation.tool_name == "complete_interaction":
                            state = AgentLoopState.COMPLETED
                    except (ValueError, ResourcePayloadSchemaViolation, FiringContentContractError) as exc:
                        if native_read_projection is not None:
                            native_read_projection.clear()
                        error = str(exc)
                    except BaseException:
                        if native_read_projection is not None:
                            native_read_projection.disable()
                        raise
            if owner_stop_detail is not None:
                record, _action_ref, error_document = (
                    self.mechanical_lifecycle.owner_interrupted_rejection(
                        loop=loop, turn_ref=turn_ref, turn_sequence=turn.sequence,
                        prepared_action=prepared, idempotency_key=idempotency_key))
                if owner_stop_detail:
                    error_document["detail"] += owner_stop_detail
                error_documents.append((record.tool_error_ref, error_document))
                state = record.state
            elif error:
                record, _action_ref, error_document = (
                    self.mechanical_lifecycle.model_correctable_rejection(
                        loop=loop, turn_ref=turn_ref,
                        turn_sequence=turn.sequence,
                        prepared_action=prepared, detail=error,
                        idempotency_key=idempotency_key,
                        error_code=error_code))
                state = record.state
                error_ref = record.tool_error_ref
                if managed_binding:
                    if managed_action is None:
                        if managed_service is None:
                            raise ResourceIntegrityFault(
                                "managed rejection lacks its node-scoped service")
                        declaration = managed_service.catalog.declaration(
                            managed_name)
                        managed_action = {
                            "provider_name": declaration.name,
                            "registration_key": declaration.registration_key,
                            "selector": declaration.selector,
                            **managed_identity_fields(declaration.identity),
                            "effect": declaration.effect,
                            "outcome": "rejected",
                            "request_admission_receipt_ref": None,
                            "admitted_at_utc": None,
                            "started_receipt_ref": None,
                            "terminal_receipt_ref": None,
                            "model_visible_result_ref": None,
                            "non_delivery_reason": "rejected_before_dispatch",
                            "output": None,
                            "error": {
                                "code": error_code, "detail": error},
                            "max_result_bytes": declaration.max_result_bytes,
                        }
                    record = replace(record, managed_action=managed_action)
                    managed_ref = VersionRef(
                        "agent_action/v3",
                        TypedId.parse(
                            record.action_id, expected="agent_action"),
                        _stable_id(
                            "agent_action_version", record.action_id,
                            idempotency_key))
                    error_document["agent_action_ref"] = _ref_payload(
                        managed_ref)
                error_documents.append((error_ref, error_document))
            else:
                arguments = (
                    None if isinstance(validation, AgentToolSyntaxError)
                    else validation.arguments)
                record = AgentActionRecord(
                    validation.action_id, loop.loop_id, turn.sequence,
                    ordinal, call.tool_call_id, call.action_identity_kind,
                    call.action_identity_key, call.tool_name,
                    call.raw_arguments, arguments, loop.revision, state,
                    tuple(refs), error_ref, metadata, managed_action)
            written = current.written_resource_refs
            if metadata and metadata["kind"] == "registered_file_write/v1":
                written += (_resource_from_payload(metadata["resource_ref"]),)
            if metadata and metadata["kind"] == "content_candidate_accepted/v1":
                written += tuple(
                    ref for item in metadata["products"]
                    if (ref := _resource_from_payload(item["resource_ref"])) not in written)
            current = replace(current, state=state, written_resource_refs=written)
            records.append(record)

        if native_read_projection is not None:
            native_read_projection.disable()
        final_state = (AgentLoopState.COMPLETED
                       if records[-1].state == AgentLoopState.COMPLETED
                       else AgentLoopState.WAITING_FOR_LLM)

        def stage_delegated_result(tx, record, action_ref):
            terminal = delegated_terminal_responses.get(record.action_id)
            if terminal is None:
                return
            result, response_ref, text = terminal
            if action_ref != result.parent_action_ref:
                raise ResourceIntegrityFault(
                    "delegated result action version changed at settlement")
            payload = canonical_json(text)
            context = self._context(loop)
            _append_direct_resource_version_publication(
                tx, ref=result.result_resource_ref, payload=payload,
                metadata_factory=lambda size: _direct_resource_metadata(
                    self.core, ref=result.result_resource_ref,
                    origin_kind="parent_owned_delegated_subtask_result",
                    primary=result.llm_invocation_attempt_ref,
                    secondary=result.llm_invocation_ref,
                    task_ref=context.task_ref, round_ref=context.task_round_ref,
                    net_ref=context.net_instance_ref,
                    producer_ref=context.invocation_ref,
                    lifetime_ref=context.operation_execution_lease_ref,
                    operation_binding_ref=context.operation_binding_ref,
                    agent_loop_ref=self.mechanical_lifecycle.loop_ref(loop), payload_size=size,
                    media_type="application/json", content_schema_ref=None,
                    content_schema_authority_ref=None,
                    summary="Terminal parent-owned delegated subtask result",
                    descriptors={"content_role": "delegated_subtask_result"},
                    extensions={
                        "registry.parent_owned_delegated_subtask/v1": {
                            "parent_action_ref": _ref_payload(action_ref),
                            "llm_invocation_ref": _ref_payload(
                                result.llm_invocation_ref),
                            "llm_invocation_attempt_ref": _ref_payload(
                                result.llm_invocation_attempt_ref),
                            "child_session_id": result.child_session_id,
                            "local_sequence": result.local_sequence}},
                    input_resource_refs=(response_ref,),
                    intended_boundary="parent_agent_action_result"),
                media_type="application/json",
                producer_ref=context.invocation_ref,
                producer_invocation_id=context.invocation_ref.entity_id,
                relation_key=idempotency_key,
                direct_owners=(result.llm_invocation_ref,
                               result.llm_invocation_attempt_ref, action_ref),
                input_resources=(response_ref,))

        committed_loop, committed_records = (
            self.mechanical_lifecycle.settle_action_batch(
                idempotency_key=idempotency_key,
                loop=loop,
                turn_ref=turn_ref, turn_id=turn.turn_id,
                records=records,
                error_documents={ref: data for ref, data in error_documents},
                written_resource_refs=current.written_resource_refs,
                final_state=final_state,
                terminal_reason=("complete_interaction"
                                 if final_state == AgentLoopState.COMPLETED
                                 else None),
                after_action_prewrite=stage_delegated_result))
        if reconciliation_required is not None:
            declaration, action_id, exc = reconciliation_required
            action_ref = VersionRef(
                "agent_action/v3",
                TypedId.parse(action_id, expected="agent_action"),
                _stable_id(
                    "agent_action_version", action_id, idempotency_key))
            block = self.register_operation_execution_block(
                execution,
                block_kind="submission_reconciliation",
                operation_or_tool_identity=declaration.registration_key,
                error_code="managed_outcome_reconciliation_required",
                error_message=canonical_json({
                    "committed_agent_loop_ref": _ref_payload(
                        self.mechanical_lifecycle.loop_ref(committed_loop)),
                    "managed_action_ref": _ref_payload(action_ref),
                }).decode("utf-8"),
                boundary="managed_native_plugin",
                consecutive_count=1,
                exact_error_ref=action_ref,
                retry_not_before_utc=None)
            return block, committed_loop
        if program_block is not None:
            return program_block, committed_loop
        return committed_loop, committed_records

    def interrupt_agent_turn_actions_v1(
            self, loop, turn, actions, *, permitted_tool_names,
            idempotency_key, execution):
        """Reject one uncommitted action batch at an owner stop boundary."""

        self._execution(execution, loop)
        catalog = self.current_agent_tool_catalog_v1(execution)
        exact = self.prepare_agent_turn_actions_v1(loop, turn)
        if (permitted_tool_names != catalog.tool_names
                or tuple((item.tool_call, item.validation)
                         for item in actions)
                != tuple((item.tool_call, item.validation)
                         for item in exact)):
            raise ResourceIntegrityFault(
                "owner interruption differs from the exact registered turn")
        event, = [
            event for event in self.mechanical_lifecycle.turn_events(loop)
            if event.payload["sequence"] == turn.sequence]
        turn_ref = self.mechanical_lifecycle.turn_ref_from_event(event)
        records = []
        errors = {}
        action_versions = {}
        for ordinal, prepared in enumerate(actions):
            record, action_ref, document = (
                self.mechanical_lifecycle.owner_interrupted_rejection(
                    loop=loop, turn_ref=turn_ref,
                    turn_sequence=turn.sequence,
                    prepared_action=prepared,
                    idempotency_key=f"{idempotency_key}:{ordinal}"))
            records.append(record)
            errors[record.tool_error_ref] = document
            action_versions[record.action_id] = action_ref.version_id
        return self.mechanical_lifecycle.settle_action_batch(
            loop=loop, turn_ref=turn_ref, turn_id=turn.turn_id,
            records=tuple(records), error_documents=errors,
            written_resource_refs=loop.written_resource_refs,
            final_state=AgentLoopState.WAITING_FOR_LLM,
            idempotency_key=idempotency_key,
            action_version=lambda record: action_versions[record.action_id])

    def register_operation_execution_block(self, execution, **kwargs):
        execution = self._execution(execution)
        return self.mechanical_lifecycle.execution_block(
            execution, validate_error_ref=lambda ref: self.kernel._exact_object(
                ref), **kwargs)


__all__ = [
    "ActionExecutionMixin", "EXECUTION_PROVENANCE_DOCUMENT",
    "EXECUTION_PROVENANCE_SCHEMA", "OPTIONAL_TOOL_BINDINGS",
    "OptionalAgentCapabilityUnavailable",
]
