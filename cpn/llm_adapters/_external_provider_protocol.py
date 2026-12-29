"""OpenAI-compatible wire translation private to the external adapter."""

from __future__ import annotations

import json
import http.client
from dataclasses import dataclass
from typing import Any, Mapping, Callable, Iterator

from cpn.rpnh.response_protocol import (
    LLMResponseProtocolError,
    canonicalize_llm_response_payload,
)
from ._common import (
    ResponseEnvelopeError,
    canonical_request_envelope_document,
)


@dataclass(frozen=True, slots=True)
class ChatRequestOptions:
    """Explicit wire choices, independent of provider or exact-model names."""

    token_limit_field: str = "max_tokens"
    service_tier: str | None = None
    prompt_cache_mode: str = "provider_default"
    # None preserves provider-default behavior and the existing wire shape.
    # A HOST opts in only for a route that supports this protocol field.
    parallel_tool_calls: bool | None = None
    # Explicit current direct OpenAI Chat provider contract, never automatic.
    stream_completion_mode: str | None = None

    def __post_init__(self) -> None:
        if self.token_limit_field not in ("max_tokens", "max_completion_tokens"):
            raise ValueError("unsupported token_limit_field")
        if self.service_tier not in (None, "default"):
            raise ValueError("service_tier must be null or default")
        if self.prompt_cache_mode not in ("provider_default", "disabled"):
            raise ValueError("unsupported prompt_cache_mode")
        if (self.parallel_tool_calls is not None
                and type(self.parallel_tool_calls) is not bool):
            raise ValueError("parallel_tool_calls must be a boolean when selected")
        if self.stream_completion_mode not in (None, "openai_chat_sse_v1"):
            raise ValueError("unsupported stream_completion_mode")

    def fields(self, token_limit: int) -> dict[str, object]:
        fields: dict[str, object] = {self.token_limit_field: token_limit}
        if self.service_tier is not None:
            fields["service_tier"] = self.service_tier
        if self.prompt_cache_mode == "disabled":
            # Payload validation also rejects explicit wire breakpoints.
            fields["prompt_cache_options"] = {"mode": "explicit"}
        if self.parallel_tool_calls is not None:
            fields["parallel_tool_calls"] = self.parallel_tool_calls
        return fields

    def as_document(self) -> dict[str, str | bool | None]:
        """Return the explicit non-secret choices for execution provenance."""
        document: dict[str, str | bool | None] = {
            "token_limit_field": self.token_limit_field,
            "service_tier": self.service_tier,
            "prompt_cache_mode": self.prompt_cache_mode,
        }
        if self.parallel_tool_calls is not None:
            document["parallel_tool_calls"] = self.parallel_tool_calls
        if self.stream_completion_mode is not None:
            document["stream_completion_mode"] = self.stream_completion_mode
        return document


def chat_request_options_from_document(value: object) -> ChatRequestOptions:
    required = {"token_limit_field", "service_tier", "prompt_cache_mode"}
    if (not isinstance(value, Mapping) or not required.issubset(value)
            or set(value) - required - {"parallel_tool_calls", "stream_completion_mode"}):
        raise ValueError("request_options contains missing or unsupported fields")
    if "parallel_tool_calls" in value and type(value["parallel_tool_calls"]) is not bool:
        raise ValueError("parallel_tool_calls must be a boolean when selected")
    if ("stream_completion_mode" in value
            and value["stream_completion_mode"] != "openai_chat_sse_v1"):
        raise ValueError("explicit stream_completion_mode is unsupported")
    return ChatRequestOptions(**value)


def _reject_explicit_cache_breakpoints(document: Mapping[str, Any]) -> None:
    """Reject wire control fields, never matching text or tool-schema properties."""
    objects = list(document["messages"]) + list(document["tools"])
    for message in document["messages"]:
        content = message.get("content")
        if isinstance(content, list):
            objects.extend(part for part in content if isinstance(part, Mapping))
    for tool in document["tools"]:
        function = tool.get("function")
        if isinstance(function, Mapping):
            objects.append(function)
    # Content-part breakpoints are documented. Message/tool/function-level
    # reserved fields are rejected defensively, not claimed as supported API.
    # Do not descend into parameters: schema property names are ordinary data.
    if any("prompt_cache_breakpoint" in value for value in objects):
        raise ResponseEnvelopeError(
            "disabled prompt cache forbids explicit wire breakpoints")


def _provider_json_object(payload: bytes) -> dict[str, Any]:
    if not isinstance(payload, bytes) or not payload:
        raise ResponseEnvelopeError("provider response must be nonempty bytes")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ResponseEnvelopeError(
                    f"provider response repeats JSON field {key!r}")
            result[key] = value
        return result

    try:
        document = json.loads(
            payload.decode("utf-8"), object_pairs_hook=unique_object)
    except ResponseEnvelopeError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ResponseEnvelopeError(
            "provider response must be one UTF-8 JSON document") from exc
    if not isinstance(document, dict):
        raise ResponseEnvelopeError("provider response must be one JSON object")
    return document


def provider_request_from_envelope(
    payload: bytes, *, expected_model_condition: str,
    expected_max_output_tokens: int, outbound_model: str,
    reasoning_effort: str | None = None,
    request_options: ChatRequestOptions = ChatRequestOptions(),
) -> bytes:
    """Translate validated framework request bytes for one external route."""
    document = canonical_request_envelope_document(
        payload,
        expected_model_condition=expected_model_condition,
        expected_max_output_tokens=expected_max_output_tokens,
    )
    if request_options.prompt_cache_mode == "disabled":
        _reject_explicit_cache_breakpoints(document)
    if (request_options.stream_completion_mode is not None
            and any(message.get("role") == "assistant"
                    and message.get("reasoning_content") is not None
                    for message in document["messages"])):
        # This exact selected Chat SSE contract cannot replay provider-specific
        # assistant reasoning extensions. Reject before reserve/POST, never
        # silently strip the existing message or change its selected route.
        raise ResponseEnvelopeError(
            "selected Chat stream does not support assistant reasoning_content")
    try:
        request: dict[str, object] = {
            "model": outbound_model,
            **request_options.fields(document["max_output_tokens"]),
            "messages": document["messages"],
            "tools": document["tools"],
            "tool_choice": document["tool_choice"],
            "stream": request_options.stream_completion_mode is not None,
        }
        if request_options.stream_completion_mode is not None:
            # Optional auxiliary usage is not a business completion condition.
            request["stream_options"] = {"include_usage": True}
        if reasoning_effort is not None:
            request["reasoning_effort"] = reasoning_effort
        return json.dumps(request, ensure_ascii=False, allow_nan=False,
            separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ResponseEnvelopeError(
            "LLM request envelope is not finite JSON") from exc


def _optional_text(value: object, *, label: str) -> str | None:
    if value is not None and not isinstance(value, str):
        raise ResponseEnvelopeError(f"{label} must be text or null")
    return value


def _token_count(value: object, *, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ResponseEnvelopeError(
            f"{label} must be a nonnegative integer or null")
    return value


def _openai_usage(usage: object) -> dict[str, int | None]:
    if usage is None:
        source: Mapping[str, object] = {}
    elif isinstance(usage, Mapping):
        source = usage
    else:
        raise ResponseEnvelopeError("provider usage must be an object or null")

    def alias(primary: str, alternate: str) -> int | None:
        primary_value = _token_count(
            source.get(primary), label=f"provider usage.{primary}")
        alternate_value = _token_count(
            source.get(alternate), label=f"provider usage.{alternate}")
        if (primary_value is not None and alternate_value is not None
                and primary_value != alternate_value):
            raise ResponseEnvelopeError(
                f"provider usage {primary}/{alternate} values disagree")
        return primary_value if primary_value is not None else alternate_value

    input_tokens = alias("prompt_tokens", "input_tokens")
    output_tokens = alias("completion_tokens", "output_tokens")
    total_tokens = _token_count(
        source.get("total_tokens"), label="provider usage.total_tokens")
    if (total_tokens is None and input_tokens is not None
            and output_tokens is not None):
        total_tokens = input_tokens + output_tokens
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }


class ChatStreamIncomplete(http.client.HTTPException):
    """Selected provider stream lacks a trustworthy complete current choice."""


def load_official_chat_stream_components():
    """Exact optional official SDK compatibility, only for explicitly selected mode."""
    from importlib.metadata import version
    if version("openai") != "3.74.1":
        raise RuntimeError("stream mode requires the qualified official OpenAI SDK")
    if version("pydantic").split(".", 1)[0] != "2":
        raise RuntimeError("stream mode requires Pydantic v2 strict validation")
    from openai._streaming import SSEDecoder
    from openai.lib.streaming.chat import ChatCompletionStreamState
    from openai.types.chat import ChatCompletionChunk
    if not callable(getattr(ChatCompletionChunk, "model_validate", None)):
        raise RuntimeError("stream mode requires SDK strict chunk validation")
    return SSEDecoder, ChatCompletionStreamState, ChatCompletionChunk


def accumulate_openai_chat_sse(
        chunks: Iterator[bytes], *, observation: dict[str, object],
        first_semantic_activity: Callable[[], None],
        ) -> bytes:
    """Use official framing and accumulator; separate semantic finish from auxiliary usage.

    The caller owns existing HTTP body completeness, bounded reads, interruption
    and physical attempt identity. No tool call is dispatched by this function.
    """
    SSEDecoder, ChatCompletionStreamState, ChatCompletionChunk = (
        load_official_chat_stream_components())
    state = ChatCompletionStreamState()
    observation.update({"schema_version":"openai_chat_stream_observation/v1",
                        "first_semantic_activity":False,
                        "documented_choice_finish":None,
                        "done_signal":False,"final_usage_present":False,
                        "provider_error_frame":False,"semantic_chunk_count":0})
    response_id = model = finish = None
    raw_usage = None
    actor_role=None
    tool_identity={}
    pending_tool_deltas={}
    next_tool_index=0
    # Only the provider's complete SSE events emitted by its own SDK decoder
    # carry a semantic signal; an unterminated tail has no dispatched event.
    events = SSEDecoder().iter_bytes(chunks)
    try:
        for event in events:
            if event.event == "error":
                observation["provider_error_frame"]=True
                raise ChatStreamIncomplete("stream_provider_error")
            if not event.data:
                continue
            if event.data == "[DONE]":
                # A repeated identical terminal marker adds no new semantic
                # information; never require another model/business execution.
                observation["done_signal"]=True
                continue
            if observation["done_signal"]:
                raise ChatStreamIncomplete("semantic_event_after_done")
            document = _provider_json_object(event.data.encode("utf-8"))
            if "error" in document and document["error"] is not None:
                observation["provider_error_frame"]=True
                raise ChatStreamIncomplete("stream_provider_error")
            current_id,current_model=document.get("id"),document.get("model")
            if not isinstance(current_id,str) or not current_id or not isinstance(current_model,str) or not current_model:
                raise ChatStreamIncomplete("stream_chunk_identity_missing")
            if response_id is None:
                response_id,model=current_id,current_model
            elif (response_id,model)!=(current_id,current_model):
                raise ChatStreamIncomplete("stream_chunk_identity_changed")
            choices=document.get("choices")
            if not isinstance(choices,list) or len(choices)>1:
                raise ChatStreamIncomplete("stream_single_choice_required")
            # Usage is not part of the model choice and is handled once by the
            # original normalizer after the definitive choice is assembled.
            source_usage=document.get("usage")
            if not choices:
                if source_usage is None:
                    continue
                if finish is not None:
                    if observation.get("usage_conflict"):
                        continue
                    if raw_usage is None:
                        raw_usage=source_usage
                        observation["final_usage_present"]=True
                    elif raw_usage!=source_usage:
                        # Conflicting auxiliary observations do not invalidate a
                        # complete choice; the auxiliary statistic is unknown.
                        raw_usage=None
                        observation["final_usage_present"]=False
                        observation["usage_conflict"]=True
                continue
            if finish is not None:
                raise ChatStreamIncomplete("choice_delta_after_finish")
            choice=choices[0]
            if (not isinstance(choice,Mapping) or type(choice.get("index")) is not int
                    or choice["index"]!=0 or not isinstance(choice.get("delta"),Mapping)):
                raise ChatStreamIncomplete("stream_choice_identity_invalid")
            delta=choice["delta"]
            if delta.get("reasoning_content") is not None:
                # Provider-specific reasoning replay is not this exact OpenAI Chat mode.
                raise ChatStreamIncomplete("stream_reasoning_extension_unsupported")
            # Preserve immutable source identity of the official tool-index
            # protocol. The current official SDK concatenates repeated string
            # fields (including an id/name) and its indexed-list accumulator
            # assumes new indices become contiguous. The provider's function
            # calling guide sets id/name/type once and aggregates arguments.
            # Normalize only these new delta facts, never reparse old messages.
            delta=dict(delta)
            if delta.get("role") is not None:
                if delta["role"]!="assistant":
                    raise ChatStreamIncomplete("stream_assistant_role_invalid")
                if actor_role is None:
                    actor_role=delta["role"]
                else:
                    delta.pop("role",None)
            if delta.get("tool_calls") is not None:
                if not isinstance(delta["tool_calls"],list):
                    raise ChatStreamIncomplete("stream_tool_delta_list_invalid")
                ready=[]
                for item in delta["tool_calls"]:
                    if (not isinstance(item,Mapping)
                            or type(item.get("index")) is not int or item["index"]<0):
                        raise ChatStreamIncomplete("stream_tool_index_invalid")
                    index=item["index"]
                    item=dict(item)
                    identity=tool_identity.setdefault(index,{})
                    fn=item.get("function")
                    if fn is not None:
                        if not isinstance(fn,Mapping):
                            raise ChatStreamIncomplete("stream_tool_function_invalid")
                        fn=dict(fn);item["function"]=fn
                    else:
                        item.pop("function",None)
                    for label,holder in (("id",item),("type",item),("name",fn)):
                        if holder is None:
                            continue
                        if holder.get(label) is None:
                            # Official guide emits null identity fields after
                            # their first delta; null carries no new identity.
                            holder.pop(label,None)
                            continue
                        value=holder[label]
                        if not isinstance(value,str) or not value:
                            raise ChatStreamIncomplete("stream_tool_identity_invalid")
                        if label in identity:
                            if identity[label]!=value:
                                raise ChatStreamIncomplete("stream_tool_identity_changed")
                            holder.pop(label,None)
                        else:
                            identity[label]=value
                    # Buffer only not-yet-contiguous indices. Their argument
                    # deltas remain raw and ordered per index, and are then
                    # accumulated by the same official SDK, not by a new parser.
                    if index<next_tool_index:
                        ready.append(item)
                    elif index==next_tool_index:
                        ready.append(item)
                        next_tool_index+=1
                        while next_tool_index in pending_tool_deltas:
                            ready.extend(pending_tool_deltas.pop(next_tool_index))
                            next_tool_index+=1
                    else:
                        pending_tool_deltas.setdefault(index,[]).append(item)
                if ready:
                    delta["tool_calls"]=ready
                else:
                    delta.pop("tool_calls",None)
            # SDK strict type validation is on each new event only, never the old
            # accumulated messages or business resources. Do not coerce usage.
            clean=dict(document)
            clean.pop("usage",None)
            clean["choices"]=[dict(choice,delta=delta)]
            obj=ChatCompletionChunk.model_validate(clean,strict=True)
            # State performs official multi-tool-index accumulation.
            state.handle_chunk(obj)  # SDK accumulates eagerly; no extra event-list copy
            observation["semantic_chunk_count"]=int(observation["semantic_chunk_count"])+1
            # The SDK accepted this *new* delta, including only the contiguous
            # ready tool fragments. A future buffered index is not yet an
            # admitted semantic delta; neither raw truthiness nor role/usage
            # can mark it. A later legal delivery may mark activity once.
            typed_delta = obj.choices[0].delta
            def nonempty_text(value):
                return isinstance(value, str) and value != ""
            if not observation["first_semantic_activity"] and (
                    nonempty_text(typed_delta.content)
                    or any(nonempty_text(call.id)
                           or (call.function is not None and (
                               nonempty_text(call.function.name)
                               or nonempty_text(call.function.arguments)))
                           for call in (typed_delta.tool_calls or []))):
                observation["first_semantic_activity"]=True
                try:
                    first_semantic_activity()
                except Exception:
                    # Optional early progress does not add a failure gate to
                    # a healthy provider response; the original required
                    # durable audit still follows its existing normal path.
                    observation["first_activity_receipt_state"]="unavailable"
                else:
                    observation["first_activity_receipt_state"]="recorded"
            reason=choice.get("finish_reason")
            if reason is not None:
                if pending_tool_deltas:
                    raise ChatStreamIncomplete("stream_tool_index_gap_at_finish")
                finish=reason
                observation["documented_choice_finish"]=finish
    except ChatStreamIncomplete as exc:
        observation["semantic_failure_reason"]=str(exc)
        raise
    except (ResponseEnvelopeError,UnicodeDecodeError,TypeError,ValueError,IndexError,KeyError,AttributeError) as exc:
        observation["semantic_failure_reason"]="stream_chunk_invalid"
        raise ChatStreamIncomplete("stream_chunk_invalid") from exc
    finally:
        events.close()
    if finish is None:
        # SDK can return apparently full tool arguments at EOF without finish.
        # This is not complete and cannot grant an ordinary tool interaction.
        observation["semantic_failure_reason"]="stream_choice_finish_missing"
        raise ChatStreamIncomplete("stream_choice_finish_missing")
    try:
        # The official parser's get_final_completion treats length/content_filter
        # specially; the original RPNH response contract owns that outcome.
        # After the definitive finish event and consumed HTTP body, take the
        # official accumulated snapshot as the vendor message and pass the
        # already-existing RPNH final normalizer/agent gate once.
        final=state.current_completion_snapshot
        if len(final.choices)!=1 or final.choices[0].finish_reason!=finish:
            raise ChatStreamIncomplete("stream_final_choice_mismatch")
        message=final.choices[0].message.model_dump(exclude_unset=True)
        calls=message.get("tool_calls") or []
        if len(calls)!=len(tool_identity):
            raise ChatStreamIncomplete("stream_accumulated_tool_identity_mismatch")
        for index,call in enumerate(calls):
            source=tool_identity.get(index,{})
            fn=call.get("function") or {}
            if (call.get("index",index)!=index
                    or any(call.get(k)!=source[k] for k in ("id","type") if k in source)
                    or ("name" in source and fn.get("name")!=source["name"])):
                raise ChatStreamIncomplete("stream_accumulated_tool_identity_mismatch")
        # Only the original normalizer's existing wire fields pass downstream.
        # Tool call extra SDK parsed information is ignored by that normalizer.
        vendor={"id":response_id,"choices":[{"message":message,"finish_reason":finish}]}
        if raw_usage is not None and not observation.get("usage_conflict"):
            vendor["usage"]=raw_usage
        return json.dumps(vendor,ensure_ascii=False,allow_nan=False,
                          separators=(",",":")).encode("utf-8")
    except ChatStreamIncomplete as exc:
        observation["semantic_failure_reason"]=str(exc)
        raise
    except (TypeError,ValueError,KeyError,IndexError,AttributeError) as exc:
        observation["semantic_failure_reason"]="stream_final_choice_invalid"
        raise ChatStreamIncomplete("stream_final_choice_invalid") from exc


def normalize_openai_compatible_response(vendor_payload: bytes) -> bytes:
    """Convert one OpenAI-compatible completion into the v1 envelope."""
    document = _provider_json_object(vendor_payload)
    choices = document.get("choices")
    if not isinstance(choices, list) or len(choices) != 1:
        raise ResponseEnvelopeError(
            "provider response requires exactly one completion choice")
    choice = choices[0]
    if not isinstance(choice, Mapping):
        raise ResponseEnvelopeError("provider choice must be an object")
    message = choice.get("message")
    if not isinstance(message, Mapping):
        raise ResponseEnvelopeError(
            "provider choice requires one assistant message")
    role = message.get("role")
    if role is not None and role != "assistant":
        raise ResponseEnvelopeError("provider message role is not assistant")

    content = _optional_text(
        message.get("content"), label="provider message.content")
    reasoning_content = _optional_text(
        message.get("reasoning_content"),
        label="provider message.reasoning_content")
    finish_reason = _optional_text(
        choice.get("finish_reason"), label="provider finish_reason")

    raw_calls = message.get("tool_calls")
    if raw_calls is None:
        raw_calls = []
    if not isinstance(raw_calls, list):
        raise ResponseEnvelopeError("provider tool_calls must be an array")
    tool_calls: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for raw_call in raw_calls:
        if not isinstance(raw_call, Mapping):
            raise ResponseEnvelopeError("provider tool call must be an object")
        call_id = raw_call.get("id")
        call_type = raw_call.get("type", "function")
        function = raw_call.get("function")
        if (not isinstance(call_id, str) or not call_id
                or call_id in seen_ids or call_type != "function"
                or not isinstance(function, Mapping)):
            raise ResponseEnvelopeError(
                "provider tool call identity or type is invalid")
        name = function.get("name")
        arguments = function.get("arguments")
        if (not isinstance(name, str) or not name
                or not isinstance(arguments, str)):
            raise ResponseEnvelopeError(
                "provider tool call function is invalid")
        seen_ids.add(call_id)
        tool_calls.append({
            "id": call_id,
            "name": name,
            "arguments": arguments,
        })
    envelope: dict[str, object] = {
        "protocol": "llm_response_envelope/v1",
        "text": content,
        "tool_calls": tool_calls,
        "finish_reason": finish_reason,
        "reasoning_content": reasoning_content,
        "usage": _openai_usage(document.get("usage")),
    }
    try:
        return canonicalize_llm_response_payload(envelope)
    except LLMResponseProtocolError as exc:
        raise ResponseEnvelopeError(str(exc)) from exc


__all__ = [
    "normalize_openai_compatible_response",
    "provider_request_from_envelope",
]
