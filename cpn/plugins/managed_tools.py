"""Managed provider tools backed by explicitly selected native plugins.

The immutable catalog projects only an explicit allowlist. Invocation is an
owner-bound service over an arbitrary admitted caller operation; it does not
pretend that caller is a native-plugin component firing.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import json
from concurrent.futures import Future
from threading import RLock
import pickle
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from .api import (
    PluginError, ResourceView, canonical, frozen, json_copy, symbol, validate, version,
)
from .catalog import BoundPlugin, PluginCatalog
from .host import capability_value


LEGACY_CATALOG_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_catalog/v1"
LEGACY_INVOCATION_PROTOCOL = "rpnh/managed_native_plugin_tool_invocation/v1"
LEGACY_RECEIPT_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_receipt/v1"
LEGACY_RESULT_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_result/v1"
CATALOG_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_catalog/v2"
INVOCATION_PROTOCOL = "rpnh/managed_native_plugin_tool_invocation/v2"
RECEIPT_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_receipt/v2"
RESULT_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_result/v2"
VERSIONED_CATALOG_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_catalog/v3"
VERSIONED_INVOCATION_PROTOCOL = "rpnh/managed_native_plugin_tool_invocation/v3"
VERSIONED_RECEIPT_SCHEMA_VERSION = "rpnh/managed_native_plugin_tool_receipt/v3"


class ManagedPluginInvocationConflict(PluginError):
    """A durable call identity was reused with different exact material."""


class ManagedPluginInvocationReconciliationRequired(PluginError):
    """A durable managed call requires owner reconciliation, never replay."""

    def __init__(self, message: str, *, evidence: Mapping[str, Any] | None = None) -> None:
        self.evidence = None if evidence is None else json_copy(evidence)
        super().__init__(message)


class ManagedPluginInvocationFailed(PluginError):
    """A managed invocation has a durable failed terminal state."""

    def __init__(self, code: str, *, evidence: Mapping[str, Any] | None = None) -> None:
        self.code = code
        self.evidence = None if evidence is None else json_copy(evidence)
        super().__init__(f"managed native plugin execution failed: {code}")


@dataclass(frozen=True, slots=True)
class ManagedToolSelector:
    """One provider-visible name mapped to one exact plugin selector."""

    name: str
    selector: str
    description: str | None = None
    input_schema: Mapping[str, Any] | None = None
    descriptor_revision: str | None = None

    def __post_init__(self) -> None:
        symbol(self.name)
        if self.descriptor_revision is not None:
            version(self.descriptor_revision)
        if not isinstance(self.selector, str) or self.selector.count("/") != 1:
            raise PluginError(
                "managed tool selector must be plugin_name/operation_name")
        if (self.description is not None
                and (not isinstance(self.description, str)
                     or not self.description.strip())):
            raise PluginError("managed tool description override must be nonempty text")
        if self.input_schema is not None:
            if not isinstance(self.input_schema, Mapping):
                raise PluginError("managed tool input override must be a JSON schema")
            from jsonschema import Draft7Validator
            from jsonschema.exceptions import SchemaError
            schema = json_copy(self.input_schema)
            try:
                Draft7Validator.check_schema(schema)
            except SchemaError as exc:
                raise PluginError("managed tool input override is not a valid schema") from exc
            if schema.get("type") != "object":
                raise PluginError("managed tools require an object input schema")


@dataclass(frozen=True, slots=True)
class ManagedToolDeclaration:
    """Immutable provider and Registry declaration for one managed tool."""

    name: str
    selector: str
    description: str
    input_schema: Mapping[str, Any]
    output_schema: Mapping[str, Any]
    effect: str
    max_result_bytes: int
    protocol_version: str
    registration_key: str
    identity: Mapping[str, Any]
    contracts: Mapping[str, Any]

    def provider_declaration(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": json_copy(self.input_schema),
            },
        }

    def document(self) -> dict[str, Any]:
        document = {
            **self.provider_declaration(),
            "selector": self.selector,
            "output_schema": json_copy(self.output_schema),
            "registration": {
                "key": self.registration_key,
                "identity": json_copy(self.identity),
                "contracts": json_copy(self.contracts),
            },
        }
        if self.protocol_version in {"v2", "v3"}:
            document.update(
                effect=self.effect,
                max_result_bytes=self.max_result_bytes)
        return document


def _allowlist_rows(
    allowlist: Iterable[ManagedToolSelector | tuple[str, str] | str]
    | Mapping[str, Any],
) -> tuple[ManagedToolSelector, ...]:
    source: Iterable[ManagedToolSelector | tuple[str, str] | str]
    if isinstance(allowlist, Mapping):
        expanded = []
        for name, value in allowlist.items():
            if isinstance(value, str):
                expanded.append((name, value))
            elif isinstance(value, Mapping) and set(value).issubset({
                    "selector", "description", "input_schema", "descriptor_revision"}):
                expanded.append(ManagedToolSelector(
                    name, value.get("selector"), value.get("description"),
                    value.get("input_schema"), value.get("descriptor_revision")))
            else:
                raise PluginError(
                    "managed tool mapping values require an exact selector declaration")
        source = tuple(expanded)
    else:
        source = allowlist
    if isinstance(source, (str, bytes)):
        raise PluginError("managed tool allowlist must be an explicit collection")
    try:
        values = tuple(source)
    except TypeError as exc:
        raise PluginError("managed tool allowlist must be iterable") from exc
    rows: list[ManagedToolSelector] = []
    for value in values:
        if isinstance(value, ManagedToolSelector):
            row = value
        elif isinstance(value, str):
            if value.count("/") != 1:
                raise PluginError(
                    "managed tool selector must be plugin_name/operation_name")
            row = ManagedToolSelector(value.split("/", 1)[1], value)
        elif (isinstance(value, tuple) and len(value) == 2
              and all(isinstance(item, str) for item in value)):
            row = ManagedToolSelector(value[0], value[1])
        else:
            raise PluginError(
                "managed tool allowlist entries require a name and exact selector")
        rows.append(row)
    return tuple(rows)


@dataclass(frozen=True, slots=True, init=False)
class ManagedPluginToolCatalog:
    """Immutable allowlist projection of a selected :class:`PluginCatalog`."""

    plugin_catalog_digest: str | None
    plugin_catalog_identity: Mapping[str, Any] | None
    protocol_version: str
    tools: tuple[ManagedToolDeclaration, ...]
    _bindings: Mapping[str, tuple[BoundPlugin, Any]] = field(
        repr=False, compare=False)
    _legacy_declarations: Mapping[str, ManagedToolDeclaration] = field(
        repr=False, compare=False)

    def __init__(
        self,
        plugin_catalog: PluginCatalog,
        allowlist: Iterable[ManagedToolSelector | tuple[str, str] | str]
        | Mapping[str, Any],
        *, admitted_effects: Iterable[str] = ("pure",),
        protocol_version: str = "v2",
    ) -> None:
        if not isinstance(plugin_catalog, PluginCatalog):
            raise PluginError("managed tools require an exact PluginCatalog")
        if protocol_version not in {"v1", "v2", "v3"}:
            raise PluginError("managed tool protocol version is unsupported")
        if plugin_catalog.versioned != (protocol_version == "v3"):
            raise PluginError("managed protocol and plugin identity versions must agree")
        rows = _allowlist_rows(allowlist)
        try:
            effects = tuple(admitted_effects)
        except TypeError as exc:
            raise PluginError("managed admitted effects must be an explicit collection") from exc
        if (not effects or len(set(effects)) != len(effects)
                or any(effect not in {
                    "pure", "external_read", "external_write"}
                       for effect in effects)):
            raise PluginError("managed admitted effects are invalid")
        names = tuple(row.name for row in rows)
        selectors = tuple(row.selector for row in rows)
        if len(set(names)) != len(names):
            raise PluginError("managed provider-visible tool names must be unique")
        if len(set(selectors)) != len(selectors):
            raise PluginError("managed plugin selectors must be unique")

        declarations: list[ManagedToolDeclaration] = []
        bindings: dict[str, tuple[BoundPlugin, Any]] = {}
        legacy_declarations: dict[str, ManagedToolDeclaration] = {}
        for row in rows:
            if (row.descriptor_revision is not None) != (protocol_version == "v3"):
                raise PluginError("versioned managed descriptors require an explicit revision")
            plugin, operation = plugin_catalog.resolve(row.selector)
            if operation.effect not in effects:
                raise PluginError(
                    "managed tool effect was not explicitly admitted")
            if operation.input_schema.get("type") != "object":
                raise PluginError("managed tools require an object input schema")
            operation_key = plugin_catalog.operation_key(row.selector)
            if (protocol_version == "v1"
                    and (operation.effect != "pure"
                         or row.description is not None
                         or row.input_schema is not None)):
                raise PluginError(
                    "legacy managed v1 supports only the exact pure plugin descriptor")
            input_schema = (
                operation.input_schema if row.input_schema is None
                else row.input_schema)
            description = (
                operation.description if row.description is None
                else row.description)
            descriptor_digest = None
            if protocol_version != "v3":
                descriptor_digest = hashlib.sha256(canonical({
                    "name": row.name,
                    "description": description,
                    "input_schema": input_schema,
                })).hexdigest()

            def declaration(version: str) -> ManagedToolDeclaration:
                legacy = version == "v1"
                versioned = version == "v3"
                selected_description = (
                    operation.description if legacy else description)
                selected_input = (
                    operation.input_schema if legacy else input_schema)
                managed_binding = {
                    "selector": row.selector,
                    "plugin_name": plugin.definition.name,
                    "plugin_version": plugin.definition.version,
                    **plugin.identity_fields(),
                    "operation": operation.descriptor(),
                    **({"binding_descriptor": plugin.descriptor()} if versioned else {}),
                    **({} if legacy else {
                        "capability": capability_value(plugin, operation),
                    }),
                }
                registration_key = (
                    f"{operation_key}/managed-tool/v1/{row.name}"
                    if legacy else
                    f"{operation_key}/managed-tool/v2/{row.name}/"
                    f"{descriptor_digest}")
                if versioned:
                    registration_key = (
                        f"{operation_key}/managed-tool/v3/{row.name}/"
                        f"{row.descriptor_revision}")
                identity = {
                    "implementation_id": "rpnh.managed_native_plugin_tool",
                    "revision": version,
                    **({"descriptor_revision": row.descriptor_revision} if versioned else {}),
                    "provider_name": row.name,
                    "selector": row.selector,
                    "plugin_version": plugin.definition.version,
                    **plugin.identity_fields(),
                    **plugin_catalog.identity_fields(),
                    **({} if legacy else {"effect": operation.effect}),
                }
                contracts = {
                    "invocation_protocol": (
                        LEGACY_INVOCATION_PROTOCOL
                        if legacy else VERSIONED_INVOCATION_PROTOCOL
                        if versioned else INVOCATION_PROTOCOL),
                    "provider_name": row.name,
                    "selector": row.selector,
                    **plugin_catalog.identity_fields(),
                    "managed_plugin": managed_binding,
                    **({"provider_description": selected_description,
                        "descriptor_revision": row.descriptor_revision} if versioned else {}),
                    "input_schema": json_copy(selected_input),
                    "output_schema": json_copy(operation.output_schema),
                    **({} if legacy else {
                        "effect": operation.effect,
                        "max_result_bytes": operation.max_result_bytes,
                    }),
                }
                return ManagedToolDeclaration(
                    name=row.name,
                    selector=row.selector,
                    description=selected_description,
                    input_schema=frozen(selected_input),
                    output_schema=frozen(operation.output_schema),
                    effect=operation.effect,
                    max_result_bytes=operation.max_result_bytes,
                    protocol_version=version,
                    registration_key=registration_key,
                    identity=frozen(identity),
                    contracts=frozen(contracts),
                )

            current = declaration(protocol_version)
            declarations.append(current)
            if (protocol_version == "v2" and operation.effect == "pure"
                    and row.description is None and row.input_schema is None):
                legacy_declarations[row.name] = declaration("v1")
            bindings[row.name] = (plugin, operation)

        object.__setattr__(self, "plugin_catalog_digest",
            None if plugin_catalog.versioned else plugin_catalog.digest)
        object.__setattr__(self, "plugin_catalog_identity",
            frozen(plugin_catalog.catalog_identity) if plugin_catalog.versioned else None)
        object.__setattr__(self, "protocol_version", protocol_version)
        object.__setattr__(self, "tools", tuple(declarations))
        object.__setattr__(self, "_bindings", MappingProxyType(bindings))
        object.__setattr__(
            self, "_legacy_declarations",
            MappingProxyType(legacy_declarations))

    @property
    def provider_declarations(self) -> tuple[dict[str, Any], ...]:
        return tuple(tool.provider_declaration() for tool in self.tools)

    def declaration(self, name: str) -> ManagedToolDeclaration:
        for declaration in self.tools:
            if declaration.name == name:
                return declaration
        raise PluginError("tool name is outside the managed plugin allowlist")

    def legacy_declaration(self, name: str) -> ManagedToolDeclaration:
        try:
            return self._legacy_declarations[name]
        except KeyError as exc:
            raise PluginError(
                "tool has no exact legacy managed v1 declaration") from exc

    def declaration_for_registration_key(
            self, registration_key: str) -> ManagedToolDeclaration:
        declarations = (*self.tools, *self._legacy_declarations.values())
        for declaration in declarations:
            if declaration.registration_key == registration_key:
                return declaration
        raise PluginError("registration key is outside the managed plugin catalog")

    def registration_declarations(
            self, *, include_legacy: bool = False,
    ) -> tuple[ManagedToolDeclaration, ...]:
        return self.tools + (
            tuple(self._legacy_declarations.values())
            if include_legacy else ())

    def binding(self, name: str) -> tuple[BoundPlugin, Any]:
        self.declaration(name)
        return self._bindings[name]

    def identity_fields(self) -> dict[str, Any]:
        if self.protocol_version == "v3":
            return {"plugin_catalog_identity": json_copy(self.plugin_catalog_identity)}
        return {"plugin_catalog_digest": self.plugin_catalog_digest}

    def document(self) -> dict[str, Any]:
        return {
            "schema_version": (
                LEGACY_CATALOG_SCHEMA_VERSION
                if self.protocol_version == "v1" else
                VERSIONED_CATALOG_SCHEMA_VERSION if self.protocol_version == "v3"
                else CATALOG_SCHEMA_VERSION),
            **self.identity_fields(),
            "tools": [tool.document() for tool in self.tools],
        }


@dataclass(frozen=True, slots=True)
class _RegisteredManagedTool:
    name: str
    plugin_catalog_digest: str | None
    registration_key: str
    plugin_catalog_identity: Mapping[str, Any] | None = None

    def __call__(self, *, service: "ManagedPluginInvocationService",
                 execution: Any, call_id: str, arguments: Mapping[str, Any],
                 interruption_requested=None) -> Mapping[str, Any]:
        if (not isinstance(service, ManagedPluginInvocationService)
                or service.catalog.plugin_catalog_digest
                != self.plugin_catalog_digest
                or canonical(service.catalog.plugin_catalog_identity)
                != canonical(self.plugin_catalog_identity)):
            raise PluginError(
                "managed invocation service differs from registered catalog")
        return service.invoke(
            self.name, execution=execution, call_id=call_id,
            arguments=arguments,
            interruption_requested=interruption_requested,
            registration_key=self.registration_key)


class ManagedPluginToolAdapter:
    """Register the immutable managed-tool declarations with a HOST Registry."""

    def __init__(self, catalog: ManagedPluginToolCatalog) -> None:
        if not isinstance(catalog, ManagedPluginToolCatalog):
            raise TypeError("managed plugin adapter requires its immutable catalog")
        self.catalog = catalog

    def register(
            self, registration: Any, *, registration_keys=None,
            include_legacy: bool = False,
    ) -> None:
        register = getattr(registration, "register_tool", None)
        if not callable(register):
            raise TypeError("managed tools require a Registry Registration")
        available = self.catalog.registration_declarations(
            include_legacy=include_legacy)
        selected = (
            {tool.registration_key for tool in available}
            if registration_keys is None else set(registration_keys))
        if selected - {tool.registration_key for tool in available}:
            raise PluginError("managed registration selection is outside the catalog")
        for declaration in available:
            if declaration.registration_key not in selected:
                continue
            register(
                declaration.registration_key,
                _RegisteredManagedTool(
                    declaration.name, self.catalog.plugin_catalog_digest,
                    declaration.registration_key, self.catalog.plugin_catalog_identity),
                identity=declaration.identity,
                contracts=declaration.contracts,
            )


def _resource_ref_payload(ref: Any) -> dict[str, str]:
    return {
        "resource_id": str(ref.resource_id),
        "resource_version_id": str(ref.resource_version_id),
    }


@dataclass(frozen=True, slots=True)
class _LeafManagedScope:
    """Internal exact child attempt member, never a provider-selected key.

    The owning delegation gateway constructs this from its real parent action,
    prepared neutral call and registered response; it is not a tool argument.
    """
    parent_action_ref: Any
    child_session_id: str
    invocation_ref: Any
    attempt_ref: Any
    local_sequence: int
    ordinal: int
    raw_call_id: str

    def document(self):
        from cpn.rpnh.registry.strict_contracts import ref_payload
        from cpn.rpnh.registry.models import VersionRef
        for ref, kind in ((self.parent_action_ref, "agent_action/v2"),
                          (self.invocation_ref, "llm_invocation_spec/v1"),
                          (self.attempt_ref, "llm_invocation_attempt/v1")):
            if not isinstance(ref, VersionRef) or ref.entity_type != kind:
                raise PluginError("selected leaf lacks exact member identity")
        from cpn.rpnh.registry.identities import TypedId
        try:
            parsed = TypedId.parse(self.child_session_id, expected="delegated_leaf_session")
        except (TypeError, ValueError) as exc:
            raise PluginError("selected leaf lacks canonical session identity") from exc
        if (type(self.local_sequence) is not int or self.local_sequence < 0
                or type(self.ordinal) is not int or self.ordinal < 0
                or not isinstance(self.raw_call_id, str)
                or not self.raw_call_id.strip() or len(self.raw_call_id) > 512):
            raise PluginError("selected leaf lacks a bounded original call member")
        return {"parent_action_ref": ref_payload(self.parent_action_ref),
                "child_session_id": str(parsed),
                "llm_invocation_ref": ref_payload(self.invocation_ref),
                "llm_invocation_attempt_ref": ref_payload(self.attempt_ref),
                "local_sequence": self.local_sequence, "ordinal": self.ordinal,
                "raw_call_id": self.raw_call_id}

    def member_key(self):
        self.document()
        # Typed IDs' value components avoid ambiguity from their kind separator.
        return ":".join((self.parent_action_ref.version_id.value,
                         self.child_session_id.split(":", 1)[1],
                         self.invocation_ref.version_id.value,
                         self.attempt_ref.version_id.value,
                         str(self.local_sequence), str(self.ordinal)))

    def worker_id(self):
        # A leaf member is scoped by the neutral attempt, never by caller raw ID.
        return "delegated-leaf:" + self.member_key()


def managed_call_receipt_refs(caller_execution_ref, caller_firing_ref, call_id,
                              *, _leaf_scope=None):
    """Original receipt identities, also used to verify settled projections.

    This pure identity calculation grants no execution or read permission.
    """
    from cpn.rpnh.registry.publication import _stable_id
    from cpn.rpnh.registry.resources import ResourceVersionRef
    if _leaf_scope is None:
        key = (f"managed-plugin:{caller_execution_ref.version_id}:"
               f"{caller_firing_ref.version_id}:{call_id}")
    else:
        if type(_leaf_scope) is not _LeafManagedScope or call_id != _leaf_scope.worker_id():
            raise PluginError("selected leaf receipt lacks exact internal member")
        # Separate domain even if an ordinary provider chooses the same raw text.
        key = (f"managed-plugin-leaf:{caller_execution_ref.version_id}:"
               f"{caller_firing_ref.version_id}:{_leaf_scope.member_key()}")
    logical = _stable_id("resource", key)
    return key, {
        phase: ResourceVersionRef(logical, _stable_id("resource_version", key, phase))
        for phase in ("started", "returned", "failed", "outcome_unknown")}


@dataclass(frozen=True, slots=True)
class PreparedManagedInvocation:
    """Owner-authorized worker data. Contains no Registry or execution handle."""

    receipt_key: str
    receipt_material: bytes
    started_receipt: bytes
    started_receipt_ref: Mapping[str, str]
    packet: bytes
    handler: Any
    environment_names: tuple[str, ...]
    timeout_seconds: float
    effect: str
    protocol_version: str
    account_selection: Any = None
    account_scope: Any = None
    account_resolver: Any = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class ManagedInvocationObservation:
    """Observe an existing dispatch outside the owner; never dispatch it again."""

    future: Future


@dataclass(frozen=True, slots=True)
class ManagedWorkerCompletion:
    output: Any = None
    error_code: str | None = None
    may_have_executed: bool = True
    observation_lost: bool = False
    protocol_code: int | None = None


def execute_prepared_invocation(prepared: PreparedManagedInvocation, *, cancelled):
    """Worker-only execution. Terminal validation/publication belong to finish."""
    from .worker import WorkerFailure, execute_worker
    from .account_credentials import AccountCredentialError, resolve_account_fd
    try:
        if cancelled():
            return ManagedWorkerCompletion(
                error_code="cancelled_before_start", may_have_executed=False)
        worker_arguments = {
            "environment_names": prepared.environment_names,
            "timeout_seconds": prepared.timeout_seconds, "cancelled": cancelled}
        if prepared.account_resolver is None:
            output = execute_worker(prepared.handler, pickle.loads(prepared.packet),
                **worker_arguments)
        else:
            with resolve_account_fd(prepared.account_selection, prepared.account_scope,
                    prepared.account_resolver) as credential:
                output = execute_worker(prepared.handler, pickle.loads(prepared.packet),
                    account_credential=credential, **worker_arguments)
        return ManagedWorkerCompletion(output=output)
    except AccountCredentialError as exc:
        return ManagedWorkerCompletion(error_code=exc.code, may_have_executed=False)
    except WorkerFailure as exc:
        return ManagedWorkerCompletion(
            error_code=exc.code, may_have_executed=exc.may_have_executed,
            observation_lost=exc.observation_lost,
            protocol_code=exc.protocol_code)
    except Exception:
        return ManagedWorkerCompletion(
            error_code="worker_observation_lost", observation_lost=True)


@dataclass
class _ActiveManagedInvocation:
    future: Future = field(default_factory=Future)
    material: bytes | None = None
    prepared: PreparedManagedInvocation | None = None
    execution: Any = None
    declaration: Any = None
    arguments: Any = None
    refs: Any = None
    call_id: str = ""
    leaf_scope: _LeafManagedScope | None = None


@dataclass
class _ManagedInvocationCoordinator:
    # Derived in-process duplicate observation only. Durable receipts and
    # original Registry/PN checks remain the authority for admission.
    lock: Any = field(default_factory=RLock)
    calls: dict[tuple[int, str], _ActiveManagedInvocation] = field(default_factory=dict)


@dataclass(frozen=True)
class _SelectedPreclaimSource:
    # Attached only to the actual original direct-gate exception. No general
    # exception-code recognition, persistent journal, or caller-supplied grant.
    token: object
    error: BaseException
    member_scope: tuple
    receipt_key: str
    receipt_material: bytes
    code: str


class ManagedPluginInvocationService:
    """Owner-bound durable execution service for managed native-plugin tools.

    The started receipt is a durable single-dispatch authorization. A crash
    after external worker dispatch but before a terminal receipt intentionally
    requires reconciliation; this contract does not claim physical exactly-once
    execution across such a crash.
    """

    # One RunOwner/core is process-exclusive. Services reconstructed over that
    # same live owner still share this small coordinator, so a duplicate
    # observer gets the active executor's Future instead of misclassifying its
    # durable started receipt as executor loss. Waiting is outside new owner APIs.
    _coordinator_creation_lock = RLock()

    @classmethod
    def _coordinator_for(cls, core):
        # No Registry I/O or executor runs under this short process-wide lock.
        # Attaching to the core avoids a global map retaining active executions
        # (which can themselves reference their core) indefinitely.
        with cls._coordinator_creation_lock:
            coordinator = getattr(core, "_managed_invocation_coordinator", None)
            if coordinator is None:
                coordinator = _ManagedInvocationCoordinator()
                core._managed_invocation_coordinator = coordinator
            return coordinator

    def __init__(self, owner: Any, kernel: Any, repository: Any,
                 catalog: ManagedPluginToolCatalog, *,
                 account_resolvers: Mapping[str, Any] | None = None) -> None:
        from cpn.rpnh.run import RunOwner
        from cpn.rpnh.registry.operation_repository import (
            RegistryOperationAuthorityRepository,
        )
        from cpn.rpnh.registry.resource_service import _ResourceServiceKernel
        if (not isinstance(owner, RunOwner)
                or not isinstance(kernel, _ResourceServiceKernel)
                or not isinstance(repository, RegistryOperationAuthorityRepository)
                or not isinstance(catalog, ManagedPluginToolCatalog)):
            raise TypeError(
                "managed invocation service requires one owner/kernel/repository/catalog")
        if (getattr(kernel, "_ResourceServiceKernel__core", None) is not owner._core
                or getattr(repository,
                    "_RegistryOperationAuthorityRepository__core", None)
                is not owner._core
                or getattr(repository,
                    "_RegistryOperationAuthorityRepository__kernel", None)
                is not kernel):
            raise TypeError(
                "managed invocation service must use the owner's exact repository")
        self.owner = owner
        self.core = owner._core
        coordinator = self._coordinator_for(self.core)
        self._active_lock = coordinator.lock
        self._active_calls = coordinator.calls
        self.kernel = kernel
        self.repository = repository
        self.catalog = catalog
        from .account_credentials import InstalledAccountResolver
        if account_resolvers is not None and not isinstance(account_resolvers, Mapping):
            raise TypeError("account resolvers require an explicit HOST mapping")
        resolvers = dict(account_resolvers or {})
        for name, resolver in resolvers.items():
            declaration = catalog.declaration(name)
            plugin, _operation = catalog.binding(name)
            if (declaration.protocol_version != "v3"
                    or type(resolver) is not InstalledAccountResolver
                    or plugin.environment):
                raise PluginError("account tools require versioned bindings and no ambient environment")
        self.account_resolvers = MappingProxyType(resolvers)
        self._selected_preclaim_token = object()

    def _enter_active_call(self, key: str):
        active_key = (id(self.core), key)
        with self._active_lock:
            active = self._active_calls.get(active_key)
            if active is not None:
                return active, False
            active = _ActiveManagedInvocation()
            # Observers cannot cancel a dispatched owner's terminal publication.
            active.future.set_running_or_notify_cancel()
            self._active_calls[active_key] = active
            return active, True

    def _leave_active_call(self, key: str, active) -> None:
        with self._active_lock:
            if self._active_calls.get((id(self.core), key)) is active:
                self._active_calls.pop((id(self.core), key))

    def _authorize(self, execution: Any, declaration: ManagedToolDeclaration):
        from cpn.rpnh.executable_net import load_compiled_net
        from cpn.rpnh.registry.operation_execution import verify_operation_execution
        from cpn.rpnh.registry.operations import OperationAuthorityError
        from cpn.rpnh.registry.publication import _resource_from_payload

        execution = verify_operation_execution(
            self.core, self.kernel, self.repository, execution)
        # Verification checks the durable lease but returns the supplied wrapper.
        # Consume current Registry inputs/context, never wrapper projections.
        from cpn.rpnh.registry.operations import hydrate_operation_authority
        supplied = execution.operation
        current = hydrate_operation_authority(self.repository,
            input_plan=supplied.input_plan,
            petri_inputs=tuple(item.artifact for item in supplied.inputs))
        execution = replace(execution, operation=current)
        operation = execution.operation
        if declaration.registration_key not in operation.spec.allowed_tool_ids:
            raise OperationAuthorityError(
                "managed tool is outside this caller operation's declared tools")
        binding = self.kernel._exact_object(
            operation.transition.binding_ref,
            expected_type="executable_transition_binding/v1")
        source = _resource_from_payload(
            binding.metadata["declaration_resource_ref"])
        compiled = load_compiled_net(json.loads(
            self.kernel._read_firing_registered(
                operation.canonical.context, source)))
        declared = next(
            item for item in compiled.operations
            if item.operation_id == operation.spec.operation_id)
        if tuple(sorted(declared.declaration.tools)) != operation.spec.allowed_tool_ids:
            raise OperationAuthorityError(
                "managed caller tool inventory differs from admitted operation")
        registered = self.owner.registration.declaration(
            "tool", declaration.registration_key)
        expected = {
            "kind": "tool",
            "key": declaration.registration_key,
            "identity": json_copy(declaration.identity),
            "contracts": json_copy(declaration.contracts),
        }
        implementation = self.owner.registration.resolve(
            "tool", declaration.registration_key)
        if (canonical(registered) != canonical(expected)
                or canonical(compiled.registrations["tool"].get(
                    declaration.registration_key)) != canonical(registered)
                or not isinstance(implementation, _RegisteredManagedTool)
                or implementation.name != declaration.name
                or implementation.registration_key
                != declaration.registration_key
                or implementation.plugin_catalog_digest
                != self.catalog.plugin_catalog_digest
                or canonical(implementation.plugin_catalog_identity)
                != canonical(self.catalog.plugin_catalog_identity)):
            raise OperationAuthorityError(
                "managed tool differs from exact HOST registration")
        return execution

    def _call_material(self, execution: Any, declaration: ManagedToolDeclaration,
                       call_id: str, arguments: Mapping[str, Any], *, leaf_scope=None) -> dict[str, Any]:
        from cpn.rpnh.registry.strict_contracts import ref_payload
        context = execution.operation.canonical.context
        return {
            "schema_version": (
                LEGACY_RECEIPT_SCHEMA_VERSION
                if declaration.protocol_version == "v1" else
                VERSIONED_RECEIPT_SCHEMA_VERSION if declaration.protocol_version == "v3"
                else RECEIPT_SCHEMA_VERSION),
            "caller_execution_ref": ref_payload(
                execution.operation_execution_lease_ref),
            "caller_firing_ref": ref_payload(
                execution.operation.firing.transition_firing_ref),
            "call_id": call_id,
            **({"leaf_scope": leaf_scope.document()} if leaf_scope is not None else {}),
            "registration": {
                "key": declaration.registration_key,
                "identity": json_copy(declaration.identity),
                "contracts": json_copy(declaration.contracts),
            },
            "selector": declaration.selector,
            **self.catalog.identity_fields(),
            **({"binding_identity": json_copy(declaration.identity["binding_identity"])}
               if declaration.protocol_version == "v3" else
               {"binding_digest": declaration.identity["binding_digest"]}),
            **({"account_selection": self.account_resolvers[declaration.name].selection.to_dict()}
               if declaration.name in self.account_resolvers else {}),
            "arguments": json_copy(arguments),
            "producer_invocation_ref": ref_payload(context.invocation_ref),
        }

    def _refs(self, execution: Any, call_id: str, *, leaf_scope=None):
        return managed_call_receipt_refs(execution.operation_execution_lease_ref,
            execution.operation.firing.transition_firing_ref, call_id,
            _leaf_scope=leaf_scope)

    def _read_receipt(self, execution: Any, key: str, ref: Any,
                      phase: str) -> dict[str, Any] | None:
        from cpn.rpnh.registry.strict_contracts import ref_payload
        row = self.core.event_store.object_row(ref.resource_version_id)
        if row is None:
            return None
        prepared = self.core.get_version(ref.resource_version_id)
        context = execution.operation.canonical.context
        metadata = prepared.metadata
        if (prepared.object_type != "resource_version/v1"
                or prepared.logical_id != ref.resource_id
                or metadata.get("producer_ref") != ref_payload(
                    context.invocation_ref)
                or metadata.get("lifetime_ref") != ref_payload(
                    execution.operation_execution_lease_ref)
                or metadata.get("descriptors") != {
                    "managed_plugin_call": key, "phase": phase}):
            raise ManagedPluginInvocationConflict(
                "managed invocation receipt differs from exact caller provenance")
        try:
            payload = self.core.object_store.read_registered(prepared)
            document = json.loads(payload)
        except (TypeError, ValueError) as exc:
            raise ManagedPluginInvocationConflict(
                "managed invocation receipt is not canonical JSON") from exc
        if (not isinstance(document, dict) or canonical(document) != payload
                or document.get("state") != phase):
            raise ManagedPluginInvocationConflict(
                "managed invocation receipt has a different terminal state")
        return document

    def _publish_receipt(self, execution: Any, key: str, ref: Any,
                         phase: str, document: Mapping[str, Any], *,
                         started_ref: Any | None = None,
                         unique_claim: str | None = None) -> None:
        from cpn.rpnh.registry.publication import (
            _append_direct_resource_version_publication,
            _direct_resource_metadata,
        )
        context = execution.operation.canonical.context
        idempotency_key = (
            f"{key}:{phase}:{unique_claim}" if unique_claim is not None
            else f"{key}:{phase}")
        payload = canonical(document)
        inputs = () if started_ref is None else (started_ref,)
        tx = self.core.begin(
            idempotency_key=idempotency_key,
            task_round_id=context.task_round_ref.entity_id,
            net_instance_id=context.net_instance_ref.entity_id)

        def metadata(size: int) -> dict[str, Any]:
            value = _direct_resource_metadata(
                self.core, ref=ref,
                origin_kind="managed_native_plugin_invocation",
                primary=execution.operation_execution_lease_ref,
                secondary=context.invocation_ref,
                task_ref=context.task_ref,
                round_ref=context.task_round_ref,
                net_ref=context.net_instance_ref,
                producer_ref=context.invocation_ref,
                lifetime_ref=execution.operation_execution_lease_ref,
                operation_binding_ref=context.operation_binding_ref,
                agent_loop_ref=context.invocation_ref,
                payload_size=size, media_type="application/json",
                content_schema_ref=None,
                content_schema_authority_ref=None,
                summary=f"Managed native plugin call {phase}",
                descriptors={"managed_plugin_call": key, "phase": phase},
                extensions={}, input_resource_refs=inputs,
                intended_boundary="not_applicable")
            provenance = value["reference_provenance"]
            provenance["invocation_ref"] = provenance.pop("agent_loop_ref")
            return value

        _append_direct_resource_version_publication(
            tx, ref=ref, payload=payload, metadata_factory=metadata,
            media_type="application/json",
            producer_ref=context.invocation_ref,
            producer_invocation_id=context.invocation_ref.entity_id,
            relation_key=idempotency_key,
            direct_owners=(context.operation_binding_ref,
                           execution.operation_execution_lease_ref),
            input_resources=inputs,
            supersedes=started_ref)
        tx.commit()

    def _existing(self, execution: Any, declaration: ManagedToolDeclaration,
                  call_id: str, arguments: Mapping[str, Any], key: str,
                  refs: Mapping[str, Any], *, leaf_scope=None) -> Mapping[str, Any] | None:
        expected = self._call_material(
            execution, declaration, call_id, arguments, leaf_scope=leaf_scope)
        started = self._read_receipt(
            execution, key, refs["started"], "started")
        returned = self._read_receipt(
            execution, key, refs["returned"], "returned")
        failed = self._read_receipt(
            execution, key, refs["failed"], "failed")
        unknown = (
            None if declaration.protocol_version == "v1" else
            self._read_receipt(
                execution, key, refs["outcome_unknown"], "outcome_unknown"))
        if started is None:
            if returned is not None or failed is not None or unknown is not None:
                raise ManagedPluginInvocationConflict(
                    "managed invocation terminal receipt lacks its started claim")
            return None
        legacy = declaration.protocol_version == "v1"
        admitted_at = None if legacy else started.get("admitted_at_utc")
        expected_started = {
            **expected,
            "state": "started",
            **({} if legacy else {"admitted_at_utc": admitted_at}),
        }
        if (canonical(started) != canonical(expected_started)
                or (not legacy
                    and (not isinstance(admitted_at, str)
                         or not admitted_at))):
            raise ManagedPluginInvocationConflict(
                "managed call id was reused with different tool or arguments")
        if sum(value is not None for value in (returned, failed, unknown)) > 1:
            raise ManagedPluginInvocationConflict(
                "managed invocation has conflicting terminal receipts")
        terminal_base = {
            **expected,
            "started_receipt_ref": _resource_ref_payload(refs["started"]),
            **({} if legacy else {"admitted_at_utc": admitted_at}),
        }
        if returned is not None:
            if (set(returned) != set(terminal_base) | {"state", "output"}
                    or any(canonical(returned.get(name)) != canonical(value)
                           for name, value in terminal_base.items())):
                raise ManagedPluginInvocationConflict(
                    "managed returned receipt differs from its started claim")
            output = validate(declaration.output_schema, returned["output"])
            return self._result(
                declaration, call_id, output, refs["started"], refs["returned"],
                admitted_at)
        if failed is not None:
            fields = set(terminal_base) | {"state", "error_code"}
            if "protocol_code" in failed:
                fields.add("protocol_code")
            if (set(failed) != fields
                    or any(canonical(failed.get(name)) != canonical(value)
                           for name, value in terminal_base.items())
                    or not isinstance(failed.get("error_code"), str)
                    or not failed["error_code"]
                    or ("protocol_code" in failed
                        and type(failed["protocol_code"]) is not int)):
                raise ManagedPluginInvocationConflict(
                    "managed failed receipt differs from its started claim")
            raise ManagedPluginInvocationFailed(
                failed["error_code"], evidence=self._failure_result(
                    declaration, call_id, failed["error_code"], "failed",
                    refs["started"], refs["failed"], admitted_at,
                    protocol_code=failed.get("protocol_code")))
        if unknown is not None:
            fields = set(terminal_base) | {"state", "error_code"}
            if "protocol_code" in unknown:
                fields.add("protocol_code")
            if (set(unknown) != fields
                    or any(canonical(unknown.get(name)) != canonical(value)
                           for name, value in terminal_base.items())
                    or not isinstance(unknown.get("error_code"), str)
                    or not unknown["error_code"]
                    or ("protocol_code" in unknown
                        and type(unknown["protocol_code"]) is not int)):
                raise ManagedPluginInvocationConflict(
                    "managed outcome-unknown receipt differs from its started claim")
            raise ManagedPluginInvocationReconciliationRequired(
                "managed invocation outcome requires reconciliation",
                evidence=self._failure_result(
                    declaration, call_id, unknown["error_code"],
                    "outcome_unknown", refs["started"],
                    refs["outcome_unknown"], admitted_at,
                    protocol_code=unknown.get("protocol_code")))
        if not legacy:
            error_code = "managed_terminal_observation_missing"
            self._terminal(
                execution, declaration, call_id, arguments, key, refs,
                "outcome_unknown", leaf_scope=leaf_scope, error_code=error_code)
            raise ManagedPluginInvocationReconciliationRequired(
                "managed invocation outcome requires reconciliation",
                evidence=self._failure_result(
                    declaration, call_id, error_code, "outcome_unknown",
                    refs["started"], refs["outcome_unknown"], admitted_at))
        raise ManagedPluginInvocationReconciliationRequired(
            "managed invocation was dispatched without a terminal observation",
            evidence=None)

    def _claim(self, execution: Any, declaration: ManagedToolDeclaration,
               call_id: str, arguments: Mapping[str, Any], key: str,
               refs: Mapping[str, Any], *, leaf_scope=None) -> bool:
        from cpn.rpnh.registry.event_store import RegistryConflict
        from cpn.rpnh.registry.identities import new_id
        from datetime import datetime, timezone
        document = {
            **self._call_material(execution, declaration, call_id, arguments, leaf_scope=leaf_scope),
            "state": "started",
            **({} if declaration.protocol_version == "v1" else {
                "admitted_at_utc": datetime.now(timezone.utc).isoformat(
                    timespec="microseconds").replace("+00:00", "Z"),
            }),
        }
        try:
            self._publish_receipt(
                execution, key, refs["started"], "started", document,
                unique_claim=str(new_id("transaction")))
            return True
        except RegistryConflict:
            return False

    def _packet(self, execution: Any, selector: str, plugin: BoundPlugin,
                operation: Any, call_id: str,
                arguments: Mapping[str, Any]) -> dict[str, Any]:
        resources = {item.name: item for item in plugin.definition.resources}
        context = execution.operation.canonical.context
        views = tuple(ResourceView(
            name,
            resources[name].payload,
            resources[name].media_type,
            f"managed-plugin-resource:{plugin.definition.name}:{name}",
            resources[name].revision if plugin.versioned else plugin.digest,
        ) for name in operation.resources)
        return {
            "context": {
                "config": json_copy(plugin.config),
                "resources": views,
                "operation_id": selector,
                "invocation_id": str(context.invocation_ref.version_id),
                "firing_id": str(
                    execution.operation.firing.transition_firing_ref.version_id),
                "call_id": call_id,
            },
            "arguments": json_copy(arguments),
            "max_result_bytes": operation.max_result_bytes,
            "implementation": json_copy(operation.implementation),
        }

    def _terminal(self, execution: Any, declaration: ManagedToolDeclaration,
                  call_id: str, arguments: Mapping[str, Any], key: str,
                  refs: Mapping[str, Any], phase: str, *, leaf_scope=None, **value: Any) -> None:
        started = self._read_receipt(
            execution, key, refs["started"], "started")
        if started is None:
            raise ManagedPluginInvocationConflict(
                "managed terminal observation lacks its admission receipt")
        document = {
            **self._call_material(execution, declaration, call_id, arguments, leaf_scope=leaf_scope),
            "state": phase,
            "started_receipt_ref": _resource_ref_payload(refs["started"]),
            **({} if declaration.protocol_version == "v1" else {
                "admitted_at_utc": started["admitted_at_utc"],
            }),
            **value,
        }
        self._publish_receipt(
            execution, key, refs[phase], phase, document,
            started_ref=refs["started"])

    @staticmethod
    def _result(declaration: ManagedToolDeclaration, call_id: str, output: Any,
                started_ref: Any, terminal_ref: Any,
                admitted_at_utc: str | None = None) -> dict[str, Any]:
        result = {
            "schema_version": (
                LEGACY_RESULT_SCHEMA_VERSION
                if declaration.protocol_version == "v1" else
                RESULT_SCHEMA_VERSION),
            "name": declaration.name,
            "selector": declaration.selector,
            "call_id": call_id,
            "output": json_copy(output),
            "started_receipt_ref": _resource_ref_payload(started_ref),
            "terminal_receipt_ref": _resource_ref_payload(terminal_ref),
        }
        if declaration.protocol_version in {"v2", "v3"}:
            result.update(
                effect=declaration.effect,
                outcome="returned",
                admitted_at_utc=admitted_at_utc)
        return result

    @staticmethod
    def _failure_result(
            declaration: ManagedToolDeclaration, call_id: str, code: str,
            outcome: str, started_ref: Any,
            terminal_ref: Any | None,
            admitted_at_utc: str | None, *,
            protocol_code: int | None = None) -> dict[str, Any]:
        return {
            "schema_version": RESULT_SCHEMA_VERSION,
            "name": declaration.name,
            "selector": declaration.selector,
            "call_id": call_id,
            "effect": declaration.effect,
            "outcome": outcome,
            "error": {"code": code, **({} if protocol_code is None else {
                "protocol_code": protocol_code})},
            "admitted_at_utc": admitted_at_utc,
            "started_receipt_ref": _resource_ref_payload(started_ref),
            "terminal_receipt_ref": (
                None if terminal_ref is None
                else _resource_ref_payload(terminal_ref)),
        }

    def prepare(self, name: str, *, execution: Any, call_id: str,
                arguments: Mapping[str, Any], registration_key: str | None = None,
                allowed_effects: tuple[str, ...] | None = None,
                scheduling_policy=None
                ) -> PreparedManagedInvocation | ManagedInvocationObservation:
        """Owner-only admission, called only after a worker slot is reserved."""
        return self._prepare(name, execution=execution, call_id=call_id,
                             arguments=arguments, registration_key=registration_key,
                             allowed_effects=allowed_effects, scheduling_policy=scheduling_policy)

    def _prepare_selected_owner_member(self, name, *, execution, call_id, arguments,
                                       registration_key, allowed_effects, scheduling_policy,
                                       member_scope):
        # This private entry is used after the original normal selected
        # gateway has established the exact stored turn and actual member.
        return self._prepare(name, execution=execution, call_id=call_id,
                             arguments=arguments, registration_key=registration_key,
                             allowed_effects=allowed_effects, scheduling_policy=scheduling_policy,
                             selected_member_scope=member_scope)

    def _prepare_leaf_member(self, name, *, execution, arguments, registration_key,
                             leaf_scope):
        # The caller is the exact owner delegation gateway, after raw member
        # and registered binding checks. No public prepare signature changes.
        if type(leaf_scope) is not _LeafManagedScope:
            raise PluginError("selected leaf managed member requires its exact scope")
        return self._prepare(name, execution=execution,
            call_id=leaf_scope.worker_id(), arguments=arguments,
            registration_key=registration_key, allowed_effects=("pure", "external_read"),
            leaf_scope=leaf_scope)

    def _preclaim_error(self, code, member_scope, key, material):
        from .account_credentials import AccountCredentialError
        error = AccountCredentialError(code)
        if member_scope is not None:
            error._selected_preclaim_source = _SelectedPreclaimSource(
                self._selected_preclaim_token, error, member_scope, key, material, code)
        return error

    def _has_selected_preclaim_source(self, error, member_scope):
        source = getattr(error, "_selected_preclaim_source", None)
        return (type(source) is _SelectedPreclaimSource
                and source.token is self._selected_preclaim_token
                and source.error is error and source.member_scope == member_scope)

    def _observe_selected_stopped_or_preclaim_member(
            self, execution, declaration, call_id, arguments, member_scope, *, preclaim_error=None):
        """Observe the exact existing receipt, never admit/reissue a worker.

        This is only the existing owner-local actual selected outcome path.
        The caller already performed its original binding, schema and policy
        checks. A stopped member did not run prepare, so this current actual
        service authorization is necessary for receipt observation.
        """
        source = None
        if preclaim_error is not None:
            if not self._has_selected_preclaim_source(preclaim_error, member_scope):
                raise PluginError("selected managed preclaim source is not established")
            source = preclaim_error._selected_preclaim_source
            # One corresponding actual outcome only, not the next turn or a
            # subsequent invocation with the same receipt key.
            del preclaim_error._selected_preclaim_source
        execution = self._authorize(execution, declaration)
        key, refs = self._refs(execution, call_id)
        with self._active_lock:
            active = self._active_calls.get((id(self.core), key))
            if active is not None or source is not None:
                material = canonical(self._call_material(execution, declaration, call_id, arguments))
                if source is not None and (source.receipt_key != key or source.receipt_material != material):
                    raise ManagedPluginInvocationConflict(
                        "selected preclaim source differs from exact current call material")
                if active is not None:
                    if active.material != material:
                        raise ManagedPluginInvocationConflict(
                            "managed call id was reused with different tool or arguments")
                    # No wait and no _existing on an active owner: that helper
                    # may publish an outcome-unknown for an inactive started claim.
                    raise PluginError("selected managed receipt observation not established while owner is active")
            result = self._existing(execution, declaration, call_id, arguments, key, refs)
        return result, None if source is None else source.code

    def _prepare(self, name: str, *, execution: Any, call_id: str,
                 arguments: Mapping[str, Any], registration_key: str | None = None,
                 allowed_effects: tuple[str, ...] | None = None,
                 scheduling_policy=None, selected_member_scope=None, leaf_scope=None
                 ) -> PreparedManagedInvocation | ManagedInvocationObservation:
        # An observer receives the same Future immediately. No wait or worker
        # execution occurs here. Receipt identity deliberately excludes turn ID.
        declaration, plugin, operation, arguments = self.validate_arguments(
            name, arguments, registration_key=registration_key)
        if (not isinstance(call_id, str) or not call_id.strip()
                or len(call_id) > 512):
            raise PluginError("managed tool call id must be a nonempty bounded string")
        if scheduling_policy is not None:
            from .managed_scheduler import ManagedSchedulerPolicy
            if not isinstance(scheduling_policy, ManagedSchedulerPolicy):
                raise TypeError("prepare requires an exact managed scheduling policy")
            scheduling_policy.validate_declaration(declaration)
        if allowed_effects is not None and declaration.effect not in allowed_effects:
            raise PluginError("managed effect is outside the scheduler policy")
        execution = self._authorize(execution, declaration)
        key, refs = self._refs(execution, call_id, leaf_scope=leaf_scope)
        material = canonical(self._call_material(
            execution, declaration, call_id, arguments, leaf_scope=leaf_scope))
        with self._active_lock:
            active, owns_call = self._enter_active_call(key)
            if not owns_call:
                if active.material != material:
                    raise ManagedPluginInvocationConflict(
                        "managed call id was reused with different tool or arguments")
                return ManagedInvocationObservation(active.future)
            active.material = material
            try:
                if self.core.event_store.object_row(
                        refs["started"].resource_version_id) is not None:
                    result = self._existing(
                        execution, declaration, call_id, arguments, key, refs, leaf_scope=leaf_scope)
                    active.future.set_result(result)
                    self._leave_active_call(key, active)
                    return ManagedInvocationObservation(active.future)
                self._check_reconciliation_block(execution, key)
                resolver = self.account_resolvers.get(name)
                requirement = operation.account_requirement
                if requirement is not None:
                    # A terminal receipt has already been handled above. Only
                    # a new claim requires this declared account association;
                    # the original resolver still checks current use at dispatch.
                    if plugin.environment:
                        raise self._preclaim_error("account_environment_rejected", selected_member_scope, key, material)
                    if resolver is None:
                        raise self._preclaim_error("account_required", selected_member_scope, key, material)
                    if (resolver.selection.service_id != requirement["service_id"]
                            or resolver.selection.slot != requirement["slot"]):
                        raise self._preclaim_error("account_requirement_mismatch", selected_member_scope, key, material)
                selection = scope = None
                if resolver is not None:
                    from .account_credentials import _account_scope_from_authorized
                    selection = resolver.selection
                    scope = _account_scope_from_authorized(
                        self, execution, declaration, selection, call_id=call_id)
                # Build all bounded worker material before the durable claim.
                worker_packet = self._packet(
                    execution, declaration.selector, plugin, operation,
                    call_id, arguments)
                if selection is not None:
                    worker_packet.update(account_selection=selection.to_dict(),
                        account_scope=scope.to_dict())
                packet = pickle.dumps(worker_packet)
                if not self._claim(
                        execution, declaration, call_id, arguments, key, refs, leaf_scope=leaf_scope):
                    result = self._existing(
                        execution, declaration, call_id, arguments, key, refs, leaf_scope=leaf_scope)
                    active.future.set_result(result)
                    self._leave_active_call(key, active)
                    return ManagedInvocationObservation(active.future)
                started = self._read_receipt(execution, key, refs["started"], "started")
                prepared = PreparedManagedInvocation(
                    key, material, canonical(started),
                    frozen(_resource_ref_payload(refs["started"])),
                    packet, operation.handler, tuple(plugin.environment),
                    operation.timeout_seconds, declaration.effect,
                    declaration.protocol_version, selection, scope, resolver)
                active.prepared = prepared
                active.execution = execution
                active.declaration = declaration
                active.arguments = arguments
                active.refs = refs
                active.call_id = call_id
                active.leaf_scope = leaf_scope
                return prepared
            except BaseException as exc:
                active.future.set_exception(exc)
                self._leave_active_call(key, active)
                raise

    def _check_reconciliation_block(self, execution, key):
        # The durable unknown blocks NEW calls in the same operation, including
        # after service/process reconstruction. Existing terminal replay is safe.
        prefixes = tuple(
            f"{family}:{execution.operation_execution_lease_ref.version_id}:"
            f"{execution.operation.firing.transition_firing_ref.version_id}:"
            for family in ("managed-plugin", "managed-plugin-leaf"))
        started_keys, terminal_keys = set(), set()
        for row in self.core.event_store.object_rows_by_type("resource_version/v1"):
            metadata = json.loads(row["metadata_json"])
            descriptors = metadata.get("descriptors", {})
            receipt_key = str(descriptors.get("managed_plugin_call", ""))
            if not receipt_key.startswith(prefixes):
                continue
            phase = descriptors.get("phase")
            if phase == "outcome_unknown":
                raise ManagedPluginInvocationReconciliationRequired(
                    "managed operation has an unresolved outcome; no new dispatch")
            if phase == "started":
                started_keys.add(receipt_key)
            elif phase in {"returned", "failed"}:
                terminal_keys.add(receipt_key)
        if any((id(self.core), candidate) not in self._active_calls
               for candidate in started_keys - terminal_keys):
            raise ManagedPluginInvocationReconciliationRequired(
                "managed operation has an unobserved admission; no new dispatch")

    def finish(self, prepared: PreparedManagedInvocation,
               completion: ManagedWorkerCompletion) -> Mapping[str, Any]:
        """Owner-only terminal observation with fresh authority/identity checks."""
        if not isinstance(prepared, PreparedManagedInvocation):
            raise TypeError("finish requires an exact prepared invocation")
        with self._active_lock:
            active = self._active_calls.get((id(self.core), prepared.receipt_key))
            if active is None or active.prepared is not prepared:
                raise ManagedPluginInvocationConflict(
                    "finish differs from the exact active owner admission")
            try:
                declaration = active.declaration
                execution = self._authorize(active.execution, declaration)
                material = canonical(self._call_material(
                    execution, declaration, active.call_id, active.arguments, leaf_scope=active.leaf_scope))
                if material != prepared.receipt_material:
                    raise ManagedPluginInvocationConflict("finish receipt identity changed")
                started = self._read_receipt(
                    execution, prepared.receipt_key, active.refs["started"], "started")
                expected_started = {**json.loads(material), "state": "started"}
                if declaration.protocol_version != "v1":
                    expected_started["admitted_at_utc"] = started.get("admitted_at_utc") if started else None
                if (started != expected_started
                        or canonical(started) != prepared.started_receipt
                        or dict(prepared.started_receipt_ref)
                        != _resource_ref_payload(active.refs["started"])):
                    raise ManagedPluginInvocationConflict("finish admission receipt changed")
                if not isinstance(completion, ManagedWorkerCompletion):
                    raise TypeError("finish requires a worker completion")
                if (completion.protocol_code is not None
                        and type(completion.protocol_code) is not int):
                    raise TypeError("finish requires an integer protocol code")
                code = completion.error_code
                output = completion.output
                if code is None:
                    try:
                        output = validate(declaration.output_schema, output)
                        if len(canonical(output)) > declaration.max_result_bytes:
                            code = "result_limit_exceeded"
                    except PluginError:
                        code = "output_schema_mismatch"
                phase = "returned" if code is None else (
                    "outcome_unknown" if completion.observation_lost or (
                        declaration.effect == "external_write"
                        and completion.may_have_executed) else "failed")
                self._terminal(
                    execution, declaration, active.call_id, active.arguments,
                    prepared.receipt_key, active.refs, phase,
                    leaf_scope=active.leaf_scope, **({"output": output} if code is None else {
                        "error_code": code,
                        **({} if completion.protocol_code is None else {
                            "protocol_code": completion.protocol_code}),
                    }))
                # Reuse the exact durable replay parser for success and failure.
                result = self._existing(
                    execution, declaration, active.call_id, active.arguments,
                    prepared.receipt_key, active.refs, leaf_scope=active.leaf_scope)
                active.future.set_result(result)
                return result
            except BaseException as exc:
                active.future.set_exception(exc)
                raise
            finally:
                self._leave_active_call(prepared.receipt_key, active)

    def invoke(self, name: str, *, execution: Any, call_id: str,
               arguments: Mapping[str, Any], interruption_requested=None,
               registration_key: str | None = None) -> Mapping[str, Any]:
        """Legacy synchronous entry. Parallel callers must use prepare/finish.

        Only this compatibility path waits for an observer; the owner gateway
        for the bounded scheduler always returns the observation immediately.
        """
        if interruption_requested is None:
            interruption_requested = lambda: False
        if not callable(interruption_requested):
            raise TypeError("interruption probe must be callable")
        prepared = self.prepare(
            name, execution=execution, call_id=call_id, arguments=arguments,
            registration_key=registration_key)
        if isinstance(prepared, ManagedInvocationObservation):
            return prepared.future.result()
        try:
            completion = execute_prepared_invocation(
                prepared, cancelled=interruption_requested)
        except BaseException as exc:
            # A lost synchronous executor leaves its claim for reconciliation.
            with self._active_lock:
                active = self._active_calls.get((id(self.core), prepared.receipt_key))
                if active is not None:
                    active.future.set_exception(exc)
                    self._leave_active_call(prepared.receipt_key, active)
            raise
        return self.finish(prepared, completion)

    def validate_arguments(
            self, name: str, arguments: Mapping[str, Any], *,
            registration_key: str | None = None,
    ) -> tuple[ManagedToolDeclaration, BoundPlugin, Any, dict[str, Any]]:
        """Validate both the provider declaration and plugin operation input."""
        declaration = (
            self.catalog.declaration(name)
            if registration_key is None else
            self.catalog.declaration_for_registration_key(registration_key))
        if declaration.name != name:
            raise PluginError("managed registration key differs from tool name")
        plugin, operation = self.catalog.binding(name)
        if not isinstance(arguments, Mapping):
            raise PluginError(
                "managed tool arguments must be a parsed JSON object")
        arguments = json_copy(arguments)
        if not isinstance(arguments, dict):
            raise PluginError(
                "managed tool arguments must be a parsed JSON object")
        arguments = validate(declaration.input_schema, arguments)
        arguments = validate(operation.input_schema, arguments)
        return declaration, plugin, operation, arguments


def build_managed_plugin_tool_catalog(
    plugin_catalog: PluginCatalog,
    allowlist: Iterable[ManagedToolSelector | tuple[str, str] | str]
    | Mapping[str, Any],
    *, admitted_effects: Iterable[str] = ("pure",),
    protocol_version: str = "v2",
) -> ManagedPluginToolCatalog:
    return ManagedPluginToolCatalog(
        plugin_catalog, allowlist, admitted_effects=admitted_effects,
        protocol_version=protocol_version)


__all__ = (
    "CATALOG_SCHEMA_VERSION",
    "LEGACY_CATALOG_SCHEMA_VERSION",
    "INVOCATION_PROTOCOL",
    "LEGACY_INVOCATION_PROTOCOL",
    "RECEIPT_SCHEMA_VERSION",
    "LEGACY_RECEIPT_SCHEMA_VERSION",
    "RESULT_SCHEMA_VERSION",
    "LEGACY_RESULT_SCHEMA_VERSION",
    "ManagedToolSelector",
    "ManagedToolDeclaration",
    "ManagedPluginToolCatalog",
    "ManagedPluginToolAdapter",
    "ManagedPluginInvocationService",
    "ManagedPluginInvocationConflict",
    "ManagedPluginInvocationReconciliationRequired",
    "ManagedPluginInvocationFailed",
    "build_managed_plugin_tool_catalog",
)

