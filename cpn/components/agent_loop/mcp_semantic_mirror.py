"""Selected model-visible MCP mirror, never a Registry/raw/permission operation."""
from __future__ import annotations
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import json
import math

KIND = "managed_mcp_semantic_mirror/v1"
SOURCE = "rpnh/mcp_call_observation/v1"
FIELDS = {"schema_version", "remote_name", "result", "business_status", "protocol_validation", "output_validation"}
RAW_FIELDS = {"content", "structuredContent", "isError"}

def compact_json(x):
    return json.dumps(x, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)

def _pairs(pairs):
    out = {}
    for k,v in pairs:
        if k in out:
            raise ValueError("duplicate JSON key")
        out[k] = v
    return out

def _integer(s):
    if s == "-0":
        raise ValueError("negative zero integer is lexically ambiguous")
    return int(s)

def _invalid_constant(_):
    raise ValueError("nonfinite JSON number")

def _parse(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_int=_integer,
                      parse_float=Decimal, parse_constant=_invalid_constant)

def typed_equal(parsed, value):
    """Compare strict JSON values without bool/int or rounded-number equivalence."""
    if type(parsed) is dict and type(value) is dict:
        return parsed.keys() == value.keys() and all(typed_equal(parsed[k],value[k]) for k in parsed)
    if type(parsed) is list and type(value) is list:
        return len(parsed)==len(value) and all(typed_equal(a,b) for a,b in zip(parsed,value))
    if type(parsed) is Decimal and type(value) is float:
        if not parsed.is_finite() or not math.isfinite(value):
            return False
        canonical = Decimal(str(value))
        return parsed == canonical and (not parsed.is_zero() or parsed.is_signed()==canonical.is_signed())
    if type(parsed) is float or type(value) is float:
        return False
    return type(parsed) is type(value) and type(value) in (str,int,bool,type(None)) and parsed == value

def text_represents(text, value):
    # For scalar/list strings only exact literal text qualifies. A quoted JSON
    # string can be a Python-SDK bytes mirror OR meaningful literal quotation.
    # Without selected producer/encoding proof this candidate preserves both.
    if type(value) is str:
        return text == value
    try:
        return typed_equal(_parse(text),value)
    except (ValueError, TypeError, RecursionError, InvalidOperation, OverflowError):
        return False

def classify(output):
    """Only successful, schema-validated, wholly mirrored bare-text outputs."""
    if (type(output) is not dict or output.keys()!=FIELDS
        or output["schema_version"]!=SOURCE or type(output["remote_name"]) is not str
        or not output["remote_name"]
        or output["business_status"]!="returned" or output["protocol_validation"]!="valid"
        or output["output_validation"]!="valid"):
        return None
    raw=output["result"]
    if type(raw) is not dict or raw.keys()!=RAW_FIELDS or raw["isError"] is not False:
        return None
    blocks, structured=raw["content"],raw["structuredContent"]
    if type(blocks) is not list or not blocks or type(structured) is not dict:
        return None
    if any(type(b) is not dict or b.keys()!={"type","text"} or b["type"]!="text" or type(b["text"]) is not str for b in blocks):
        return None
    texts=[b["text"] for b in blocks]
    if len(texts)==1 and text_represents(texts[0],structured):
        return "json_object"
    if structured.keys()!={"result"}:
        return None
    result=structured["result"]
    if type(result) is list:
        if len(texts)==len(result) and all(text_represents(t,v) for t,v in zip(texts,result)):
            return "ordered_list"
    elif len(texts)==1 and text_represents(texts[0],result):
        return "wrapped_value"
    return None

def projection(result_metadata, action_ref, *, reader_available, selected):
    """Projection only from exact authorized action renderer; no guessed source/reader."""
    from cpn.components.agent_loop.managed_output import validate_managed_locator
    if selected is not True:
        return None
    if (type(result_metadata) is not dict or result_metadata.keys()!={"kind","output","terminal_receipt_ref"}
        or result_metadata["kind"]!="managed_native_plugin_result/v1" or type(reader_available) is not bool):
        return None
    validate_managed_locator(action_ref,result_metadata["terminal_receipt_ref"])
    output=result_metadata["output"]
    form=classify(output)
    if form is None:
        return None
    value={"kind":KIND,"agent_action_ref":deepcopy(action_ref),
           "terminal_receipt_ref":deepcopy(result_metadata["terminal_receipt_ref"]),
           "reader":"read_managed_output" if reader_available else None,
           "source_schema_version":SOURCE,"remote_name":output["remote_name"],
           "business_status":output["business_status"],"protocol_validation":output["protocol_validation"],
           "output_validation":output["output_validation"],
           "result":{"structuredContent":deepcopy(output["result"]["structuredContent"]),"isError":False},
           "omitted_content_exact_mirror":form}
    if reader_available:
        value["raw_total_chars"]=len(compact_json(output))
    return value

def select_after_stock(stock_message, candidate, *, max_bytes, group_messages, occurrence_index, group_byte_limit):
    """Prefer a complete shorter semantic copy; preserve old group on any lack of fit.
    
    Caller must provide the single authorized occurrence collected during stock
    action rendering, not discover candidates by parsing untrusted model text.
    Stock reductions run first; explicit reader calls aren't candidates.
    """
    if candidate is None:
        return stock_message
    if group_messages[occurrence_index]!=stock_message or stock_message.get("role")!="tool":
        raise ValueError("candidate position is not the stock tool occurrence")
    old=stock_message["content"]
    try:
        visible=json.loads(old)
    except (ValueError, TypeError):
        return stock_message
    if (type(visible) is not dict or visible.get("agent_action_ref")!=candidate["agent_action_ref"] or
        visible.get("terminal_receipt_ref")!=candidate["terminal_receipt_ref"] or
        visible.get("reader")!=candidate["reader"]):
        return stock_message
    # Default render or exact automatic first page, never the model's explicit raw read.
    if visible.get("kind")=="managed_native_plugin_result/v1":
        complete=True
    elif visible.get("kind")=="managed_output_page/v1" and visible.get("offset_chars")==0:
        complete=visible.get("truncated") is False
    else:
        return stock_message
    new=compact_json(candidate)
    if len(new.encode("utf-8"))>max_bytes:
        return stock_message
    if complete and len(new.encode("utf-8"))>=len(old.encode("utf-8")):
        return stock_message
    proposed=deepcopy(list(group_messages))
    revised=dict(stock_message,content=new)
    proposed[occurrence_index]=revised
    if len(compact_json(proposed).encode("utf-8"))>group_byte_limit:
        return stock_message
    return revised


def _validate_selected_projection(value):
    from .managed_output import validate_managed_locator
    fields={"kind","agent_action_ref","terminal_receipt_ref","reader","source_schema_version",
            "remote_name","business_status","protocol_validation","output_validation",
            "result","omitted_content_exact_mirror"}
    if (type(value) is not dict or value.get("kind")!=KIND or
            value.get("reader") not in (None,"read_managed_output") or
            set(value)!=fields|({"raw_total_chars"} if value.get("reader") is not None else set()) or
            value.get("source_schema_version")!=SOURCE or
            type(value.get("remote_name")) is not str or not value["remote_name"] or
            value.get("business_status")!="returned" or
            value.get("protocol_validation")!="valid" or value.get("output_validation")!="valid" or
            value.get("omitted_content_exact_mirror") not in ("json_object","ordered_list","wrapped_value") or
            type(value.get("result")) is not dict or set(value["result"])!={"structuredContent","isError"} or
            type(value["result"]["structuredContent"]) is not dict or value["result"]["isError"] is not False or
            (value.get("reader") is not None and (type(value["raw_total_chars"]) is not int or value["raw_total_chars"]<0))):
        raise ValueError("invalid selected MCP semantic result")
    validate_managed_locator(value["agent_action_ref"],value["terminal_receipt_ref"])

def exact_raw_locator(projected):
    """Only for an already authorized reader on retained projection under tighter batch fit."""
    _validate_selected_projection(projected)
    if projected["reader"] is None:
        return None
    return {"kind":"tool_result_reference/v1","result_kind":"managed_output_page/v1",
            "agent_action_ref":deepcopy(projected["agent_action_ref"]),
            "terminal_receipt_ref":deepcopy(projected["terminal_receipt_ref"]),
            "reader":"read_managed_output","offset_chars":0,"total_chars":projected["raw_total_chars"]}

def reduce_retained_projection(content,max_bytes):
    """Candidate branch within existing reducers; not a separate public reader.
    
    For a previously projected trusted model-visible occurrence only; no raw
    lookup. A tighter budget either preserves the entire typed body, or an
    already authorized exact-raw reader locator, or the existing no-reader error.
    """
    projected=json.loads(content)
    _validate_selected_projection(projected)
    if type(max_bytes) is not int or max_bytes<1:
        raise ValueError("projection byte limit must be positive")
    if len(content.encode("utf-8"))<=max_bytes:
        return content
    locator=exact_raw_locator(projected)
    if locator is None:
        raise ValueError("managed MCP projection cannot be truncated without a callable reader")
    value=compact_json(locator)
    if len(value.encode("utf-8"))>max_bytes:
        raise ValueError("managed MCP projection budget cannot fit the exact raw locator")
    return value

def can_retire_projection(projected):
    """Extend existing no-reader retirement guard to the selected visible kind."""
    return exact_raw_locator(projected) is not None


def eligible_managed_action(action, action_ref):
    """Only source occurrence from the real stock settled history walk."""
    from .models import AgentActionRecord, AgentLoopState
    from collections.abc import Mapping
    if (type(action) is not AgentActionRecord
            or action.state is not AgentLoopState.ACTION_APPLIED
            or action.tool_error_ref is not None
            or action.tool_name in {"read_managed_output", "read_action_output", "read_tool_program_output"}
            or getattr(action_ref, "entity_type", None) != "agent_action/v3"
            or not isinstance(action.managed_action, Mapping)
            or action.managed_action.get("outcome") != "returned"
            or not isinstance(action.result_metadata, Mapping)):
        return False
    result = action.result_metadata
    return (result.get("kind") == "managed_native_plugin_result/v1"
            and result.get("output") == action.managed_action.get("output")
            and result.get("terminal_receipt_ref") == action.managed_action.get("terminal_receipt_ref")
            and isinstance(result.get("output"), Mapping)
            and result["output"].get("schema_version") == SOURCE)


def select_history_mirrors(messages, candidates, *, reader_available, max_bytes, group_byte_limit):
    """Select only actual fresh source occurrences after stock, preserving each group."""
    from .compact import _message_groups
    from cpn.rpnh.registry.publication import _ref_payload
    if not candidates:
        return messages
    by_position={position:(action_ref,action) for position,action_ref,action in candidates}
    if len(by_position)!=len(candidates):
        raise ValueError("duplicate managed MCP semantic occurrence")
    updated=[]; start=0
    for stock_group in _message_groups(messages):
        group=list(stock_group)
        for offset,stock in enumerate(stock_group):
            origin=by_position.get(start+offset)
            if origin is None:
                continue
            ref,action=origin
            if (not eligible_managed_action(action,ref) or
                    stock.get("tool_call_id")!=action.tool_call_id):
                continue
            # Actual immutable source refs and the current catalogue determine
            # reader availability. A raw Reader action cannot populate this map.
            candidate=projection(action.result_metadata,_ref_payload(ref),
                reader_available=reader_available,selected=True)
            if candidate is not None:
                group[offset]=select_after_stock(stock,candidate,max_bytes=max_bytes,
                    group_messages=group,occurrence_index=offset,group_byte_limit=group_byte_limit)
        updated.extend(group)
        start+=len(stock_group)
    return tuple(updated)
