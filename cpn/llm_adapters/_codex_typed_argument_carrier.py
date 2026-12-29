"""Opt-in outer JSON carrier for the exact stock literal write_file branch.

This module translates representation only. Original Registry tool validation,
current permission and execution are deliberately not here.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Mapping


class TypedCarrierError(ValueError):
    """The selected outer carrier cannot be interpreted without guessing."""


@dataclass(frozen=True)
class SelectedLiteralCarrier:
    schema_bytes: bytes
    instructions: str


@dataclass(frozen=True)
class _JSONNumber:
    # Keep finite JSON floating-point lexemes in invalid typed fields.
    # Integer values retain normal JSON integer semantics, not spelling (-0 -> 0).
    # Valid typed literal fields are strings or nullable optional sentinels.
    # The original tool validator, not this carrier, interprets those values.
    lexeme: str


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TypedCarrierError("typed outer response repeats a JSON property")
        result[key] = value
    return result


def _nonfinite(_value):
    raise TypedCarrierError("typed outer response has a non-finite JSON number")


def _literal_json(value):
    if type(value) is _JSONNumber:
        return value.lexeme
    if type(value) is dict:
        return "{" + ",".join(
            json.dumps(k, ensure_ascii=True) + ":" + _literal_json(value[k])
            for k in sorted(value)) + "}"
    if type(value) is list:
        return "[" + ",".join(_literal_json(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":"))


def select_literal_carrier(
        request: Mapping[str, Any], *, response_schema: Path,
        original_instructions: str) -> SelectedLiteralCarrier | None:
    """Choose the new format only for the actual declared original descriptor."""
    if request.get("tool_choice") != "auto":
        return None
    from cpn.components.agent_loop.tool_catalog import build_agent_tool_catalog

    stock = build_agent_tool_catalog(tool_names=("write_file",)).tool_descriptors[0]
    expected = {"type": "function", "function": {
        "name": stock["name"], "description": stock["description"],
        "parameters": stock["arguments"]}}
    matches = [tool for tool in request["tools"]
               if isinstance(tool.get("function"), Mapping)
               and tool["function"].get("name") == "write_file"]
    if (len(matches) != 1 or json.dumps(matches[0], ensure_ascii=True, sort_keys=True,
                                        separators=(",", ":"), allow_nan=False)
            != json.dumps(expected, ensure_ascii=True, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)):
        return None
    # The literal branch and nullable omission fields below are defined only
    # against this exact stock source contract. No inferred custom capability.
    literal = stock["arguments"]["oneOf"][0]
    if literal != {"type": "object", "additionalProperties": False,
                   "properties": {
                       "path": {"type": "string", "minLength": 1},
                       "description": {"type": "string", "minLength": 1, "maxLength": 600},
                       "content": {"type": "string", "minLength": 1},
                       "output_port_id": {"type": "string", "minLength": 1},
                       "outcome_id": {"type": "string", "minLength": 1}},
                   "required": ["path", "description", "content"]}:
        return None
    actual_schema = response_schema.read_bytes()
    packaged = Path(__file__).with_name("codex_subscription_response_format.v1.schema.json")
    if actual_schema != (actual_schema if response_schema == packaged else packaged.read_bytes()):
        return None
    if len(actual_schema) != 861:
        return None
    try:
        schema = json.loads(actual_schema, object_pairs_hook=_unique_object)
    except (ValueError, UnicodeError):
        return None
    item = {"type": "object", "additionalProperties": False,
            "properties": {"id": {"type": "string"}, "name": {"type": "string"},
                           "arguments": {"type": "string"}},
            "required": ["id", "name", "arguments"]}
    # Confirm the complete original stock format contract, not just a basename
    # or one inner field. A different caller-owned schema remains legacy.
    expected_schema = {"type": "object", "additionalProperties": False,
                  "properties": {"protocol": {"type": "string", "enum": ["llm_response_envelope/v1"]},
                                 "text": {"type": ["string", "null"]},
                                 "tool_calls": {"type": "array", "items": item},
                                 "reasoning_content": {"type": ["string", "null"]},
                                 "finish_reason": {"type": ["string", "null"]},
                                 "usage": {"type": "null"}},
                  "required": ["protocol", "text", "tool_calls", "reasoning_content",
                               "finish_reason", "usage"]}
    if (json.dumps(schema, sort_keys=True, separators=(",", ":"))
            != json.dumps(expected_schema, sort_keys=True, separators=(",", ":"))):
        return None
    typed_args = {"type": "object", "additionalProperties": False,
                  "properties": {
                      "path": {"type": "string"},
                      "description": {"type": "string"},
                      "content": {"type": "string"},
                      "output_port_id": {"type": ["string", "null"]},
                      "outcome_id": {"type": ["string", "null"]}},
                  "required": ["path", "description", "content", "output_port_id", "outcome_id"]}
    schema["properties"]["tool_calls"]["items"] = {"anyOf": [
        item, {"type": "object", "additionalProperties": False,
               "properties": {"id": {"type": "string"},
                              "name": {"type": "string", "enum": ["write_file"]},
                              "arguments": typed_args},
               "required": ["id", "name", "arguments"]}]}
    anchor = "declared name, and arguments encoded as a JSON string."
    if original_instructions.count(anchor) != 1:
        return None
    instructions = original_instructions.replace(anchor,
        "declared name, and arguments encoded as a JSON string, except the "
        "stock literal-content write_file may use the typed JSON object. "
        "For that object use null to omit output_port_id or outcome_id. "
        "Keep source_resource_ref and every other tool in JSON-string arguments.")
    return SelectedLiteralCarrier(
        json.dumps(schema, ensure_ascii=True, allow_nan=False,
                   separators=(",", ":")).encode("utf-8"), instructions)


def decode_literal_carrier(text: str) -> tuple[object, int]:
    """Translate only unambiguous selected literal objects; strings stay exact."""
    try:
        response = json.loads(text, object_pairs_hook=_unique_object,
                              parse_float=_JSONNumber, parse_constant=_nonfinite)
        count = 0
        if type(response) is dict and type(response.get("tool_calls")) is list:
            for call in response["tool_calls"]:
                if type(call) is not dict or set(call) != {"id", "name", "arguments"}:
                    continue  # original outer canonicalizer owns this rejection
                args = call["arguments"]
                if type(args) is not dict:
                    continue  # original JSON-string representation is untouched
                if call["name"] != "write_file" or (
                        "source_resource_ref" in args or "json_replacements" in args):
                    raise TypedCarrierError("typed literal write_file arguments are not eligible")
                # This branch only is authorized to use object arguments. Never
                # translate a complex source-copy object into a valid raw call.
                # Keep all other known or unknown fields, wrong values, and
                # required nulls for the original per-action validator.
                literal = dict(args)
                for field in ("output_port_id", "outcome_id"):
                    if field in literal and literal[field] is None:
                        del literal[field]
                call["arguments"] = _literal_json(literal)
                count += 1
        return response, count
    except TypedCarrierError:
        raise
    except (ValueError, TypeError, RecursionError, UnicodeError) as exc:
        raise TypedCarrierError("selected typed outer response is not unambiguous JSON") from exc
