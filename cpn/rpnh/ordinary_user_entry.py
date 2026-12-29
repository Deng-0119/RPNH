"""Selected ordinary human request presentation; no new execution authority.

Only the explicit Basic host submission, original TaskControl lease and
immutable scoped exact input pair can select this projection. A public task
document or equal text cannot do so. The ordinary recipe already has the
exact firing input lineage and its ordinary llm_prompt delivery.
"""
from __future__ import annotations

import json

from .registry.publication import _ref_payload, _version_from_payload
from .registry.resource_service import _resource_payload
from .registry.resources import ResourceVersionRef
from .registry.schema_catalog import canonical_json

_CHOICE = {"choice_id": "ordinary_user_request_origin",
           "selected_option": "explicit_human_basic/v1"}
_STOCK = {"role": "user",
          "content": "Complete the exact registered request using only the declared tools."}


def eligible_direct_spec(spec):
    """Shape restricts an already selected trusted entry; never establishes origin."""
    from .agent_tasks import AgentStage, AgentTaskSpec
    return (type(spec) is AgentTaskSpec
            and spec.stages == (AgentStage("worker",
              "Complete the requested task and return its result."),)
            and spec.workflow_graph is None and not spec.execution_profiles
            and not spec.registered_execution_sources and not spec.selected_text_inputs
            and spec.selected_skill_text is None and spec.selected_reuse_ingress is None
            and spec.stable_message_session is None)


def _scope_pair(service, owner, canonical_context):
    """Read one original immutable scope cut, cache only refs (never a body)."""
    scope_ref = canonical_context.authority_decision_ref
    control = owner.control
    original = owner.original_input_ref.as_version_ref()
    key = (scope_ref, original)
    cached = getattr(control, "_direct_user_entry_scope", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    scope = service.kernel._exact_object(
        scope_ref, expected_type="user_authority_decision/v1").metadata
    # This exact selection was made by the explicit human host, not inferred
    # from schema, body, label, path, stage, or a generic model-set option.
    pair = None
    if (scope.get("status") == "effective"
            and scope.get("authority_kind") == "scope"
            and scope.get("user_principal_ref") == _ref_payload(owner.principal_ref)
            and _CHOICE in scope.get("selected_choices", [])):
        refs = tuple(_version_from_payload(value)
                     for value in scope["governed_artifact_refs"])
        entries = tuple(choice["selected_option"] for choice in scope["selected_choices"]
                        if choice["choice_id"] == "ordinary_user_request_entry")
        if len(entries) == 1:
            selected = _version_from_payload(json.loads(entries[0]))
            if (selected.entity_type == "resource_version/v1" and selected != original
                    and selected in refs and original in refs and owner.identity.task_ref in refs):
                pair = ResourceVersionRef(selected.entity_id, selected.version_id)
    control._direct_user_entry_scope = (key, pair)
    return pair


def selected_prompt_messages(service, execution, initialization, target, catalog,
        prompt_ref, catalog_ref, messages, *, located_payloads=None,
        owner_input_authority_ref=None, owner_reentry_prompt=None):
    """One common projection for normal, pressure, compaction and recovery.

    Existing exact firing authority and its already read payload are used.
    The unchanged stock path is retained if the scoped selected input cannot
    be used. Owner revision/reentry and feedback retain stock semantics.
    """
    owner = getattr(service, "owner", None)
    if (not getattr(getattr(owner, "control", None), "_direct_user_entry", False)
            or owner_reentry_prompt is not None):
        return messages
    original = owner.original_input_ref
    # Normal uses the actual frozen request_boundary selection, not the
    # live input. Pressure/compaction use the owner current projection that
    # the same owner updates from the immutable revisions on resume/edit.
    current = (_ref_payload(owner.current_input_ref.as_version_ref())
               if owner_input_authority_ref is None else owner_input_authority_ref)
    if current != _ref_payload(original.as_version_ref()):
        return messages
    op = execution.operation
    # Exclude projected/substituted/unclaimed input and every other port.
    # The registered spec resolves the real compiled request port ID.
    if op.spec.transport != "llm" or op.spec.llm_prompt_port_id is None:
        return messages
    matches = tuple(item for item in op.inputs
                    if item.port_id == op.spec.llm_prompt_port_id)
    if len(matches) != 1:
        return messages
    item, = matches
    if (item.claimed_token_ref is None or item.projected_payload is not None
            or item.source_resource_ref is not None
            or item.substituted_content_schema_id is not None):
        return messages
    entry = _scope_pair(service, owner, op.canonical.context)
    if entry is None or item.resource_ref != entry:
        return messages
    located = initialization.located_inputs
    selected = tuple(i for i, inp in enumerate(located)
                     if inp.resource_ref == entry
                     and inp.semantic_name == op.spec.llm_prompt_port_id)
    if len(selected) != 1:
        return messages
    index, = selected
    # Normal preparation already captured the exact authorized source.
    # Compaction has projected the same exact registered input and the verified
    # operation authority already holds its unprojected bytes; no new read.
    payload = (item.consumer_payload if located_payloads is None
               else located_payloads[index])
    try:
        task = json.loads(payload)
    except (TypeError, UnicodeError, ValueError):
        return messages
    if not isinstance(task, str) or not task.strip():
        return messages
    positions = tuple(i for i, msg in enumerate(messages) if msg.get("role") == "user")
    if len(positions) != 1 or messages[positions[0]] != _STOCK:
        return messages
    position, = positions
    selected_messages = list(messages)
    selected_messages[position] = {"role": "user", "content": task}
    # Use the already existing target/window estimator for the whole initial
    # envelope; do not invent a text size/call/time limit or truncate text.
    # Subsequent pressure still includes the actual complete messages/history.
    if target.context_window_tokens is not None:
        from cpn.components.agent_loop.compact import ContextPressurePolicy, should_compact
        from cpn.components.agent_loop.request_envelope_materialization import materialize_agent_request_envelope
        initial = materialize_agent_request_envelope(
            model_condition=target.model_condition, max_output_tokens=target.max_output_tokens,
            system_content=initialization.payload.decode("utf-8"),
            prompt_messages=selected_messages, history_messages=(),
            tool_descriptors=catalog.tool_descriptors,
            source_prompt_ref=_resource_payload(prompt_ref),
            tool_catalog_ref=_resource_payload(catalog_ref))
        policy = ContextPressurePolicy(target.context_window_tokens, target.max_output_tokens)
        if should_compact(policy, canonical_json(initial)):
            return messages
    return selected_messages
