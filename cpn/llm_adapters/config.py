"""Launcher-only selection for one private LLM adapter."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any, Mapping
from urllib.parse import urlsplit

from cpn.rpnh.llm_contracts import LLMInputTarget
from cpn.rpnh.runtime_policy import (
    RuntimePolicy, runtime_policy_from_document, REGISTERED_INPUT_HISTORY_FIELD,
    REGISTRY_CATALOG_DELIVERY_FIELD, MCP_SEMANTIC_MIRROR_FIELD,
    DELEGATED_LEAF_CAPABILITY_FIELD,
)

from ._external_provider_recovery import (
    ExternalProviderRecoveryConfigError,
    recovery_policy_from_document,
)


SCHEMA_VERSION = "llm_execution_selection/v2"
REGISTERED_INPUT_HISTORY_SCHEMA_VERSION = "llm_execution_selection/v3"
REGISTRY_CATALOG_DELIVERY_SCHEMA_VERSION = "llm_execution_selection/v4"
MCP_SEMANTIC_MIRROR_SCHEMA_VERSION = "llm_execution_selection/v5"
DELEGATED_LEAF_CAPABILITY_SCHEMA_VERSION = "llm_execution_selection/v6"
LEGACY_SCHEMA_VERSION = "llm_execution_selection/v1"
_IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9._-]*")


class LLMExecutionConfigError(RuntimeError):
    """The adapter selection is absent, malformed, or inconsistent."""


def _text(value: object, *, label: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise LLMExecutionConfigError(f"{label} must be nonempty text")
    return value


def _positive(value: object, *, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise LLMExecutionConfigError(f"{label} must be a positive integer")
    return value


def _optional_identifier(value: object, *, label: str) -> str | None:
    if value is None:
        return None
    text = _text(value, label=label)
    if _IDENTIFIER.fullmatch(text) is None:
        raise LLMExecutionConfigError(f"{label} must be a safe identifier")
    return text


def _path_free_argv_profile(value: object, *, label: str) -> list[str]:
    """Retain non-secret CLI semantics while excluding host-local paths."""

    if not isinstance(value, list) or not value:
        raise LLMExecutionConfigError(f"{label} must be a nonempty array")
    result: list[str] = []
    for raw in value:
        token = _text(raw, label=f"{label} item")
        result.append("<local-path>" if Path(token).is_absolute() else token)
    return result


def _agent_task_settings(value: object) -> Mapping[str, Mapping[str, Any]]:
    """Read HOST task options; the existing AgentTaskSpec validates semantics.

    The main turn and its child have different exact node identities. Keeping
    their bindings explicit avoids filtering unknown nodes or granting a main
    tool to an unrelated child node.
    """
    from cpn.plugins.api import frozen

    if (not isinstance(value, Mapping)
            or set(value) - {"main_turn", "child_task"}):
        raise LLMExecutionConfigError(
            "agent_task_settings requires main_turn/child_task objects")
    fields = {"managed_bindings", "managed_tool_policy", "tool_program_policy",
              "managed_accounts", "managed_account_provider"}
    for scope, settings in value.items():
        if not isinstance(settings, Mapping) or set(settings) - fields:
            raise LLMExecutionConfigError(
                f"agent_task_settings.{scope} contains unsupported task fields")
        for name, setting in settings.items():
            if (not isinstance(setting, Mapping)
                    and not (name != "managed_bindings" and setting is None)):
                raise LLMExecutionConfigError(
                    f"agent_task_settings.{scope}.{name} must be an object"
                    + (" or null" if name != "managed_bindings" else ""))
    return frozen(value)


@dataclass(frozen=True, slots=True)
class LLMExecutionSelection:
    input_target: LLMInputTarget
    adapter_kind: str
    adapter_config_path: Path
    timeout_seconds: int
    runtime_policy: RuntimePolicy = RuntimePolicy()
    physical_profile: str | None = None
    logical_selection_id: str | None = None
    reasoning_effort: str | None = None
    supported_reasoning_efforts: tuple[str, ...] = ()
    default_reasoning_effort: str | None = None
    normal_history_reasoning_replay: bool = False
    agent_task_settings: Mapping[str, Mapping[str, Any]] = field(
        default_factory=dict)

    def as_registry_policy(self) -> dict[str, object]:
        """Return non-secret execution policy/provenance without local paths."""

        if (self.runtime_policy.context_registry_catalog_delivery_mode is not None
                and (self.adapter_kind != "local_process"
                     or self.normal_history_reasoning_replay is not False)):
            raise LLMExecutionConfigError("registry catalog delivery requires the private ordinary local-process selection")
        if (self.runtime_policy.context_mcp_semantic_mirror_mode is not None
                and (self.adapter_kind != "local_process"
                     or self.normal_history_reasoning_replay is not False)):
            raise LLMExecutionConfigError("MCP semantic mirror requires the private ordinary local-process selection")
        if (self.runtime_policy.delegated_leaf_capability_mode is not None
                and (self.adapter_kind != "local_process"
                     or self.normal_history_reasoning_replay is not False)):
            raise LLMExecutionConfigError("selected delegated leaf requires the private ordinary local-process selection")
        try:
            private: Any = json.loads(self.adapter_config_path.read_bytes())
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LLMExecutionConfigError(
                "adapter private configuration is unavailable or invalid") from exc
        if (not isinstance(private, Mapping)
                or private.get("adapter_kind") != self.adapter_kind
                or private.get("model_condition")
                != self.input_target.model_condition):
            raise LLMExecutionConfigError(
                "adapter private configuration differs from selection")
        private_effort = private.get("reasoning_effort")
        if ("reasoning_effort" in private
                and private_effort != self.reasoning_effort):
            raise LLMExecutionConfigError(
                "adapter reasoning effort differs from selection")
        if ("reasoning_effort" not in private
                and self.reasoning_effort is not None):
            raise LLMExecutionConfigError(
                "adapter reasoning effort is absent from selection")
        try:
            adapter_stat = self.adapter_config_path.stat()
        except OSError as exc:
            raise LLMExecutionConfigError(
                "adapter private configuration is unavailable") from exc
        config_revision = {
            "byte_count": adapter_stat.st_size,
            "modified_ns": adapter_stat.st_mtime_ns,
        }
        provenance: list[dict[str, object]] = []
        schema_version = _text(
            private.get("schema_version"), label="adapter schema_version")
        if self.adapter_kind == "external_provider":
            routes = private.get("routes")
            if not isinstance(routes, list) or len(routes) != 1:
                raise LLMExecutionConfigError(
                    "external adapter provenance requires one route")
            for route in routes:
                if not isinstance(route, Mapping):
                    raise LLMExecutionConfigError(
                        "external adapter provenance route is malformed")
                provenance.append({
                    "route_id": _text(route.get("route_id"), label="route_id"),
                    "provider": _text(route.get("provider"), label="provider"),
                    "backend": _text(route.get("backend"), label="backend"),
                    "protocol": _text(route.get("protocol"), label="protocol"),
                    "endpoint": _text(route.get("endpoint"), label="endpoint"),
                    "transport": urlsplit(_text(
                        route.get("endpoint"), label="endpoint")).scheme,
                    "outbound_model": _text(
                        route.get("outbound_model"), label="outbound_model"),
                    "credential_binding": (
                        dict(route["credential"])
                        if isinstance(route.get("credential"), Mapping)
                        else None),
                    "headers": (
                        dict(route["headers"])
                        if isinstance(route.get("headers"), Mapping)
                        else None),
                })
            try:
                recovery = recovery_policy_from_document(
                    private.get("recovery"))
            except ExternalProviderRecoveryConfigError as exc:
                raise LLMExecutionConfigError(str(exc)) from exc
            adapter_profile: dict[str, object] = {
                "config_schema_version": schema_version,
                "config_revision": config_revision,
                "route_count": len(provenance),
                "recovery": recovery.as_document(),
            }
            if schema_version == "external_provider_adapter_config/v4":
                from ._external_provider_protocol import chat_request_options_from_document
                try:
                    adapter_profile["request_options"] = (
                        chat_request_options_from_document(
                            private.get("request_options")).as_document())
                except (TypeError, ValueError) as exc:
                    raise LLMExecutionConfigError(
                        "external adapter request options are malformed") from exc
        else:
            env = private.get("env")
            inherited = private.get("inherit_env")
            if (not isinstance(env, Mapping)
                    or not isinstance(inherited, list)
                    or any(not isinstance(name, str) or not name
                           for name in (*env.keys(), *inherited))):
                raise LLMExecutionConfigError(
                    "local adapter environment provenance is malformed")
            provenance.append({
                "route_id": "local-process",
                "provider": "local",
                "backend": "local_process",
                "transport": "subprocess",
            })
            adapter_profile = {
                "config_schema_version": schema_version,
                "config_revision": config_revision,
                "argv_profile": _path_free_argv_profile(
                    private.get("argv"), label="argv"),
                "probe_argv_profile": _path_free_argv_profile(
                    private.get("probe_argv"), label="probe_argv"),
                "fixed_env_names": sorted(str(name) for name in env),
                "inherited_env_names": [str(name) for name in inherited],
            }
        policy: dict[str, object] = {
            "adapter_kind": self.adapter_kind,
            "timeout_seconds": self.timeout_seconds,
            "max_output_tokens": self.input_target.max_output_tokens,
            "max_response_bytes": self.input_target.max_response_bytes,
            **({"context_window_tokens":
                self.input_target.context_window_tokens}
               if self.input_target.context_window_tokens is not None else {}),
            **({"context_compaction_retained_tokens":
                self.input_target.context_compaction_retained_tokens}
               if (self.input_target.context_compaction_retained_tokens
                   is not None) else {}),
            "route_provenance": provenance,
            "adapter_profile": adapter_profile,
            "runtime": self.runtime_policy.as_document(),
        }
        if self.physical_profile is not None:
            policy["profile_identity"] = {
                "physical_profile": self.physical_profile,
                "logical_selection_id": self.logical_selection_id,
            }
        if self.reasoning_effort is not None:
            policy["reasoning_effort"] = {
                "selected": self.reasoning_effort,
                "supported": list(self.supported_reasoning_efforts),
                "default": self.default_reasoning_effort,
            }
        if type(self.normal_history_reasoning_replay) is not bool:
            raise LLMExecutionConfigError(
                "normal_history_reasoning_replay must be a boolean")
        if self.normal_history_reasoning_replay:
            policy["normal_history_reasoning_replay"] = True
            normal_history_reasoning_replay_from_policy(
                policy, model_condition=self.input_target.model_condition)
        if self.agent_task_settings:
            from cpn.plugins.api import json_copy
            policy["agent_task_settings"] = json_copy(self.agent_task_settings)
        return policy

    @classmethod
    def from_mapping(cls, value: object) -> "LLMExecutionSelection":
        required_fields = {
            "schema_version", "adapter_kind", "model_condition",
            "adapter_config_path", "timeout_seconds", "max_output_tokens",
            "max_response_bytes",
        }
        legacy_optional_fields = {
            "context_window_tokens", "context_compaction_retained_tokens",
            "runtime", "agent_task_settings"}
        current_fields = {
            "physical_profile", "logical_selection_id", "reasoning_effort",
            "supported_reasoning_efforts", "default_reasoning_effort"}
        if not isinstance(value, Mapping):
            raise LLMExecutionConfigError(
                "LLM execution selection fields are not current")
        version = value.get("schema_version")
        if version not in {SCHEMA_VERSION, LEGACY_SCHEMA_VERSION, REGISTERED_INPUT_HISTORY_SCHEMA_VERSION, REGISTRY_CATALOG_DELIVERY_SCHEMA_VERSION, MCP_SEMANTIC_MIRROR_SCHEMA_VERSION, DELEGATED_LEAF_CAPABILITY_SCHEMA_VERSION}:
            raise LLMExecutionConfigError(
                "LLM execution selection schema_version is unsupported")
        allowed_fields = required_fields | legacy_optional_fields
        if version in {SCHEMA_VERSION, REGISTERED_INPUT_HISTORY_SCHEMA_VERSION, REGISTRY_CATALOG_DELIVERY_SCHEMA_VERSION, MCP_SEMANTIC_MIRROR_SCHEMA_VERSION, DELEGATED_LEAF_CAPABILITY_SCHEMA_VERSION}:
            allowed_fields |= current_fields | {"normal_history_reasoning_replay"}
        if (not required_fields.issubset(value)
                or set(value) - allowed_fields
                or (version in {SCHEMA_VERSION, REGISTERED_INPUT_HISTORY_SCHEMA_VERSION, REGISTRY_CATALOG_DELIVERY_SCHEMA_VERSION, MCP_SEMANTIC_MIRROR_SCHEMA_VERSION, DELEGATED_LEAF_CAPABILITY_SCHEMA_VERSION}
                    and not current_fields.issubset(value))):
            raise LLMExecutionConfigError(
                "LLM execution selection fields are not current")
        adapter_kind = _text(value["adapter_kind"], label="adapter_kind")
        if adapter_kind not in {"external_provider", "local_process"}:
            raise LLMExecutionConfigError("adapter_kind is unsupported")
        selected_history = version == REGISTERED_INPUT_HISTORY_SCHEMA_VERSION
        if selected_history and (adapter_kind != "local_process" or
                not isinstance(value.get("runtime"), Mapping) or
                REGISTERED_INPUT_HISTORY_FIELD not in value["runtime"] or
                value.get("normal_history_reasoning_replay", False) is not False):
            raise LLMExecutionConfigError("v3 selected history requires a private ordinary local-process profile and explicit mode")
        selected_delivery = version == REGISTRY_CATALOG_DELIVERY_SCHEMA_VERSION
        if selected_delivery and (adapter_kind != "local_process" or
                not isinstance(value.get("runtime"), Mapping) or
                REGISTRY_CATALOG_DELIVERY_FIELD not in value["runtime"] or
                value.get("normal_history_reasoning_replay", False) is not False):
            raise LLMExecutionConfigError("v4 registry catalog delivery requires a private ordinary local-process profile and explicit mode")
        selected_mirror = version == MCP_SEMANTIC_MIRROR_SCHEMA_VERSION
        if selected_mirror and (adapter_kind != "local_process" or
                not isinstance(value.get("runtime"), Mapping) or
                MCP_SEMANTIC_MIRROR_FIELD not in value["runtime"] or
                value.get("normal_history_reasoning_replay", False) is not False):
            raise LLMExecutionConfigError("v5 MCP semantic mirror requires a private ordinary local-process profile and explicit mode")
        selected_leaf = version == DELEGATED_LEAF_CAPABILITY_SCHEMA_VERSION
        if selected_leaf and (adapter_kind != "local_process" or
                not isinstance(value.get("runtime"), Mapping) or
                DELEGATED_LEAF_CAPABILITY_FIELD not in value["runtime"] or
                value.get("normal_history_reasoning_replay", False) is not False):
            raise LLMExecutionConfigError("v6 selected delegated leaf requires the private ordinary local-process profile and explicit mode")
        path = Path(_text(
            value["adapter_config_path"], label="adapter_config_path"))
        if not path.is_absolute():
            raise LLMExecutionConfigError(
                "adapter_config_path must be absolute")
        try:
            input_target = LLMInputTarget(
                model_condition=_text(
                    value["model_condition"], label="model_condition"),
                max_output_tokens=_positive(
                    value["max_output_tokens"], label="max_output_tokens"),
                max_response_bytes=_positive(
                    value["max_response_bytes"], label="max_response_bytes"),
                context_window_tokens=(
                    _positive(
                        value["context_window_tokens"],
                        label="context_window_tokens")
                    if "context_window_tokens" in value else None),
                context_compaction_retained_tokens=(
                    _positive(
                        value["context_compaction_retained_tokens"],
                        label="context_compaction_retained_tokens")
                    if "context_compaction_retained_tokens" in value
                    else None),
            )
        except TypeError as exc:
            raise LLMExecutionConfigError(str(exc)) from exc
        physical_profile = None
        logical_selection_id = None
        reasoning_effort = None
        supported_reasoning_efforts: tuple[str, ...] = ()
        default_reasoning_effort = None
        if version in {SCHEMA_VERSION, REGISTERED_INPUT_HISTORY_SCHEMA_VERSION, REGISTRY_CATALOG_DELIVERY_SCHEMA_VERSION, MCP_SEMANTIC_MIRROR_SCHEMA_VERSION, DELEGATED_LEAF_CAPABILITY_SCHEMA_VERSION}:
            physical_profile = _optional_identifier(
                value["physical_profile"], label="physical_profile")
            logical_selection_id = _optional_identifier(
                value["logical_selection_id"],
                label="logical_selection_id")
            if physical_profile is None or logical_selection_id is None:
                raise LLMExecutionConfigError(
                    "profile identities must be safe identifiers")
            reasoning_effort = _optional_identifier(
                value["reasoning_effort"], label="reasoning_effort")
            raw_supported = value["supported_reasoning_efforts"]
            if not isinstance(raw_supported, list):
                raise LLMExecutionConfigError(
                    "supported_reasoning_efforts must be an array")
            supported_reasoning_efforts = tuple(
                _optional_identifier(item, label="supported_reasoning_effort")
                for item in raw_supported)
            if (any(item is None for item in supported_reasoning_efforts)
                    or len(set(supported_reasoning_efforts))
                    != len(supported_reasoning_efforts)):
                raise LLMExecutionConfigError(
                    "supported_reasoning_efforts must contain unique safe identifiers")
            default_reasoning_effort = _optional_identifier(
                value["default_reasoning_effort"],
                label="default_reasoning_effort")
            if supported_reasoning_efforts:
                if (reasoning_effort not in supported_reasoning_efforts
                        or default_reasoning_effort
                        not in supported_reasoning_efforts):
                    raise LLMExecutionConfigError(
                        "reasoning effort selection/default is unsupported")
            elif (reasoning_effort is not None
                    or default_reasoning_effort is not None):
                raise LLMExecutionConfigError(
                    "reasoning effort metadata is inconsistent")
        replay = value.get("normal_history_reasoning_replay", False)
        if type(replay) is not bool or (replay and adapter_kind != "external_provider"):
            raise LLMExecutionConfigError(
                "normal history reasoning replay requires a boolean external-provider policy")
        return cls(
            input_target=input_target,
            adapter_kind=adapter_kind,
            adapter_config_path=path,
            timeout_seconds=_positive(
                value["timeout_seconds"], label="timeout_seconds"),
            runtime_policy=runtime_policy_from_document(value.get("runtime"),
                    allow_registered_input_history=selected_history or selected_delivery or selected_mirror or selected_leaf,
                    allow_registry_catalog_delivery=selected_delivery or selected_mirror or selected_leaf,
                    allow_mcp_semantic_mirror=selected_mirror or selected_leaf,
                    allow_delegated_leaf_capability=selected_leaf),
            physical_profile=physical_profile,
            logical_selection_id=logical_selection_id,
            reasoning_effort=reasoning_effort,
            supported_reasoning_efforts=tuple(
                item for item in supported_reasoning_efforts
                if item is not None),
            default_reasoning_effort=default_reasoning_effort,
            normal_history_reasoning_replay=replay,
            agent_task_settings=_agent_task_settings(
                value.get("agent_task_settings", {})),
        )


def normal_history_reasoning_replay_from_policy(
        policy: Mapping[str, object], *, model_condition: str) -> bool:
    """Read HOST opt-in from one exact registered Chat route, never model hints.

    Absence preserves normal history's legacy behavior. Delegated history has
    its own existing replay behavior and does not consult this policy.
    """
    replay = policy.get("normal_history_reasoning_replay", False)
    if type(replay) is not bool:
        raise LLMExecutionConfigError(
            "normal_history_reasoning_replay must be a boolean")
    if not replay:
        return False
    routes = policy.get("route_provenance", policy.get("routes"))
    if (not isinstance(model_condition, str) or not model_condition
            or policy.get("adapter_kind") != "external_provider"
            or not isinstance(routes, list) or len(routes) != 1
            or not isinstance(routes[0], Mapping)
            or routes[0].get("protocol") != "openai_chat_completions/v1"
            or routes[0].get("outbound_model") != model_condition):
        raise LLMExecutionConfigError(
            "normal history reasoning replay requires one exact Chat route/model")
    # Both full private selection and reduced registered identity reach this
    # original helper. Only the explicitly selected private v4 Chat SSE
    # contract excludes provider-specific reasoning replay.
    profile = policy.get("adapter_profile")
    if (isinstance(profile, Mapping)
            and profile.get("config_schema_version")
            == "external_provider_adapter_config/v4"):
        options = profile.get("request_options")
        if (isinstance(options, Mapping)
                and options.get("stream_completion_mode") == "openai_chat_sse_v1"):
            raise LLMExecutionConfigError(
                "optional OpenAI Chat stream does not support provider-specific reasoning replay")
    return True


def load_llm_execution_selection(path: Path) -> LLMExecutionSelection:
    if not isinstance(path, Path):
        raise TypeError("LLM execution config path must be pathlib.Path")
    try:
        document: Any = json.loads(path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LLMExecutionConfigError(
            "LLM execution selection is unavailable or invalid") from exc
    if isinstance(document, Mapping):
        raw_adapter_path = document.get("adapter_config_path")
        if isinstance(raw_adapter_path, str):
            adapter_path = Path(raw_adapter_path).expanduser()
            if not adapter_path.is_absolute():
                if (document.get("schema_version") in {SCHEMA_VERSION, REGISTERED_INPUT_HISTORY_SCHEMA_VERSION, REGISTRY_CATALOG_DELIVERY_SCHEMA_VERSION, MCP_SEMANTIC_MIRROR_SCHEMA_VERSION, DELEGATED_LEAF_CAPABILITY_SCHEMA_VERSION}
                        and re.fullmatch(
                            r"\.\./adapters/[a-z0-9][a-z0-9._-]*\.json",
                            raw_adapter_path) is None):
                    raise LLMExecutionConfigError(
                        "current adapter_config_path relative layout is invalid")
                document = dict(document)
                document["adapter_config_path"] = str(
                    (path.resolve().parent / adapter_path).resolve())
    return LLMExecutionSelection.from_mapping(document)


__all__ = [
    "LEGACY_SCHEMA_VERSION", "LLMExecutionConfigError",
    "LLMExecutionSelection", "SCHEMA_VERSION",
    "load_llm_execution_selection",
]


@dataclass(frozen=True, slots=True, init=False)
class RegisteredLLMExecutionSelection:
    """Path-less public selection. Identity is consistency data, never a grant.

    The owner must connect it to fresh registered material at every submission.
    No private path, environment lookup, port, audit, or resolver is used here.
    """
    _identity_bytes: bytes

    def __init__(self, *, contract, policy, bindings, observations):
        from cpn.rpnh.public_material_contracts import canonical, verified_policy_identity
        object.__setattr__(self, '_identity_bytes', canonical(
            verified_policy_identity(contract, policy, bindings, observations)))

    @property
    def public_identity(self):
        from cpn.rpnh.public_material_contracts import decode
        return decode(self._identity_bytes, canonical_required=True)

    def as_registry_policy(self): return self.public_identity['policy']

    @property
    def input_target(self):
        policy = self.as_registry_policy()
        return LLMInputTarget(**{key: policy[key] for key in (
            'model_condition', 'max_output_tokens', 'max_response_bytes',
            'context_window_tokens', 'context_compaction_retained_tokens')})

    @property
    def runtime_policy(self):
        return runtime_policy_from_document(self.as_registry_policy()['runtime'])

    @property
    def adapter_kind(self): return 'external_provider'
    @property
    def timeout_seconds(self): return self.as_registry_policy()['timeout_seconds']
    @property
    def reasoning_effort(self): return self.as_registry_policy()['reasoning_effort']
    @property
    def supported_reasoning_efforts(self): return tuple(self.as_registry_policy()['supported_reasoning_efforts'])
    @property
    def default_reasoning_effort(self): return self.as_registry_policy()['default_reasoning_effort']
    @property
    def physical_profile(self): return self.as_registry_policy()['physical_profile_id']
    @property
    def logical_selection_id(self): return self.as_registry_policy()['selection_id']
