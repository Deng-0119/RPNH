"""Bound model-visible metadata of one already registered, authorized catalog result.

This is a representation only. No Registry read, action, grant, index or cursor snapshot.
"""
from copy import deepcopy
from typing import Mapping
from cpn.rpnh.registry.schema_catalog import canonical_json
from .models import AgentLoopState


def _fits(value, cap):
    return len(canonical_json(value)) <= cap


def _next(page, n):
    value = page["offset"] + n
    return value if value < page["total_count"] else None


def _header(page, ref, n, mode, *, query_available):
    nxt = _next(page, n)
    continuation = ({"query":page["query"],"view":page["view"],
                     "offset":nxt,"page_size":page["page_size"]}
                    if nxt is not None and query_available else None)
    result = {"kind":"registry_resource_catalog_delivery/v1",
              "source_action_ref":dict(ref),"source_result_count":page["result_count"],
              "source_next_offset":page["next_offset"],"source_total_count":page["total_count"],
              "query":page["query"],"view":page["view"],"offset":page["offset"],
              "page_size":page["page_size"],"delivered_count":n,
              "row_mode":mode,"next_offset":nxt,"continuation":continuation,
              "continuation_scope":"fresh_authorized_firing_view_not_frozen",
              "authority":"metadata_only_no_new_grant","rows":[]}
    if nxt is not None and not query_available:
        result["continuation_status"]="unavailable_without_selected_query_tool"
    return result


def render_registry_catalog_delivery(action, source_action_ref, *, max_bytes,
                                     tool_names=(), located_inputs=()):
    """Render only the selected actual settled query metadata; other actions unchanged."""
    page = action.result_metadata
    if (action.tool_name != "query_registry_resources"
            or action.state is not AgentLoopState.ACTION_APPLIED
            or action.tool_error_ref is not None
            or not isinstance(page, Mapping)
            or page.get("kind") != "registry_resource_catalog/v1"):
        return page
    if type(max_bytes) is not int or max_bytes < 128:
        raise ValueError("registry catalog presentation limit is invalid")
    if (not isinstance(source_action_ref, Mapping)
            or set(source_action_ref) != {"entity_type","logical_id","version_id"}
            or source_action_ref["entity_type"] != "agent_action/v2"):
        raise ValueError("registry catalog presentation requires its exact source action")
    if _fits(page,max_bytes):
        return page  # identical stock canonical/readable behavior
    query_available = "query_registry_resources" in tool_names
    for n in range(len(page["rows"]),0,-1):
        out = _header(page,source_action_ref,n,"complete",query_available=query_available)
        out["rows"] = page["rows"][:n]
        if _fits(out,max_bytes):
            return out
    if page["rows"]:
        row=page["rows"][0]
        locator={key:row[key] for key in ("resource_id","resource_version_id","currentness","settlement_status")}
        attachment=row.get("content_role")=="user_attachment_member"
        if attachment:
            locator.update({key:row[key] for key in ("content_role","availability")})
        out=_header(page,source_action_ref,1,"locator_only",query_available=query_available)
        # Moving to the next candidate is not delivering the first row's detail.
        out["delivered_count"]=0;out["located_candidate_count"]=1
        out["details_status"]="full_metadata_not_delivered"
        out["omitted_fields"]="all_original_row_fields_not_explicitly_shown"
        out["rows"]=[locator]
        if query_available:
            out["exact_metadata_query"]={"query":row["resource_version_id"],"view":page["view"],"offset":0,"page_size":1}
            out["exact_metadata_query_scope"]="fresh_authorized_view; if still locator_only report missing details"
        if "request_resource" in tool_names:
            out["request_resource_if_authorized"]={"resource_id":row["resource_id"],"resource_version_id":row["resource_version_id"],"access_mode":"read"}
            out["resource_request_scope"]="use only its actual returned locator and original selected rights"
        if "read_file" in tool_names:
            for item in located_inputs:
                rr=item.resource_ref
                if (str(rr.resource_id)==row["resource_id"] and
                        str(rr.resource_version_id)==row["resource_version_id"]):
                    out["existing_selected_read_path"]=item.sandbox_path
                    break
        # The source's metadata path alone never authorizes a read.
        if not _fits(out,max_bytes):
            for key in ("resource_request_scope","request_resource_if_authorized",
                        "existing_selected_read_path","exact_metadata_query_scope",
                        "exact_metadata_query"):
                # At smaller bounds preserve only complete coherent hint pairs.
                if key in {"resource_request_scope","exact_metadata_query_scope"}:
                    counterpart=("request_resource_if_authorized" if key=="resource_request_scope" else "exact_metadata_query")
                    out.pop(key,None);out.pop(counterpart,None)
                elif key=="existing_selected_read_path":
                    out.pop(key,None)
                if _fits(out,max_bytes):break
        # A locator is useful only with a visible actual selected exact
        # metadata-query route or an already located exact read path. A merely
        # conditional resource request without either is not proof of access.
        if (_fits(out,max_bytes) and ("exact_metadata_query" in out
                                    or "existing_selected_read_path" in out)):
            optional=("relative_path","file_name","description_summary",
                      "description_summary_truncated","content_role","availability",
                      "attachment_id","attachment_ordinal","media_type","size_bytes")
            for key in optional:
                if key not in row or key in locator:continue
                trial=deepcopy(out);trial["rows"][0][key]=row[key]
                if _fits(trial,max_bytes):out=trial
            if isinstance(row.get("lineage"),Mapping) and "supersedes_ref" in row["lineage"]:
                trial=deepcopy(out);trial["rows"][0]["supersedes_ref"]=row["lineage"]["supersedes_ref"]
                if _fits(trial,max_bytes):out=trial
            return out
    # Not a normal terminal page, not empty data, and no cursor advance.
    return {"kind":"registry_catalog_delivery_limit/v1",
            "retry_same_offset_or_narrow":True,"status":"no_candidate_delivered"}
