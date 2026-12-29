"""Build the installed provider/exact-model profiles from one catalog."""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

from jsonschema import Draft7Validator

from cpn.llm_adapters._external_provider_credentials import (
    credential_binding_from_document,
)
from cpn.llm_adapters._external_provider_recovery import (
    ExternalProviderRecoveryConfigError,
    recovery_policy_from_document,
)
from cpn.rpnh.user_config import (
    config_path, discover_profiles, profile_directory,
)
from cpn.rpnh.runtime_policy import runtime_policy_from_document


CATALOG_SCHEMA_VERSION = "rpnh/provider_model_catalog/v3"
LEGACY_CATALOG_SCHEMA_VERSION = "rpnh/provider_model_catalog/v2"
GENERATED_INDEX_SCHEMA_VERSION = "rpnh/generated_provider_files/v1"
_IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9._-]*")
_SAFE_FILE = re.compile(r"[a-z0-9][a-z0-9._-]*\.json")
_GENERATED_INDEX = "generated_provider_files.json"
_FORBIDDEN_STATIC_HEADERS = {
    "authorization", "connection", "content-length", "content-type", "host",
    "proxy-authorization", "transfer-encoding",
}


def default_catalog_path() -> Path:
    override = os.environ.get("RPNH_PROVIDER_CATALOG")
    return (Path(override).expanduser().resolve() if override else
            config_path().parent / "provider_models.json")


def catalog_template_path() -> Path:
    return Path(__file__).resolve().parents[1] / "config" / "provider_models.json"


def default_output_root() -> Path:
    return profile_directory().parent


def _read_json(path: Path, *, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label} is unavailable or invalid: {path}") from exc


def _validate_schema(document: Any) -> None:
    if not isinstance(document, Mapping):
        raise ValueError("provider catalog must be an object")
    version = document.get("schema_version")
    if version not in {CATALOG_SCHEMA_VERSION, LEGACY_CATALOG_SCHEMA_VERSION}:
        raise ValueError("provider catalog schema_version is unsupported")
    schema_version = "v3" if version == CATALOG_SCHEMA_VERSION else "v2"
    schema_path = (
        Path(__file__).resolve().parents[1]
        / "schemas" / "runtime"
        / f"provider_model_catalog.{schema_version}.schema.json"
    )
    schema = _read_json(schema_path, label="provider catalog schema")
    errors = sorted(
        Draft7Validator(schema).iter_errors(document),
        key=lambda item: tuple(str(part) for part in item.absolute_path),
    )
    if errors:
        error = errors[0]
        location = ".".join(str(part) for part in error.absolute_path) or "$"
        raise ValueError(f"provider catalog {location}: {error.message}")


def _identifier(value: object, *, label: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{label} must be a lowercase identifier")
    return value


def _opaque_text(value: object, *, label: str) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or any(ord(character) < 32 or ord(character) == 127
                   for character in value)):
        raise ValueError(f"{label} must be nonempty trimmed text")
    return value


def _adapter_file(value: object) -> str:
    if not isinstance(value, str) or _SAFE_FILE.fullmatch(value) is None:
        raise ValueError("adapter_file must be one safe JSON filename")
    return value


def _replace_placeholders(
        values: object, *, model: str, reasoning_effort: str | None,
        label: str, require_reasoning_effort: bool = True,
) -> list[str]:
    if (not isinstance(values, list) or not values
            or any(not isinstance(item, str) or "\x00" in item for item in values)):
        raise ValueError(f"{label} must be a nonempty string array")
    has_effort_placeholder = any("{reasoning_effort}" in item for item in values)
    if (reasoning_effort is not None and require_reasoning_effort
            and not has_effort_placeholder):
        raise ValueError(
            f"{label} must contain {{reasoning_effort}} when reasoning_efforts "
            "is declared")
    if reasoning_effort is None and has_effort_placeholder:
        raise ValueError(
            f"{label} contains {{reasoning_effort}} but reasoning_efforts is absent")
    return [
        item.replace("{model}", model).replace(
            "{reasoning_effort}", reasoning_effort or "")
        for item in values
    ]


def _external_adapter(
        *, provider: str, model: str, adapter: Mapping[str, Any],
        reasoning_effort: str | None, current: bool,
) -> dict[str, object]:
    endpoint = _opaque_text(adapter["endpoint"], label="endpoint")
    parsed = urlsplit(endpoint)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
        raise ValueError(
            f"{provider}/{model} endpoint must be HTTPS, or loopback HTTP, "
            "without credentials, query, or fragment")
    if parsed.scheme == "http":
        try:
            loopback = ipaddress.ip_address(parsed.hostname).is_loopback
        except ValueError:
            loopback = parsed.hostname.lower() == "localhost"
        if not loopback:
            raise ValueError(
                f"{provider}/{model} plaintext HTTP endpoint must be loopback")
    backend = _opaque_text(adapter["backend"], label="backend")
    route_id = _identifier(adapter["route_id"], label="route_id")
    credential = {
        **adapter["credential"],
    } if adapter["credential"] is not None else None
    try:
        binding = credential_binding_from_document(credential)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{provider}/{model} credential mapping is invalid") from exc
    headers = adapter.get("headers", {})
    lowered_headers = [name.lower() for name in headers]
    if (len(lowered_headers) != len(set(lowered_headers))
            or any(name in _FORBIDDEN_STATIC_HEADERS
                   for name in lowered_headers)
            or any(any(ord(character) < 32 or ord(character) == 127
                       for character in value)
                   for value in headers.values())):
        raise ValueError(
            f"{provider}/{model} static headers are invalid")
    if binding is not None and binding.header.lower() in lowered_headers:
        raise ValueError(
            f"{provider}/{model} credential header duplicates a static header")
    try:
        recovery = recovery_policy_from_document(adapter["recovery"])
    except ExternalProviderRecoveryConfigError as exc:
        raise ValueError(f"{provider}/{model} {exc}") from exc
    document: dict[str, object] = {
        "schema_version": (
            "external_provider_adapter_config/v3" if current
            else "external_provider_adapter_config/v2"),
        "adapter_kind": "external_provider",
        "model_condition": model,
        "recovery": recovery.as_document(),
        "routes": [{
            "route_id": route_id,
            "provider": provider,
            "backend": backend,
            "protocol": adapter["protocol"],
            "endpoint": endpoint,
            "outbound_model": model,
            "credential": credential,
            "headers": headers,
        }],
    }
    if current:
        document["reasoning_effort"] = reasoning_effort
    return document


def _local_adapter(
        *, model: str, adapter: Mapping[str, Any],
        reasoning_effort: str | None, current: bool,
) -> dict[str, object]:
    document: dict[str, object] = {
        "schema_version": (
            "local_process_adapter_config/v2" if current
            else "local_process_adapter_config/v1"),
        "adapter_kind": "local_process",
        "model_condition": model,
        "argv": _replace_placeholders(
            adapter["argv"], model=model, reasoning_effort=reasoning_effort,
            label="local adapter argv"),
        "probe_argv": _replace_placeholders(
            adapter["probe_argv"], model=model,
            reasoning_effort=reasoning_effort,
            label="local adapter probe_argv",
            require_reasoning_effort=False),
        "env": adapter.get("env", {}),
        "inherit_env": adapter.get("inherit_env", []),
    }
    if current:
        document["reasoning_effort"] = reasoning_effort
    return document


def _reasoning_efforts(
        raw_model: Mapping[str, Any], *, current: bool,
) -> tuple[tuple[str | None, ...], tuple[str, ...], str | None]:
    raw = raw_model.get("reasoning_efforts")
    if raw is None:
        return (None,), (), None
    if not current:
        raise ValueError("reasoning_efforts requires provider catalog v3")
    supported = tuple(
        _identifier(item, label="supported reasoning effort")
        for item in raw["supported"])
    if len(set(supported)) != len(supported):
        raise ValueError("supported reasoning efforts must be unique")
    default = _identifier(
        raw["default"], label="default reasoning effort")
    if default not in supported:
        raise ValueError(
            "default reasoning effort must belong to supported efforts")
    return supported, supported, default


def _variant_profile(profile: str, effort: str | None, default: str | None) -> str:
    if effort is None or effort == default:
        return profile
    return f"{profile}--effort-{effort}"


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def _render(document: Mapping[str, Any]) -> dict[str, bytes]:
    version = document.get("schema_version")
    if version not in {CATALOG_SCHEMA_VERSION, LEGACY_CATALOG_SCHEMA_VERSION}:
        raise ValueError("provider catalog schema_version is unsupported")
    current = version == CATALOG_SCHEMA_VERSION
    outputs: dict[str, bytes] = {}
    profiles: set[str] = set()
    providers: set[str] = set()
    registrations: list[dict[str, object]] = []
    for raw_provider in document["providers"]:
        provider = _opaque_text(raw_provider["provider"], label="provider")
        display_name = _opaque_text(
            raw_provider["display_name"], label="display_name")
        if provider in providers:
            raise ValueError(f"duplicate provider: {provider}")
        providers.add(provider)
        for raw_model in raw_provider["models"]:
            logical_profile = _identifier(
                raw_model["profile"], label="profile")
            model = _opaque_text(
                raw_model["model_condition"], label="model_condition")
            context_window = raw_model.get("context_window_tokens")
            retained_context = raw_model.get(
                "context_compaction_retained_tokens")
            if (context_window is not None
                    and retained_context is not None
                    and retained_context >= context_window):
                raise ValueError(
                    "context_compaction_retained_tokens must be smaller "
                    "than context_window_tokens")
            efforts, supported_efforts, default_effort = _reasoning_efforts(
                raw_model, current=current)
            for effort in efforts:
                profile = _variant_profile(
                    logical_profile, effort, default_effort)
                if profile in profiles:
                    raise ValueError(f"duplicate generated profile: {profile}")
                profiles.add(profile)
                adapter_file = _adapter_file(profile + ".json")
                adapter = raw_model["adapter"]
                adapter_document = (
                    _external_adapter(
                        provider=provider, model=model, adapter=adapter,
                        reasoning_effort=effort, current=current)
                    if adapter["adapter_kind"] == "external_provider"
                    else _local_adapter(
                        model=model, adapter=adapter,
                        reasoning_effort=effort, current=current)
                )
                execution_document: dict[str, object] = {
                    "schema_version": (
                        "llm_execution_selection/v2" if current
                        else "llm_execution_selection/v1"),
                    "adapter_kind": adapter["adapter_kind"],
                    "model_condition": model,
                    "adapter_config_path": f"../adapters/{adapter_file}",
                    "timeout_seconds": raw_model["timeout_seconds"],
                    "max_output_tokens": raw_model["max_output_tokens"],
                    "max_response_bytes": raw_model["max_response_bytes"],
                    "runtime": runtime_policy_from_document(
                        raw_model.get("runtime")).as_document(),
                }
                if current:
                    execution_document.update({
                        "physical_profile": profile,
                        "logical_selection_id": logical_profile,
                        "reasoning_effort": effort,
                        "supported_reasoning_efforts": list(supported_efforts),
                        "default_reasoning_effort": default_effort,
                    })
                if "normal_history_reasoning_replay" in raw_model:
                    replay = raw_model["normal_history_reasoning_replay"]
                    if replay and adapter["adapter_kind"] != "external_provider":
                        raise ValueError(
                            "normal history reasoning replay requires an external Chat adapter")
                    execution_document["normal_history_reasoning_replay"] = replay
                if "context_window_tokens" in raw_model:
                    execution_document["context_window_tokens"] = (
                        raw_model["context_window_tokens"])
                if "context_compaction_retained_tokens" in raw_model:
                    execution_document[
                        "context_compaction_retained_tokens"] = (
                            raw_model[
                                "context_compaction_retained_tokens"])
                adapter_relative = f"adapters/{adapter_file}"
                execution_relative = f"execution/{profile}.json"
                if adapter_relative in outputs:
                    raise ValueError(f"duplicate adapter_file: {adapter_file}")
                outputs[adapter_relative] = _json_bytes(adapter_document)
                outputs[execution_relative] = _json_bytes(execution_document)
                registration: dict[str, object] = {
                    "profile": profile,
                    "provider": provider,
                    "display_name": display_name,
                    "model_condition": model,
                }
                if current:
                    registration.update({
                        "logical_selection_id": logical_profile,
                        "reasoning_effort": effort,
                        "supported_reasoning_efforts": list(
                            supported_efforts),
                        "default_reasoning_effort": default_effort,
                    })
                registrations.append(registration)
    outputs["profiles.json"] = _json_bytes({
        "schema_version": (
            "rpnh/provider_profiles/v3" if current
            else "rpnh/provider_profiles/v2"),
        "profiles": registrations,
    })
    return outputs


def _file_stamp(value: os.stat_result) -> tuple[int, ...]:
    return (value.st_dev, value.st_ino, value.st_mode, value.st_size,
            value.st_mtime_ns, value.st_ctime_ns, value.st_uid, value.st_gid,
            value.st_nlink)


def _fd_stamp(stream: Any) -> tuple[int, ...] | None:
    try:
        return _file_stamp(os.fstat(stream.fileno()))
    except OSError:
        # Auxiliary metadata never prevents the original body read.
        return None


def _read_with_stamp(path: Path) -> tuple[bytes, tuple[int, ...] | None]:
    with path.open("rb") as stream:
        first = _fd_stamp(stream)
        body = stream.read()
        last = _fd_stamp(stream)
    return body, first if first is not None and first == last else None


def _lstat_or_none(path: Path) -> tuple[int, ...] | None:
    try:
        return _file_stamp(path.lstat())
    except OSError:
        return None


def _ordinary_private_directory(path: Path) -> bool:
    # The optimization is only for a normal direct, owner-private POSIX
    # generated-output scope, not a general directory/ACL/permission test.
    try:
        if os.name != "posix" or path.resolve(strict=True) != path:
            return False
        directory = path.lstat()
        return (stat.S_ISDIR(directory.st_mode) and
                stat.S_IMODE(directory.st_mode) in (0o700, 0o500) and
                directory.st_uid == os.geteuid() and directory.st_gid == os.getegid())
    except (OSError, RuntimeError, ValueError):
        return False


def _same_observed_leaf(root: Path, path: Path, observed: tuple[int, ...] | None) -> bool:
    # No second body read. At the original writer position use only the
    # actual same-object observation and genuine private direct path. Scope
    # equivalence is the ordinary selected local configuration contract;
    # alternate directory/owner/mode, aliases, changed or unavailable facts
    # fall back to the original writer. This is not a promise of writable
    # directory, future permissions, arbitrary ACL/umask/FS or concurrency.
    if observed is None or os.name != "posix":
        return False
    _, _, mode, _, _, _, uid, gid, links = observed
    if (not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o600 or links != 1
            or uid != os.geteuid() or gid != os.getegid()
            or not path.is_relative_to(root)
            or not _ordinary_private_directory(root)
            or (path.parent != root and not _ordinary_private_directory(path.parent))):
        return False
    return _lstat_or_none(path) == observed


class _PublicationEffects:
    """One add invocation's actual attempts/effects; not a persistent journal."""
    def __init__(self) -> None:
        self.by_path: dict[Path, list[dict[str, Any]]] = {}

    def attempt(self, path: Path, kind: str, *, candidate: tuple[int, ...] | None = None,
                body: bytes | None = None) -> dict[str, Any]:
        record = {"kind": kind, "candidate": candidate, "body": body,
                  "returned": False, "published": None}
        self.by_path.setdefault(path, []).append(record)
        return record


def _write_atomic(path: Path, payload: bytes, *, effects: _PublicationEffects | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    primary = None
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
        attempt = (None if effects is None else effects.attempt(
            path, "replace", candidate=_lstat_or_none(temporary), body=payload))
        os.replace(temporary, path)
        if attempt is not None:
            # Known effect before any optional observation or cleanup.
            attempt["returned"] = True
            attempt["published"] = _lstat_or_none(path)
    except BaseException as exc:
        primary = exc
        raise
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except BaseException as secondary:
            if primary is None:
                raise
            primary.add_note(f"Temporary cleanup failed for {path}: {type(secondary).__name__}.")


def _delete_generated(path: Path, effects: _PublicationEffects | None) -> None:
    attempt = None if effects is None else effects.attempt(path, "unlink")
    path.unlink()
    if attempt is not None:
        attempt["returned"] = True


def _restore_affected(path: Path, before: bytes | None,
                      records: list[dict[str, Any]]) -> bool:
    """Restore only an actual known affected path; false means keep unknown.

    A failed replace can have effected the original temp inode. For just that
    uncertain path check its true object and exact expected body, not bytes
    alone. A confirmed write is tied to its observed published actual inode,
    not to a later file of the same content. No original path outside this
    invocation's effects is opened here. No cross-file/other-actor guarantee.
    """
    try:
        current = _file_stamp(path.lstat())
    except FileNotFoundError:
        current = None
    # Other lstat failure is an actual rollback failure, not absence.
    for record in reversed(records):
        if record["kind"] == "unlink":
            if current is None and record["returned"]:
                if before is not None:
                    _write_atomic(path, before)
                return True
            if record["returned"]:
                return False
            # No proof that this uncertain unlink removed an existing object.
            continue
        candidate = record["candidate"]
        published = record["published"]
        if current is not None and candidate is not None:
            candidate_identity = (current[:5] == candidate[:5] and
                                  current[6:] == candidate[6:])
            if candidate_identity and published is not None:
                owned = current == published
            elif candidate_identity:
                # The rename itself can change ctime. Match the actual temp
                # inode, all other captured facts and one stable exact body.
                # Extra reading is only this affected selected object. Do
                # not follow a replacement alias: identify the opened object
                # before reading its body, and require a stable same fd.
                owned = False
                nofollow = getattr(os, "O_NOFOLLOW", None)
                if nofollow is not None:
                    descriptor = os.open(path, os.O_RDONLY | nofollow)
                    with os.fdopen(descriptor, "rb") as stream:
                        if _fd_stamp(stream) == current:
                            body = stream.read()
                            owned = (_fd_stamp(stream) == current and
                                     body == record["body"])
            else:
                owned = False
            if owned:
                if before is None:
                    path.unlink()
                elif before != record["body"]:
                    _write_atomic(path, before)
                # A known same-body write has already changed identity; do
                # not republish the same bytes again or claim old metadata.
                return True
        if record["returned"]:
            # Known write followed by an unavailable or changed object.
            return False
    # Even if absence currently agrees with before=None, an unconfirmed
    # attempted syscall is not established as unexecuted. No restoration
    # write is needed; retain the original uncertainty note.
    return False


def _prior_generated_files(root: Path) -> set[str]:
    path = root / _GENERATED_INDEX
    if not path.is_file():
        return set()
    document = _read_json(path, label="generated provider index")
    if (not isinstance(document, Mapping)
            or document.get("schema_version")
            != GENERATED_INDEX_SCHEMA_VERSION
            or not isinstance(document.get("generated_files"), list)
            or any(not isinstance(item, str) for item
                   in document["generated_files"])):
        raise ValueError("generated provider index is invalid")
    return set(document["generated_files"])


def initialize_provider_catalog(
        catalog_path: Path | None = None,
) -> dict[str, object]:
    """Create an empty user-owned catalog without choosing any model."""
    destination = (default_catalog_path() if catalog_path is None
                   else catalog_path.expanduser().resolve())
    if destination.exists():
        document = _read_json(destination, label="provider model catalog")
        _validate_schema(document)
        return {"catalog": str(destination), "status": "already_exists"}
    template = _read_json(catalog_template_path(), label="provider catalog template")
    _validate_schema(template)
    _write_atomic(destination, _json_bytes(template))
    return {"catalog": str(destination), "status": "created"}


def build_provider_catalog(
        catalog_path: Path | None = None, output_root: Path | None = None, *,
        check: bool = False,
) -> dict[str, object]:
    """Render or verify all runtime profile files declared by one catalog."""
    return _build_provider_catalog(catalog_path, output_root, check=check)


def _build_provider_catalog(
        catalog_path: Path | None, output_root: Path | None, *, check: bool=False,
        effects: _PublicationEffects | None=None,
) -> dict[str, object]:
    catalog = (default_catalog_path() if catalog_path is None
               else catalog_path.expanduser().resolve())
    root = (default_output_root() if output_root is None
            else output_root.expanduser().resolve())
    document = _read_json(catalog, label="provider model catalog")
    _validate_schema(document)
    outputs = _render(document)
    generated = sorted(outputs)
    index_bytes = _json_bytes({
        "schema_version": GENERATED_INDEX_SCHEMA_VERSION,
        "generated_files": generated,
    })
    index_path = root / _GENERATED_INDEX
    if check:
        # Existing check-only read sequence and error behavior unchanged.
        mismatches = [
            relative for relative, payload in outputs.items()
            if not (root / relative).is_file()
            or (root / relative).read_bytes() != payload
        ]
        if not index_path.is_file() or index_path.read_bytes() != index_bytes:
            mismatches.append(_GENERATED_INDEX)
        if mismatches:
            raise ValueError(
                "generated provider files are out of date: "
                + ", ".join(sorted(mismatches)))
    else:
        # Retain the original before-any-writes body-read order, including
        # the index. Only reuse a same-body actual descriptor observation.
        same = {}
        for relative, payload in (*outputs.items(), (_GENERATED_INDEX, index_bytes)):
            path = root / relative
            if path.is_file():
                actual, observed = _read_with_stamp(path)
                if actual == payload and observed is not None:
                    same[relative] = observed
        prior = _prior_generated_files(root)
        for relative in sorted(prior - set(generated)):
            path = root / relative
            if (path.resolve().is_relative_to(root.resolve())
                    and path.suffix == ".json" and path.is_file()):
                _delete_generated(path, effects)
        for relative, payload in (*outputs.items(), (_GENERATED_INDEX, index_bytes)):
            path = root / relative
            if not _same_observed_leaf(root, path, same.get(relative)):
                _write_atomic(path, payload, effects=effects)
    profiles = discover_profiles(root / "execution")
    expected_profile_count = sum(
        (len(model.get("reasoning_efforts", {}).get("supported", [])) or 1)
        for provider in document["providers"] for model in provider["models"])
    if len(profiles) != expected_profile_count:
        # This guard should never be reached after catalog and runtime
        # validation agree.
        raise ValueError("generated provider profile count is inconsistent")
    return {
        "catalog": str(catalog),
        "output_root": str(root),
        "status": "ok" if not check else "in_sync",
        "profile_count": len(profiles),
        "selection_ids": sorted({profile.selection_id for profile in profiles}),
        "generated_files": generated,
    }



def add_provider_model(
        provider: str, model: Mapping[str, Any], *,
        catalog_path: Path | None = None, output_root: Path | None = None,
) -> dict[str, object]:
    """Append one user profile using the existing catalog compiler.

    Validate generated profiles in a temporary directory first. Existing profile
    names cannot be replaced here; manual catalog editing remains explicit.
    On an ordinary write error, restore the files touched by this command. This
    is not a cross-file crash transaction; `config build` can regenerate files.
    """
    catalog = (default_catalog_path() if catalog_path is None
               else catalog_path.expanduser().resolve())
    root = (default_output_root() if output_root is None
            else output_root.expanduser().resolve())
    catalog, root = catalog.expanduser().resolve(), root.expanduser().resolve()
    original = catalog.read_bytes() if catalog.exists() else None
    document = (json.loads(original) if original is not None else
                {"schema_version": CATALOG_SCHEMA_VERSION, "providers": []})
    _validate_schema(document)
    provider = _opaque_text(provider, label="provider")
    model = json.loads(json.dumps(dict(model), allow_nan=False))
    name = _identifier(model.get("profile"), label="profile")
    if any(item["profile"] == name for entry in document["providers"]
           for item in entry["models"]):
        raise ValueError(f"profile already exists: {name}; choose a new name")
    matches = [entry for entry in document["providers"]
               if entry["provider"] == provider]
    if matches:
        matches[0]["models"].append(model)
    else:
        document["providers"].append({
            "provider": provider, "display_name": provider, "models": [model]})
    _validate_schema(document)
    outputs = _render(document)
    # Check the real generated-profile loader, not just the input schema.
    with tempfile.TemporaryDirectory(prefix="rpnh-config-check-") as directory:
        staging = Path(directory)
        (staging / "catalog.json").write_bytes(_json_bytes(document))
        build_provider_catalog(staging / "catalog.json", staging / "profiles")
    prior = _prior_generated_files(root)
    unknown = {path.relative_to(root).as_posix()
               for path in (root / "execution").glob("*.json")} - prior
    if unknown:
        raise ValueError("unmanaged execution profiles exist; use a separate "
                         "RPNH_PROFILE_DIR or reconcile the catalog first")
    for relative in outputs:
        if (root / relative).exists() and relative not in prior:
            raise ValueError(f"will not overwrite an unmanaged profile file: {relative}")
    managed = {root / relative for relative in prior
               if (root / relative).resolve().is_relative_to(root)
               and (root / relative).suffix == ".json"}
    paths = {catalog, root / _GENERATED_INDEX,
             *(root / relative for relative in outputs), *managed}
    if catalog in {root / relative for relative in outputs} | {root / _GENERATED_INDEX}:
        raise ValueError("catalog must be separate from generated profile files")
    before = {path: path.read_bytes() if path.exists() else None for path in paths}
    if before[catalog] != original:
        raise ValueError("catalog changed during setup; run setup again")
    effects = _PublicationEffects()
    try:
        _write_atomic(catalog, _json_bytes(document), effects=effects)
        return _build_provider_catalog(catalog, root, effects=effects)
    except BaseException as exc:
        # Do not republish old untouched files. The first actual failure
        # remains primary, and a later change or unknown effect is not ours
        # to undo. This is the original ordinary rollback, not a crash log.
        for path, records in reversed(tuple(effects.by_path.items())):
            try:
                if path not in before or not _restore_affected(path, before[path], records):
                    exc.add_note(f"Restore not established for {path}; preserve the original failure and check the selected configuration.")
            except BaseException as secondary:
                exc.add_note(f"Could not restore {path} ({type(secondary).__name__}); check the selected catalog.")
        raise

def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rpnh-configure-providers",
        description=(
            "Generate RPNH provider, adapter, and execution profiles from "
            "one declarative catalog."),
    )
    parser.add_argument("--catalog", type=Path, default=default_catalog_path())
    parser.add_argument("--output-root", type=Path, default=default_output_root())
    parser.add_argument(
        "--init", action="store_true",
        help="create an empty user-owned catalog and do not generate profiles",
    )
    parser.add_argument(
        "--check", action="store_true",
        help="verify generated files without changing them",
    )
    args = parser.parse_args(argv)
    try:
        if args.init:
            if args.check:
                raise ValueError("--init and --check cannot be combined")
            result = initialize_provider_catalog(args.catalog)
        else:
            result = build_provider_catalog(
                args.catalog, args.output_root, check=args.check)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = (
    "CATALOG_SCHEMA_VERSION", "LEGACY_CATALOG_SCHEMA_VERSION",
    "add_provider_model", "build_provider_catalog", "catalog_template_path",
    "default_catalog_path", "default_output_root", "initialize_provider_catalog",
    "main",
)
