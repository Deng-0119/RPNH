"""Explicit current source selection for one new ordinary workflow TEXT ingress.

This internal adapter neither grants authority nor makes a previous firing part
of a new Registry. Only the trusted fresh Worker obtains and binds bytes.
"""
from __future__ import annotations

from dataclasses import dataclass, replace, field
import json
from pathlib import Path
import re
import shlex
from typing import Any

from .agent_workflows import AgentWorkflowGraph
from .collaboration.references import (
    SourceQualifiedResourceRef, SourceQualifiedVersionRef, _require_source_id,
)
from .collaboration.registry_read_contracts import (
    ExplicitSources, SelectedSourceSet, SourceSelection, RegistryReadSessionError,
)
from .collaboration.schema_catalog import registry_read_schema_data
from .collaboration.share_packages import strict_json
from .registry.schema_catalog import SchemaCatalog

SELECTION_SCHEMA = "rpnh/ordinary_workflow_reuse_ingress_selection/v1"
WORKER_SCHEMA = "rpnh/workflow_reuse_ingress_worker_spec/v1"
HISTORY_EXTENSION = "rpnh.workflow_reuse_ingress_observation/v1"
# The actual source owner must issue this purpose for the precisely named,
# authorized destination and this durable use. The string never grants access.
PURPOSE = "ordinary-workflow-ingress-copy"


class ReuseIngressError(ValueError):
    """Safe selected-source failure without copying a path, config or body."""


def _catalog():
    schemas, types, paths = registry_read_schema_data()
    return SchemaCatalog(schemas=schemas, types=types, schema_paths=paths)


def _safe_source_error(exc):
    code = getattr(exc, "code", None)
    if type(code) is not str or re.fullmatch(r"[A-Z][A-Z0-9_]{1,79}", code) is None:
        code = "SELECTED_REUSE_SOURCE_UNAVAILABLE"
    return ReuseIngressError(code)


@dataclass(frozen=True, slots=True)
class ReuseIngressSelection:
    """Inert private locator and current intended use, not a grant."""
    source: SourceSelection
    resource: SourceQualifiedResourceRef
    read_host_config: Path = field(repr=False)
    purpose: str
    destination: str
    node_id: str
    port_id: str
    artifact_id: str

    def __post_init__(self):
        if type(self.source) is not SourceSelection or type(self.resource) is not SourceQualifiedResourceRef:
            raise ReuseIngressError("exact source task and resource required")
        if self.source.source_ref.source_id != self.resource.source_id:
            raise ReuseIngressError("exact source task and resource differ")
        if (not isinstance(self.read_host_config, Path) or not self.read_host_config.is_absolute()
                or ".." in self.read_host_config.parts):
            raise ReuseIngressError("an explicit absolute owner-selected read-host locator is required")
        if self.purpose != PURPOSE:
            raise ReuseIngressError("select the actual authorized ordinary workflow copy purpose")
        try:
            for item in (self.destination, self.node_id, self.port_id, self.artifact_id):
                _require_source_id(item)
        except ValueError:
            raise ReuseIngressError("invalid exact destination or ingress selector") from None

    def validate_graph(self, graph):
        if type(graph) is not AgentWorkflowGraph:
            raise ReuseIngressError("selected ingress requires an ordinary typed workflow graph")
        if (graph.ingress.node_id, graph.ingress.port_id) != (self.node_id, self.port_id):
            raise ReuseIngressError("selected resource ingress differs from the original graph ingress")
        port, = (p for n in graph.nodes if n.node_id == self.node_id
                 for p in n.input_ports if p.port_id == self.port_id)
        if port.artifact_id != self.artifact_id:
            raise ReuseIngressError("selected resource category differs from the original graph ingress")
        if any(n.execution.plugin is not None for n in graph.nodes):
            raise ReuseIngressError("selected reuse supports an ordinary non-plugin graph only")

    def to_document(self):
        return {
            "schema_version": SELECTION_SCHEMA,
            "source_selection": self.source.to_dict(),
            "resource_ref": self.resource.to_dict(),
            "read_host_config": str(self.read_host_config),
            "purpose": self.purpose,
            "destination": self.destination,
            "ingress": {"node_id": self.node_id, "port_id": self.port_id,
                        "artifact_id": self.artifact_id},
        }

    def public_selection(self):
        # This is the human's selected data, not a source proof or authority.
        # Do not display the path or any read-host configuration content.
        result = self.to_document()
        del result["read_host_config"]
        return result

    @classmethod
    def from_document(cls, value):
        try:
            if (type(value) is not dict or set(value) != {
                    "schema_version", "source_selection", "resource_ref",
                    "read_host_config", "purpose", "destination", "ingress"}
                    or value["schema_version"] != SELECTION_SCHEMA):
                raise ReuseIngressError("invalid selected reuse document")
            source = value["source_selection"]
            ingress = value["ingress"]
            if (type(source) is not dict or set(source) != {"source_ref", "access_path"}
                    or type(ingress) is not dict
                    or set(ingress) != {"node_id", "port_id", "artifact_id"}
                    or type(value["read_host_config"]) is not str):
                raise ReuseIngressError("invalid exact source or ingress selection")
            catalog = _catalog()
            return cls(
                SourceSelection(SourceQualifiedVersionRef.from_dict(
                    source["source_ref"], catalog=catalog), source["access_path"]),
                SourceQualifiedResourceRef.from_dict(value["resource_ref"], catalog=catalog),
                Path(value["read_host_config"]),
                value["purpose"], value["destination"], ingress["node_id"],
                ingress["port_id"], ingress["artifact_id"])
        except ReuseIngressError:
            raise
        except (TypeError, ValueError, KeyError, OSError):
            raise ReuseIngressError("invalid exact selected reuse document") from None


def read_selection(path: Path, graph: AgentWorkflowGraph):
    try:
        value = strict_json(path.read_bytes(), path="workflow-reuse-selection")
        selector = ReuseIngressSelection.from_document(value)
        selector.validate_graph(graph)
        return selector
    except ReuseIngressError:
        raise
    except (OSError, UnicodeError, TypeError, ValueError):
        raise ReuseIngressError("selected reuse declaration unavailable") from None


def review_selection_arguments(value: str):
    raw_paths, boundary, prompt = value.partition(" -- ")
    paths = shlex.split(raw_paths)
    if not boundary or len(paths) != 2 or not prompt.strip():
        raise ValueError("usage: /workflow-reuse GRAPH.json SELECTION.json -- PROMPT")
    return Path(paths[0]), Path(paths[1]), prompt


def display_selection(selector):
    from .basic_terminal import terminal_text
    return terminal_text(json.dumps(selector.public_selection(), ensure_ascii=False,
                                    indent=2), multiline=True)


@dataclass(frozen=True, slots=True)
class _ResolvedIngress:
    """Process-local trusted Worker observation, not serialized or user-parsed.

    Only the actual new registered request input receives this extension.
    """
    owner_input: object = field(repr=False)
    observation_json: str = field(repr=False)

    def publication_extension(self):
        return {HISTORY_EXTENSION: json.loads(self.observation_json)}


def _selected_source_session(selection):
    from .collaboration.read_host_config import load_read_host_config
    from .collaboration.registry_read_session import RegistryReadSession
    config = load_read_host_config(selection.read_host_config)
    original = config.request.selection
    if config.request.purpose != selection.purpose:
        raise ReuseIngressError("selected read-host purpose differs from current requested use")
    selected = tuple(s for s in original.sources if s == selection.source)
    if len(selected) != 1:
        raise ReuseIngressError("exact source task/version/access path not configured")
    # Use original request, grant and limits; retain the original SourceSet
    # manifest/resolver when present. Never open any other selected source.
    if type(original) is ExplicitSources:
        subset = ExplicitSources(selected)
    elif type(original) is SelectedSourceSet:
        subset = SelectedSourceSet(original.source_set_ref, selected)
    else:
        raise ReuseIngressError("unsupported original source selection")
    return RegistryReadSession(replace(config.request, selection=subset), config.binding)


def resolve_fresh_ingress(selection):
    """One lawful source window. No caller proof, preloaded body or reissue.

    Owner configuration and the actual use/destination must independently permit
    this durable local copy, later legitimate use and actual selected processing.
    If authority only permits display/governed delivery or requires a future
    task ID or continuing revocation linkage, this mode must not be selected.
    Without a trustworthy existing *same* actual native proof, obtain the
    minimal original registered-output proof. No old token is carried here.
    """
    from .material_types import decode_agent_text, AGENT_TEXT_SCHEMA
    from .run import OwnerInput
    if type(selection) is not ReuseIngressSelection:
        raise TypeError("selected reuse ingress must be a typed declaration")
    session = None
    first = None
    try:
        session = _selected_source_session(selection)
        cut = session.capture_cut(selection.resource.source_id)
        proof_page = session.query_product_origin_v1(
            selection.resource, cut, include=("producer_execution",))
        proof = proof_page["root_proof"]
        if (proof_page["root"] != selection.resource.to_dict()
                or proof_page["source_cut"] != cut.to_dict()
                or proof_page["coverage"]["state"] != "complete"
                or proof_page["continuation"] is not None
                or proof["root_role"] != "registered_output"):
            raise ReuseIngressError("exact completed registered output not established")
        # Original material and export decisions are independent. Authorize
        # this destination before reading the selected body; neither approval
        # nor one current cut implies future revocation or cross-store atomicity.
        session.authorize_export((selection.resource,), destination=selection.destination,
                                 at_cuts={selection.resource.source_id: cut})
        material = session.read_material(resource_ref=selection.resource, at_cut=cut,
                                         include_digest=False)
        if (material["resource_ref"] != selection.resource.to_dict()
                or material["source_cut"] != cut.to_dict()
                or material["status"] != "ok"):
            raise ReuseIngressError("exact selected resource body not established")
        payload = material["bytes"]
        # This is a foreign source. The schema name alone is not proof of the
        # stock wire type. Use the existing material codec without re-encoding.
        decode_agent_text(payload, content_schema_ref=material["content_schema_ref"],
                          media_type=material["media_type"])
        observation = {
            "status": "untracked_read_then_registered_local_input",
            "source_task": selection.source.source_ref.to_dict(),
            "resource_ref": material["resource_ref"],
            "source_head": dict(material["source_cut"]["head"]),
            "access_revision": material["access_revision"],
            "origin_access_revision": proof_page["access_revision"],
            "root_proof": proof,
            "content_schema_ref": material["content_schema_ref"],
            "media_type": material["media_type"],
            "byte_count": material["byte_count"],
            "integrity": material["integrity"],
            "purpose": selection.purpose,
            "destination": selection.destination,
            "ingress": {"node_id": selection.node_id, "port_id": selection.port_id,
                        "artifact_id": selection.artifact_id},
        }
        return _ResolvedIngress(
            OwnerInput(AGENT_TEXT_SCHEMA, payload, "Explicit reused registered TEXT workflow input"),
            json.dumps(observation, ensure_ascii=False, separators=(",", ":")))
    except BaseException as exc:
        first = exc
        if isinstance(exc, (KeyboardInterrupt, SystemExit, ReuseIngressError)):
            raise
        raise _safe_source_error(exc) from None
    finally:
        if session is not None:
            try:
                session.close()
            except BaseException as exc:
                if first is None:
                    if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                        raise
                    raise _safe_source_error(exc) from None
                # The original first failure/interrupt is authoritative.
                # Neither a partial body nor a close error admits the target.
