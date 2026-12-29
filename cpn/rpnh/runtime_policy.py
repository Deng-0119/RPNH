"""User-owned execution policy carried by one generated model profile."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Mapping

REGISTERED_INPUT_HISTORY_MODE = "reference_after_following_recorded_turn/v1"
REGISTERED_INPUT_HISTORY_FIELD = "context_registered_input_history_mode"
REGISTRY_CATALOG_DELIVERY_MODE = "complete_prefix/v1"
REGISTRY_CATALOG_DELIVERY_FIELD = "context_registry_catalog_delivery_mode"
MCP_SEMANTIC_MIRROR_MODE = "exact_typed_mirror/v1"
MCP_SEMANTIC_MIRROR_FIELD = "context_mcp_semantic_mirror_mode"
DELEGATED_LEAF_CAPABILITY_MODE = "selected_readonly/v1"
DELEGATED_LEAF_CAPABILITY_FIELD = "delegated_leaf_capability_mode"


@dataclass(frozen=True, slots=True)
class WorkspacePolicy:
    """Bounds for the firing-private workspace process and publications."""

    timeout_seconds: int = 120
    memory_bytes: int = 4 * 1024 * 1024 * 1024
    process_limit: int = 64
    source_size_bytes: int = 16 * 1024 * 1024
    input_size_bytes: int = 16 * 1024 * 1024

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"runtime.workspace.{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class RuntimePolicy:
    """Cost, concurrency, compaction, and workspace policy for one profile."""

    max_turns_per_node: int | None = 12
    max_parallel_nodes: int = 4
    main_history_message_limit: int = 20
    context_pressure_trigger_ratio: float = 0.90
    context_tool_output_byte_limit: int = 10_000
    workspace: WorkspacePolicy = field(default_factory=WorkspacePolicy)
    context_registered_input_history_mode: str | None = None
    context_registry_catalog_delivery_mode: str | None = None
    context_mcp_semantic_mirror_mode: str | None = None
    delegated_leaf_capability_mode: str | None = None

    def __post_init__(self) -> None:
        max_turns = self.max_turns_per_node
        if (max_turns is not None
                and (isinstance(max_turns, bool)
                     or not isinstance(max_turns, int) or max_turns < 1)):
            raise ValueError(
                "runtime.max_turns_per_node must be null or a positive integer")
        for name in ("max_parallel_nodes", "main_history_message_limit"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"runtime.{name} must be a positive integer")
        ratio = self.context_pressure_trigger_ratio
        if (isinstance(ratio, bool) or not isinstance(ratio, (int, float))
                or not 0.0 < float(ratio) < 1.0):
            raise ValueError(
                "runtime.context_pressure_trigger_ratio must be between zero and one")
        limit = self.context_tool_output_byte_limit
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 128:
            raise ValueError(
                "runtime.context_tool_output_byte_limit must be at least 128")
        if not isinstance(self.workspace, WorkspacePolicy):
            raise TypeError("runtime.workspace must be a WorkspacePolicy")
        if (self.context_registered_input_history_mode is not None and
                (type(self.context_registered_input_history_mode) is not str or
                 self.context_registered_input_history_mode != REGISTERED_INPUT_HISTORY_MODE)):
            raise ValueError("runtime registered input history mode is unsupported")
        if (self.context_registry_catalog_delivery_mode is not None and
                (type(self.context_registry_catalog_delivery_mode) is not str or
                 self.context_registry_catalog_delivery_mode != REGISTRY_CATALOG_DELIVERY_MODE)):
            raise ValueError("runtime registry catalog delivery mode is unsupported")
        if (self.context_mcp_semantic_mirror_mode is not None and
                (type(self.context_mcp_semantic_mirror_mode) is not str or
                 self.context_mcp_semantic_mirror_mode != MCP_SEMANTIC_MIRROR_MODE)):
            raise ValueError("runtime MCP semantic mirror mode is unsupported")
        if self.delegated_leaf_capability_mode not in (None, DELEGATED_LEAF_CAPABILITY_MODE):
            raise ValueError("runtime delegated leaf capability mode is unsupported")

    def as_document(self) -> dict[str, object]:
        return {
            "max_turns_per_node": self.max_turns_per_node,
            "max_parallel_nodes": self.max_parallel_nodes,
            "main_history_message_limit": self.main_history_message_limit,
            "context_pressure_trigger_ratio": float(
                self.context_pressure_trigger_ratio),
            "context_tool_output_byte_limit": (
                self.context_tool_output_byte_limit),
            "workspace": asdict(self.workspace),
            **({REGISTERED_INPUT_HISTORY_FIELD: self.context_registered_input_history_mode}
               if self.context_registered_input_history_mode is not None else {}),
            **({REGISTRY_CATALOG_DELIVERY_FIELD: self.context_registry_catalog_delivery_mode}
               if self.context_registry_catalog_delivery_mode is not None else {}),
            **({MCP_SEMANTIC_MIRROR_FIELD: self.context_mcp_semantic_mirror_mode}
               if self.context_mcp_semantic_mirror_mode is not None else {}),
            **({DELEGATED_LEAF_CAPABILITY_FIELD: self.delegated_leaf_capability_mode}
               if self.delegated_leaf_capability_mode is not None else {}),
        }


_RUNTIME_FIELDS = {
    "max_turns_per_node", "max_parallel_nodes",
    "main_history_message_limit", "context_pressure_trigger_ratio",
    "context_tool_output_byte_limit", "workspace",
}
_WORKSPACE_FIELDS = {
    "timeout_seconds", "memory_bytes", "process_limit",
    "source_size_bytes", "input_size_bytes",
}


def runtime_policy_from_document(value: object | None, *,
        allow_registered_input_history: bool = False,
        allow_registry_catalog_delivery: bool = False,
        allow_mcp_semantic_mirror: bool = False,
        allow_delegated_leaf_capability: bool = False) -> RuntimePolicy:
    """Load the original shape or one explicitly selected new private shape."""

    if value is None:
        return RuntimePolicy()
    if not isinstance(value, Mapping):
        raise ValueError("runtime policy fields are not current")
    fields = set(value)
    selected = REGISTERED_INPUT_HISTORY_FIELD in fields
    delivery = REGISTRY_CATALOG_DELIVERY_FIELD in fields
    mirror = MCP_SEMANTIC_MIRROR_FIELD in fields
    leaf = DELEGATED_LEAF_CAPABILITY_FIELD in fields
    allowed = (_RUNTIME_FIELDS
               | ({REGISTERED_INPUT_HISTORY_FIELD} if allow_registered_input_history else set())
               | ({REGISTRY_CATALOG_DELIVERY_FIELD} if allow_registry_catalog_delivery else set())
               | ({MCP_SEMANTIC_MIRROR_FIELD} if allow_mcp_semantic_mirror else set())
               | ({DELEGATED_LEAF_CAPABILITY_FIELD} if allow_delegated_leaf_capability else set()))
    if not _RUNTIME_FIELDS.issubset(fields) or fields - allowed:
        raise ValueError("runtime policy fields are not current")
    if delivery and (type(value[REGISTRY_CATALOG_DELIVERY_FIELD]) is not str or
                     value[REGISTRY_CATALOG_DELIVERY_FIELD] != REGISTRY_CATALOG_DELIVERY_MODE):
        raise ValueError("runtime registry catalog delivery mode is unsupported")
    if mirror and (type(value[MCP_SEMANTIC_MIRROR_FIELD]) is not str or
                   value[MCP_SEMANTIC_MIRROR_FIELD] != MCP_SEMANTIC_MIRROR_MODE):
        raise ValueError("runtime MCP semantic mirror mode is unsupported")
    if selected and (type(value[REGISTERED_INPUT_HISTORY_FIELD]) is not str or
                     value[REGISTERED_INPUT_HISTORY_FIELD] != REGISTERED_INPUT_HISTORY_MODE):
        raise ValueError("runtime registered input history mode is unsupported")
    if leaf and (type(value[DELEGATED_LEAF_CAPABILITY_FIELD]) is not str or
                 value[DELEGATED_LEAF_CAPABILITY_FIELD] != DELEGATED_LEAF_CAPABILITY_MODE):
        raise ValueError("runtime delegated leaf capability mode is unsupported")
    workspace = value.get("workspace")
    if not isinstance(workspace, Mapping) or set(workspace) != _WORKSPACE_FIELDS:
        raise ValueError("runtime.workspace fields are not current")
    return RuntimePolicy(
        max_turns_per_node=value["max_turns_per_node"],
        max_parallel_nodes=value["max_parallel_nodes"],
        main_history_message_limit=value["main_history_message_limit"],
        context_pressure_trigger_ratio=value[
            "context_pressure_trigger_ratio"],
        context_tool_output_byte_limit=value[
            "context_tool_output_byte_limit"],
        workspace=WorkspacePolicy(**workspace),
        context_registered_input_history_mode=(value[REGISTERED_INPUT_HISTORY_FIELD] if selected else None),
        context_registry_catalog_delivery_mode=(value[REGISTRY_CATALOG_DELIVERY_FIELD] if delivery else None),
        context_mcp_semantic_mirror_mode=(value[MCP_SEMANTIC_MIRROR_FIELD] if mirror else None),
        delegated_leaf_capability_mode=(value[DELEGATED_LEAF_CAPABILITY_FIELD] if leaf else None),
    )


__all__ = (
    "RuntimePolicy", "WorkspacePolicy", "runtime_policy_from_document",
)
