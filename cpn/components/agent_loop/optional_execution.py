"""Compatibility and owner-side coordination façade for optional AgentLoop execution."""

from __future__ import annotations

from cpn.components.tool_executors import execute_bounded_workspace_tool
from cpn.rpnh.registry.agent_resource_broker import (
    prepare_agent_resource_request,
)
from cpn.rpnh.registry.errors import ResourceIntegrityFault
from cpn.rpnh.registry.operation_execution import verify_operation_execution

from .mechanical_lifecycle import AgentLoopMechanicalLifecycle
from .managed_execution import ManagedExecutionMixin
from .program_execution import ProgramExecutionMixin
from .action_execution import (
    EXECUTION_PROVENANCE_DOCUMENT, EXECUTION_PROVENANCE_SCHEMA,
    OPTIONAL_TOOL_BINDINGS, ActionExecutionMixin,
    OptionalAgentCapabilityUnavailable,
)
from .compaction import CompactionExecutionMixin
from .context import (
    ContextExecutionMixin, optional_agent_loop_schema_data,
    _RequestPreparationMaterials, _STOCK_PREPARATION_CONTEXT_METHODS,
    _stock_preparation_context_globals,
)
from .delegation import DelegationExecutionMixin
from .loop_state import LoopStateExecutionMixin, loop_document, loop_ref
from .ports import AgentLoopRegistryPort
from .resource_wait import ResourceWaitExecutionMixin
from .turn_execution import TurnExecutionMixin
from .turn_records import TurnRecordsExecutionMixin
from .workspace import WorkspaceExecutionMixin, _STOCK_PREPARATION_WORKSPACE_METHODS
from .managed_identity import (
    validate_tool_catalog_binding as _STOCK_PREPARATION_VALIDATE,
    parse_managed_tool_bindings as _STOCK_MANAGED_PARSE_BINDINGS,
)
from cpn.rpnh.registry.resource_service import _ResourceServiceKernel
from cpn.rpnh.registry.object_store import ObjectStore
from cpn.rpnh.registry._registry import _RegistryCore
from inspect import getattr_static

def _unchanged_methods(instance, originals):
    # Static descriptor comparisons avoid calling a custom property merely
    # to decide whether the original compatibility path is needed.
    slots = getattr(instance, "__dict__", {})
    return all(name not in slots and getattr_static(type(instance), name, None) is original
               for name, original in originals.items())

_STOCK_PREPARATION_KERNEL_METHODS = {
    name: getattr_static(_ResourceServiceKernel, name) for name in (
        "_read_firing_registered", "_firing_prepared", "_firing_header",
        "_exact_object", "_authorize_resource")
}
_STOCK_PREPARATION_STORE_METHODS = {"read_registered": getattr_static(ObjectStore, "read_registered")}
_STOCK_PREPARATION_MECHANICS = {
    name: getattr_static(AgentLoopMechanicalLifecycle, name) for name in (
        "history_messages", "turn_events", "hydrate_length_interruption",
        "latest_context_overlay", "context_overlay_chain", "consumed_length_overlay",
        "current_normal_provider_registered")
}


class OptionalAgentLoopRegistryService(ProgramExecutionMixin, ManagedExecutionMixin, ContextExecutionMixin, LoopStateExecutionMixin, TurnExecutionMixin, TurnRecordsExecutionMixin, ActionExecutionMixin, WorkspaceExecutionMixin, CompactionExecutionMixin, DelegationExecutionMixin, ResourceWaitExecutionMixin):
    """Sole owner-side gateway; feature bodies live in functional modules."""

    def __init__(self, *, owner, kernel, repository, provider_attempts, invoke_tool):
        self.owner, self.core = owner, owner._core
        self.kernel, self.repository = kernel, repository
        self.ledger, self.invoke_tool = provider_attempts, invoke_tool
        self.mechanical_lifecycle = AgentLoopMechanicalLifecycle(
            self.core, self.kernel)

    def agent_loop_mechanical_lifecycle_v1(self):
        """Expose the one shared mechanical implementation to composition checks."""
        return self.mechanical_lifecycle

    def gateway_methods(self):
        methods = {name: getattr(self, name) for name, member in vars(AgentLoopRegistryPort).items()
                   if not name.startswith("_") and callable(member)}
        # Optional explicit current stock capability, not a new required method
        # of the compatibility protocol or an owner/permission operation.
        methods["prepare_selected_registered_input_history_context_v1"] = (
            self.prepare_selected_registered_input_history_context_v1)
        methods["prepare_selected_registry_catalog_delivery_context_v1"] = (
            self.prepare_selected_registry_catalog_delivery_context_v1)
        methods["prepare_selected_mcp_semantic_mirror_context_v1"] = (
            self.prepare_selected_mcp_semantic_mirror_context_v1)
        methods["current_agent_tool_catalog_v1"] = self.current_agent_tool_catalog_v1
        methods["managed_agent_scheduler_v1"] = self.managed_agent_scheduler_v1
        methods["prepare_managed_agent_call_v1"] = self.prepare_managed_agent_call_v1
        methods["finish_managed_agent_call_v1"] = self.finish_managed_agent_call_v1
        methods["prepare_leaf_managed_member_v1"] = self.prepare_leaf_managed_member_v1
        methods["finish_leaf_managed_member_v1"] = self.finish_leaf_managed_member_v1
        for name in ("begin_tool_program_v1", "prepare_program_child_v1",
                     "finish_program_child_v1", "complete_tool_program_v1",
                     "read_program_child_output_v1", "current_tool_program_policy_v1",
                     "tool_program_work_root_v1", "reject_program_child_v1"):
            methods[name] = getattr(self, name)
        methods["finalize_agent_workspace_v1"] = (
            self.finalize_agent_workspace_v1)
        methods["interrupt_agent_turn_actions_v1"] = (
            self.interrupt_agent_turn_actions_v1)
        methods["record_llm_input_owner_interruption_v1"] = (
            self.record_llm_input_owner_interruption_v1)
        # Exact immutable linkage for the parent's normal input port's existing
        # materialization/dispatch/permit hooks. This is hydration, not routing.
        methods["provider_attempt_for_agent_llm_v1"] = self.provider_attempt_for_agent_llm_v1
        return methods

    def _stock_gateway_material_preparation_available(self):
        from . import managed_identity
        # This test is only reached from the factory's private callbacks.
        # Never interpret the type alone as current Owner/gateway authority.
        return (type(self) is OptionalAgentLoopRegistryService
                and type(self.core) is _RegistryCore
                and type(self.kernel) is _ResourceServiceKernel
                and type(self.core.object_store) is ObjectStore
                and type(self.mechanical_lifecycle) is AgentLoopMechanicalLifecycle
                and self.owner._core is self.core
                and self.kernel._ResourceServiceKernel__core is self.core
                and not getattr(self, "managed_plugin_services", None)
                and _stock_preparation_context_globals()
                and managed_identity.validate_tool_catalog_binding is _STOCK_PREPARATION_VALIDATE
                and _unchanged_methods(self, _STOCK_PREPARATION_CONTEXT_METHODS)
                and _unchanged_methods(self, _STOCK_PREPARATION_WORKSPACE_METHODS)
                and _unchanged_methods(self, _STOCK_PREPARATION_SERVICE_METHODS)
                and _unchanged_methods(self.kernel, _STOCK_PREPARATION_KERNEL_METHODS)
                and _unchanged_methods(self.core.object_store, _STOCK_PREPARATION_STORE_METHODS)
                and _unchanged_methods(self.mechanical_lifecycle, _STOCK_PREPARATION_MECHANICS))

    def _stock_registry_catalog_delivery_available(self):
        """Select the new read-only representation on the real stock authority only.

        Unlike the old preparation *optimization*, managed plugin services in an
        otherwise unchanged stock gateway are allowed. No Registry material is
        acquired or cached by this route check.
        """
        from . import managed_identity
        return (type(self) is OptionalAgentLoopRegistryService
                and type(self.core) is _RegistryCore
                and type(self.kernel) is _ResourceServiceKernel
                and type(self.core.object_store) is ObjectStore
                and type(self.mechanical_lifecycle) is AgentLoopMechanicalLifecycle
                and self.owner._core is self.core
                and self.kernel._ResourceServiceKernel__core is self.core
                and _stock_preparation_context_globals()
                and managed_identity.validate_tool_catalog_binding is _STOCK_PREPARATION_VALIDATE
                and _unchanged_methods(self, _STOCK_PREPARATION_CONTEXT_METHODS)
                and _unchanged_methods(self, _STOCK_PREPARATION_WORKSPACE_METHODS)
                and _unchanged_methods(self, _STOCK_PREPARATION_SERVICE_METHODS)
                and _unchanged_methods(self, _STOCK_REGISTRY_DELIVERY_METHODS)
                and _unchanged_methods(self.kernel, _STOCK_PREPARATION_KERNEL_METHODS)
                and _unchanged_methods(self.core.object_store, _STOCK_PREPARATION_STORE_METHODS)
                and _unchanged_methods(self.mechanical_lifecycle, _STOCK_PREPARATION_MECHANICS))

    def _prepare_owned_agent_turn_context_v1(
            self, execution, loop, catalog, *, tool_output_byte_limit=10_000,
            _reference_older_registered_inputs=False):
        if not OptionalAgentLoopRegistryService._stock_gateway_material_preparation_available(self):
            kwargs = {"tool_output_byte_limit": tool_output_byte_limit}
            if _reference_older_registered_inputs:
                kwargs["_reference_older_registered_inputs"] = _reference_older_registered_inputs
            return self.prepare_agent_turn_context_v1(execution, loop, catalog, **kwargs)
        return ContextExecutionMixin._turn_context_for_preparation(
            self, execution, loop, catalog, frame=_RequestPreparationMaterials(),
            tool_output_byte_limit=tool_output_byte_limit,
            _reference_older_registered_inputs=_reference_older_registered_inputs)

    def _prepare_owned_selected_registered_input_history_context_v1(
            self, execution, loop, catalog, *, tool_output_byte_limit=10_000):
        if not OptionalAgentLoopRegistryService._stock_gateway_material_preparation_available(self):
            return self.prepare_selected_registered_input_history_context_v1(
                execution, loop, catalog, tool_output_byte_limit=tool_output_byte_limit)
        return ContextExecutionMixin._turn_context_for_preparation(
            self, execution, loop, catalog, frame=_RequestPreparationMaterials(),
            tool_output_byte_limit=tool_output_byte_limit,
            _reference_older_registered_inputs=True)

    def _stock_gateway_managed_binding_available(
            self, configuration, execution, loop, *, turn=None, call=None):
        from cpn.plugins.managed_scheduler import (
            ManagedSchedulerPolicy, ManagedRunCapacity, ManagedToolCall,
            ManagedToolScheduler,
        )
        from cpn.rpnh.registry.event_store import EventStore
        from cpn.rpnh.registry.operation_repository import RegistryOperationAuthorityRepository
        from cpn.rpnh.registry.operations import OperationExecutionAuthority
        from cpn.rpnh.run import RunOwner
        from .models import AgentLoopSnapshot, AgentTurnRecord
        from . import managed_identity
        # Only the private callable bound after the original ordinary
        # managed configuration was assembled may select this lane. Compare
        # the existing association, not any Registry material or authority.
        if (type(self) is not OptionalAgentLoopRegistryService
                or type(self.owner) is not RunOwner
                or type(self.core) is not _RegistryCore
                or type(self.kernel) is not _ResourceServiceKernel
                or type(self.core.object_store) is not ObjectStore
                or type(self.core.event_store) is not EventStore
                or type(self.repository) is not RegistryOperationAuthorityRepository
                or type(self.mechanical_lifecycle) is not AgentLoopMechanicalLifecycle
                or self.owner._core is not self.core
                or self.kernel._ResourceServiceKernel__core is not self.core
                or type(execution) is not OperationExecutionAuthority
                or type(loop) is not AgentLoopSnapshot
                or (turn is not None and type(turn) is not AgentTurnRecord)
                or (call is not None and type(call) is not ManagedToolCall)):
            return False
        services, policy, capacity, policy_identity, scheduler_type, scheduler_init = configuration
        return (getattr(self, "managed_plugin_services", None) is services
                and getattr(self, "managed_scheduler_policy", None) is policy
                and getattr(self, "managed_run_capacity", None) is capacity
                and type(policy) is ManagedSchedulerPolicy
                and type(capacity) is ManagedRunCapacity
                and getattr_static(ManagedSchedulerPolicy, "identity", None) is policy_identity
                and ManagedToolScheduler is scheduler_type
                and getattr_static(ManagedToolScheduler, "__init__", None) is scheduler_init
                and managed_identity.parse_managed_tool_bindings is _STOCK_MANAGED_PARSE_BINDINGS
                and _unchanged_methods(self, _STOCK_MANAGED_CONTEXT_METHODS)
                and _unchanged_methods(self, _STOCK_MANAGED_SERVICE_METHODS)
                and _unchanged_methods(self.kernel, _STOCK_PREPARATION_KERNEL_METHODS)
                and _unchanged_methods(self.core.object_store, _STOCK_PREPARATION_STORE_METHODS)
                and _unchanged_methods(self.mechanical_lifecycle, _STOCK_MANAGED_MECHANICS))

    def _owned_managed_agent_scheduler_v1(self, configuration, original, execution, loop):
        if not OptionalAgentLoopRegistryService._stock_gateway_managed_binding_available(
                self, configuration, execution, loop):
            return original(execution, loop)
        return ManagedExecutionMixin._managed_scheduler_from_material(self, execution, loop)

    def _owned_prepare_managed_agent_call_v1(
            self, configuration, original, execution, loop, turn, call):
        if (turn is None or call is None or
                not OptionalAgentLoopRegistryService._stock_gateway_managed_binding_available(
                    self, configuration, execution, loop, turn=turn, call=call)):
            return original(execution, loop, turn, call)
        service, policy = ManagedExecutionMixin._managed_call_scope_from_material(
            self, execution, loop, turn, call)
        return ManagedExecutionMixin._prepare_managed_call_admitted(
            self, execution, loop, turn, call, service, policy)

    def _owned_finish_managed_agent_call_v1(
            self, configuration, original, execution, loop, turn, call, prepared, completion):
        if (turn is None or call is None or
                not OptionalAgentLoopRegistryService._stock_gateway_managed_binding_available(
                    self, configuration, execution, loop, turn=turn, call=call)):
            return original(execution, loop, turn, call, prepared, completion)
        service, _policy = ManagedExecutionMixin._managed_call_scope_from_material(
            self, execution, loop, turn, call)
        return ManagedExecutionMixin._finish_managed_call_admitted(
            self, call, prepared, completion, service)

    def current_tool_program_policy_v1(self, execution, loop):
        self._execution(execution, loop)
        from cpn.plugins.api import json_copy
        from .program_execution import validate_program_policy
        policy = getattr(self, "tool_program_policy", None)
        if policy is None:
            return None
        return validate_program_policy(json_copy(policy))[0]

    def tool_program_work_root_v1(self, execution, loop):
        self._execution(execution, loop)
        return self.core.root / "runtime" / "tool-programs"

    def _execution(self, execution, loop=None):
        execution = verify_operation_execution(self.core, self.kernel, self.repository, execution)
        if loop is not None:
            self._current(loop)
            if execution.operation.canonical.context != self._context(loop):
                raise ResourceIntegrityFault("optional action crossed its exact execution")
        return execution

    def _unsupported(self, name):
        raise OptionalAgentCapabilityUnavailable("Optional capability not declared/implemented: " + name)

    def begin_monitored_workspace_action_v1(self, loop, turn, action, *, permitted_tool_names, idempotency_key, execution):
        return self._unsupported("monitored_workspace")

    def finish_monitored_workspace_action_v1(self, loop, turn, action, pending_action, *, permitted_tool_names,
            idempotency_key, execution, timing_evidence=None):
        return self._unsupported("monitored_workspace")


_STOCK_PREPARATION_SERVICE_METHODS = {
    name: getattr_static(OptionalAgentLoopRegistryService,name) for name in (
        "_execution", "_current", "_stock_gateway_material_preparation_available",
        "_prepare_owned_agent_turn_context_v1",
        "_prepare_owned_selected_registered_input_history_context_v1")
}

_STOCK_PREPARATION_CALLBACKS = {
    "prepare_agent_turn_context_v1": _STOCK_PREPARATION_SERVICE_METHODS[
        "_prepare_owned_agent_turn_context_v1"],
    "prepare_selected_registered_input_history_context_v1": _STOCK_PREPARATION_SERVICE_METHODS[
        "_prepare_owned_selected_registered_input_history_context_v1"],
}

# New selected representation has its own guard; old C-PREP/M-PREP tables
# remain unchanged for all previously selected or default paths.
_STOCK_REGISTRY_DELIVERY_METHODS = {
    name: getattr_static(OptionalAgentLoopRegistryService,name) for name in (
        "_stock_registry_catalog_delivery_available",
        "prepare_selected_registry_catalog_delivery_context_v1",
        "prepare_selected_mcp_semantic_mirror_context_v1",
        "prepare_agent_context_compaction_v1", "_compaction_envelope")
}

# Only the original read/policy/turn methods used in the selected
# same-callback lane; independent from C-PREP's non-managed eligibility.
_STOCK_MANAGED_CONTEXT_METHODS = {
    name: _STOCK_PREPARATION_CONTEXT_METHODS[name] for name in (
        "_context", "_static", "_managed_tool_bindings", "_declared")
}
_STOCK_MANAGED_SERVICE_METHODS = {
    name: getattr_static(OptionalAgentLoopRegistryService, name) for name in (
        "_execution", "_current", "_managed_scheduler_scope", "_managed_call_scope",
        "hydrate_current_agent_turn_v1", "prepare_agent_turn_actions_v1",
        "managed_agent_scheduler_v1", "prepare_managed_agent_call_v1",
        "finish_managed_agent_call_v1", "_stock_gateway_managed_binding_available",
        "_owned_managed_agent_scheduler_v1", "_owned_prepare_managed_agent_call_v1",
        "_owned_finish_managed_agent_call_v1")
}
_STOCK_MANAGED_MECHANICS = {
    name: getattr_static(AgentLoopMechanicalLifecycle, name) for name in (
        "current_loop", "hydrate_loop", "turn_events", "hydrate_current_turn",
        "hydrate_turn_event", "prepare_turn_actions")
}
_STOCK_MANAGED_CALLBACKS = {
    name: (_STOCK_MANAGED_SERVICE_METHODS[name],
           _STOCK_MANAGED_SERVICE_METHODS[private])
    for name, private in (
        ("managed_agent_scheduler_v1", "_owned_managed_agent_scheduler_v1"),
        ("prepare_managed_agent_call_v1", "_owned_prepare_managed_agent_call_v1"),
        ("finish_managed_agent_call_v1", "_owned_finish_managed_agent_call_v1"))
}

__all__ = (
    "OptionalAgentLoopRegistryService", "OptionalAgentCapabilityUnavailable",
    "OPTIONAL_TOOL_BINDINGS", "optional_agent_loop_schema_data",
    "EXECUTION_PROVENANCE_SCHEMA",
)
