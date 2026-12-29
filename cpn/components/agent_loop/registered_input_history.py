"""Optional normal history representation of older successful formal input reads.

No Registry lookup, state mutation, tool invocation or source grant here.
The stock renderer and both original byte bounds have completed before this
operation. The caller supplies actual positions from the same history walk.
"""
from collections import Counter
from collections.abc import Mapping
from cpn.rpnh.registry.publication import _ref_payload, _resource_from_payload, _version_from_payload
from cpn.rpnh.registry.schema_catalog import canonical_json
from .compact import prior_tool_result_reference
from .models import AgentActionRecord, AgentLoopState

def replace_older_registered_input_pages(messages, candidates, *, formal_inputs,
        located_inputs, tool_names, input_path, byte_limit):
    """Select exact existing references only when their bounded content shrinks."""
    if "read_file" not in tool_names:
        return messages
    # Counts use the current already selected formal and located collections;
    # they never ask a second question of the Registry. Duplicates cannot
    # represent a unique original read_file(path) target.
    try:
        formal = Counter((i.resource_ref, input_path(i.resource_ref)) for i in formal_inputs)
        path_counts = Counter(i.sandbox_path for i in located_inputs)
        located = Counter((i.resource_ref, i.sandbox_path) for i in located_inputs)
    except (AttributeError, TypeError, ValueError):
        return messages
    changed = None
    for position, action_ref, action in candidates:
        # All originals have already been rendered successfully. These are
        # optional local eligibility decisions only; not a substitute for
        # the original actual source/read/settlement or next real tool call.
        try:
            if (type(action) is not AgentActionRecord or
                    action.state is not AgentLoopState.ACTION_APPLIED or
                    action.tool_name != "read_file" or action.tool_error_ref is not None or
                    not isinstance(action.arguments, Mapping) or
                    not isinstance(action.result_metadata, Mapping)):
                continue
            result = action.result_metadata
            if (set(result) != {"kind","path","resource_ref","use_receipt_ref"}
                    or result["kind"] != "registered_file_read/v1"
                    or action.arguments.get("path") != result["path"]):
                continue
            resource = _resource_from_payload(result["resource_ref"])
            receipt = _version_from_payload(result["use_receipt_ref"])
            path = result["path"]
            if (receipt.entity_type != "resource_delivery/v1" or
                    action.result_refs != (resource.as_version_ref(),receipt) or
                    path != input_path(resource) or formal[(resource,path)] != 1 or
                    path_counts[path] != 1 or located[(resource,path)] != 1):
                continue
            current = messages[position]
            if (current.get("role") != "tool" or
                    current.get("tool_call_id") != action.tool_call_id or
                    type(current.get("content")) is not str):
                continue
            projection = prior_tool_result_reference(result, _ref_payload(action_ref))
            content = canonical_json(projection).decode("utf-8")
            if (len(content.encode("utf-8")) > byte_limit or
                    len(canonical_json(content)) >= len(canonical_json(current["content"]))):
                continue
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            # Optional unsupported old/current identity or projection: retain
            # original already bounded A. Original renderer failures are not
            # caught here and retain their existing primary error semantics.
            continue
        if changed is None:
            changed = list(messages)
        changed[position] = dict(current, content=content)
    return messages if changed is None else tuple(changed)
