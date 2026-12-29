"""One-shot bridge from the neutral LLM envelope to a Codex subscription."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any, Mapping, Sequence

from cpn.rpnh.response_protocol import (
    LLMResponseProtocolError,
    canonicalize_llm_response_payload,
)

from ._common import (
    ResponseEnvelopeError,
    canonical_request_envelope_document,
)


_CODEX_LIFECYCLE_EVENTS = {
    "thread.started", "turn.started", "turn.completed",
}
_CODEX_FAILURE_EVENT_TYPES = {"error", "turn.failed"}
_ALLOWED_ITEM_TYPES = {"agent_message", "reasoning"}
_BRIDGE_FAILURE_PREFIX = "bridge: local_bridge_failure: "


class CodexSubscriptionBridgeError(RuntimeError):
    """The Codex process did not produce one safe canonical model response."""

    def __init__(self, message: str, *, failure_code: str = "codex_bridge_failure",
                 diagnostic: CodexItemDiagnostic | None = None) -> None:
        super().__init__(message)
        self.failure_code = failure_code
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class CodexItemDiagnostic:
    """Protocol type names only; never retain the item or its contents."""

    event_type: str | None
    item_type: str | None


def _diagnostic_type(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", value):
        return value
    return "<invalid-type>"


def _unsupported_event_failure(event: Mapping[str, Any]) -> CodexSubscriptionBridgeError | None:
    event_type = event.get("type")
    if not isinstance(event_type, str):
        return CodexSubscriptionBridgeError(
            "Codex event lacks a valid type", failure_code="codex_unsupported_event",
            diagnostic=CodexItemDiagnostic(_diagnostic_type(event_type), None))
    if event_type in {"item.started", "item.updated", "item.completed"}:
        item = event.get("item")
        item_type = item.get("type") if isinstance(item, Mapping) else None
        if not isinstance(item_type, str) or item_type not in _ALLOWED_ITEM_TYPES:
            return CodexSubscriptionBridgeError(
                "Codex attempted a built-in tool or unsupported item",
                failure_code="codex_unsupported_item",
                diagnostic=CodexItemDiagnostic(event_type, _diagnostic_type(item_type)))
    elif event_type not in _CODEX_LIFECYCLE_EVENTS | _CODEX_FAILURE_EVENT_TYPES:
        return CodexSubscriptionBridgeError(
            "Codex emitted unsupported event type", failure_code="codex_unsupported_event",
            diagnostic=CodexItemDiagnostic(_diagnostic_type(event_type), None))
    return None


# These instructions belong to RPNH, not to the terminal client or provider.
# They replace the provider CLI's built-in coding-agent instructions. Never
# rewrite user messages or the registered request to remove brand names.
RPNH_ENDPOINT_INSTRUCTIONS = (
    "You are the language-model response endpoint for RPNH, not an independent "
    "agent runtime. Follow the roles, messages and declared tools in REQUEST_JSON. "
    "RPNH alone owns tool execution, resources, permissions and task completion. "
    "Do not inspect host files, run commands, browse, call external services, "
    "or invoke tools supplied by the transport process. Request an RPNH tool "
    "only by returning it in tool_calls; a request is not evidence of execution. "
    "Return exactly one JSON object matching the supplied output schema and "
    "protocol llm_response_envelope/v1. Every tool call needs a unique id, its "
    "declared name, and arguments encoded as a JSON string. Use "
    "finish_reason=tool_calls for tool requests and finish_reason=stop for a "
    "final response. Return unused nullable fields as null and usage as null; "
    "the transport records observed usage. Do not add Markdown or commentary "
    "outside the JSON. Never invent execution results or change the selected model."
)


def _build_endpoint_prompt(
        request: Mapping[str, Any], *, ensure_ascii: bool = True) -> str:
    canonical_request = json.dumps(
        request, ensure_ascii=ensure_ascii, allow_nan=False, sort_keys=True,
        separators=(",", ":"),
    )
    return (
        "Respond to the following request under the RPNH endpoint contract.\n"
        "REQUEST_JSON_BEGIN\n"
        f"{canonical_request}\n"
        "REQUEST_JSON_END"
    )


@dataclass(frozen=True)
class CodexRequestBudget:
    """Local rendered-byte estimate, not an upstream tokenizer or output cap.

    Prompt bytes include messages/history and RPNH tool schemas. CLI/wire
    framing and hidden provider instructions are unknown. Historical usage
    projection remains the Registry's separate proactive pressure estimate.
    """

    prompt_bytes: int
    instructions_bytes: int
    output_schema_bytes: int
    reserved_output_tokens: int
    context_window_tokens: int
    estimator: str = "rendered_utf8_bytes_div4_ceil"

    @property
    def estimated_input_tokens(self) -> int:
        return (self.prompt_bytes + self.instructions_bytes + self.output_schema_bytes + 3) // 4

    @property
    def estimated_total_tokens(self) -> int:
        return self.estimated_input_tokens + self.reserved_output_tokens

    def as_document(self) -> dict[str, Any]:
        return {**asdict(self), "estimated_input_tokens": self.estimated_input_tokens,
                "estimated_total_tokens": self.estimated_total_tokens,
                "exact_token_count": False, "cli_output_cap_enforced": False}


def _request_budget(*, prompt: str, response_schema: bytes,
                    reserved_output_tokens: int, context_window_tokens: int,
                    endpoint_instructions: str | None = None) -> CodexRequestBudget:
    if endpoint_instructions is None:
        endpoint_instructions = RPNH_ENDPOINT_INSTRUCTIONS
    return CodexRequestBudget(
        len(prompt.encode("utf-8")), len(endpoint_instructions.encode("utf-8")),
        len(response_schema), reserved_output_tokens, context_window_tokens)


def _validate_request_budget(budget: CodexRequestBudget) -> None:
    if budget.estimated_total_tokens > budget.context_window_tokens:
        raise CodexSubscriptionBridgeError(
            "Rendered request estimate plus output reserve exceeds configured context window; "
            + json.dumps(budget.as_document(), sort_keys=True, separators=(",", ":")),
            failure_code="context_budget_exceeded")


def _prepare_endpoint_prompt(
        request: Mapping[str, Any], *, response_schema: Path,
        reserved_output_tokens: int, context_window_tokens: int,
        prompt_encoding: str, endpoint_instructions: str | None = None,
        selected_schema_bytes: bytes | None = None) -> tuple[str, CodexRequestBudget]:
    """Choose only the final local representation, after the original gate.

    The caller has already checked the original canonical Registry bytes.
    The original ASCII render must be admitted even for a shorter opt-in
    representation. A non-UTF-8 string keeps the complete original render.
    """
    prompt = _build_endpoint_prompt(request)
    schema_bytes = (response_schema.read_bytes() if selected_schema_bytes is None
                    else selected_schema_bytes)
    budget = _request_budget(
        prompt=prompt, response_schema=schema_bytes,
        reserved_output_tokens=reserved_output_tokens,
        context_window_tokens=context_window_tokens,
        endpoint_instructions=endpoint_instructions)
    _validate_request_budget(budget)
    if prompt_encoding == "canonical_ascii_v1":
        return prompt, budget
    if prompt_encoding != "utf8_json_v1":
        raise ValueError("unsupported endpoint prompt encoding")
    selected = _build_endpoint_prompt(request, ensure_ascii=False)
    try:
        selected_budget = _request_budget(
            prompt=selected, response_schema=schema_bytes,
            reserved_output_tokens=reserved_output_tokens,
            context_window_tokens=context_window_tokens,
            endpoint_instructions=endpoint_instructions)
    except UnicodeEncodeError:
        return prompt, budget
    # Every other budget dimension is unchanged. A non-increasing render
    # cannot relax the already admitted original limit.
    if selected_budget.prompt_bytes >= budget.prompt_bytes:
        return prompt, budget
    return selected, selected_budget


def _apply_selected_outer_layout(
        request: Mapping[str, Any], prompt: str, budget: CodexRequestBudget,
        *, prompt_layout: str) -> tuple[str, str]:
    """Reorder only outer members of an already admitted local prompt."""
    if prompt_layout == "canonical_sorted_v1":
        return prompt, "canonical_sorted_v1"
    if prompt_layout != "messages_last_v1":
        raise ValueError("unsupported endpoint prompt layout")
    if type(request) is not dict or "messages" not in request:
        return prompt, "canonical_sorted_v1"
    try:
        # The existing encoding selector returns UTF-8 only if strictly
        # shorter than ASCII. Thus an ASCII prompt keeps its exact escaping.
        ensure_ascii = prompt.isascii()
        keys = [key for key in sorted(request) if key != "messages"]
        keys.append("messages")
        members = [json.dumps(
            {key: request[key]}, ensure_ascii=ensure_ascii, allow_nan=False,
            sort_keys=True, separators=(",", ":"))[1:-1] for key in keys]
        candidate = (
            "Respond to the following request under the RPNH endpoint contract.\n"
            "REQUEST_JSON_BEGIN\n"
            + "{" + ",".join(members) + "}\n"
            "REQUEST_JSON_END"
        )
        if len(candidate.encode("utf-8")) != budget.prompt_bytes:
            return prompt, "canonical_sorted_v1"
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return prompt, "canonical_sorted_v1"
    return candidate, "messages_last_v1"


def _codex_argv(
        *, codex_binary: Path, model: str, response_schema: Path,
        working_directory: Path, reasoning_effort: str,
        model_context_window: int,
        verbosity: str, instructions_file: Path,
) -> tuple[str, ...]:
    return (
        str(codex_binary), "exec", "--ephemeral", "--ignore-user-config",
        "--ignore-rules", "-c",
        f"model_context_window={model_context_window}", "-c",
        f'model_reasoning_effort="{reasoning_effort}"', "-c",
        f'model_verbosity="{verbosity}"', "-c",
        "model_instructions_file=" + json.dumps(str(instructions_file)),
        # This subprocess is the transport adapter's raw endpoint.  The
        # framework's declared tools are represented in REQUEST_JSON and must
        # be returned as response tool_calls; they are not Codex-runtime tools
        # for the bridge process to execute.  Disable the CLI capabilities that
        # could otherwise emit built-in tool items, which the bridge cannot
        # translate into the framework response contract.
        "--disable", "shell_tool",
        "--disable", "computer_use",
        "--disable", "browser_use",
        "--disable", "browser_use_external",
        "--disable", "view_image",
        "--disable", "apps",
        "--disable", "enable_mcp_apps",
        "--disable", "tool_call_mcp_elicitation",
        "--skip-git-repo-check", "--sandbox", "read-only",
        "--cd", str(working_directory), "--model", model,
        "--output-schema", str(response_schema), "--json", "-",
    )


def _codex_process_environment(*, runtime_root: Path) -> dict[str, str]:
    """Give the endpoint writable firing-local state without copying credentials.

    ``os.access`` and filesystem flags cannot observe policy-based write
    restrictions inherited by a child process.  ``codex exec --ephemeral``
    still initializes writable app-server state, so every configured
    subscription home is projected into a firing-local home while the existing
    ``auth.json`` remains a reference to its configured source.  This avoids a
    credential copy that could survive a forced process-group termination.  The
    model, route, and credential bytes are unchanged.
    """
    environment = dict(os.environ)
    configured = environment.get("CODEX_HOME")
    if configured:
        configured_path = Path(configured)
    else:
        home = environment.get("HOME")
        if not home:
            raise CodexSubscriptionBridgeError(
                "Codex subscription home is unavailable")
        configured_path = Path(home) / ".codex"
    auth_source = configured_path / "auth.json"
    if not auth_source.is_file():
        raise CodexSubscriptionBridgeError(
            "Codex subscription home has no readable auth.json")
    ephemeral_home = runtime_root / "codex-home"
    ephemeral_home.mkdir(mode=0o700)
    (ephemeral_home / "tmp").mkdir(mode=0o700)
    auth_destination = ephemeral_home / "auth.json"
    auth_destination.symlink_to(auth_source)
    environment["CODEX_HOME"] = str(ephemeral_home)
    environment["HOME"] = str(runtime_root / "home")
    Path(environment["HOME"]).mkdir(mode=0o700)
    environment["TMPDIR"] = str(runtime_root / "tmp")
    Path(environment["TMPDIR"]).mkdir(mode=0o700)
    environment["XDG_RUNTIME_DIR"] = str(runtime_root / "xdg-runtime")
    Path(environment["XDG_RUNTIME_DIR"]).mkdir(mode=0o700)
    return environment


def _event_document(raw_line: bytes, *, ordinal: int) -> dict[str, Any]:
    try:
        value = json.loads(raw_line)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CodexSubscriptionBridgeError(
            f"Codex event {ordinal} is not JSON") from exc
    if not isinstance(value, dict):
        raise CodexSubscriptionBridgeError(
            f"Codex event {ordinal} is not an object")
    return value


def _codex_event_failure(event: Mapping[str, Any]) -> CodexSubscriptionBridgeError:
    """Retain a provider event's mechanical failure cause across the bridge."""
    message: str | None = None
    direct = event.get("message")
    if isinstance(direct, str) and direct.strip():
        message = direct.strip()
    error = event.get("error")
    if isinstance(error, str) and error.strip():
        message = error.strip()
    elif isinstance(error, Mapping):
        nested = error.get("message")
        if isinstance(nested, str) and nested.strip():
            message = nested.strip()
    detail = event.get("detail")
    if message is None and isinstance(detail, str) and detail.strip():
        message = detail.strip()
    if message is None:
        message = "Codex reported a failed turn"
    message = message[:1000]
    failure_code = (
        "provider_model_capacity"
        if "at capacity" in message.casefold()
        else "codex_provider_error"
    )
    return CodexSubscriptionBridgeError(
        message, failure_code=failure_code)


def _codex_failure_from_events(stdout: bytes) -> CodexSubscriptionBridgeError | None:
    """Find a typed provider failure in a non-success Codex JSONL stream."""
    if not isinstance(stdout, bytes) or not stdout.strip():
        return None
    for ordinal, raw_line in enumerate(stdout.splitlines(), start=1):
        if not raw_line.strip():
            continue
        try:
            event = json.loads(raw_line)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(event, Mapping):
            event_type = event.get("type")
            if isinstance(event_type, str) and event_type in _CODEX_FAILURE_EVENT_TYPES:
                return _codex_event_failure(event)
            unsupported = _unsupported_event_failure(event)
            if unsupported is not None:
                return unsupported
    return None


def _diagnostic_json_document(payload: bytes | str) -> dict[str, Any]:
    """Only the new diagnostic completion lane requires unambiguous JSON."""
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise CodexSubscriptionBridgeError(
                    "Codex diagnostic completion repeats a JSON field")
            result[key] = value
        return result

    def nonfinite(_value: str) -> Any:
        raise CodexSubscriptionBridgeError(
            "Codex diagnostic completion has a non-JSON constant")

    document = json.loads(
        payload.decode("utf-8") if isinstance(payload, bytes) else payload,
        object_pairs_hook=unique_object, parse_constant=nonfinite)
    if not isinstance(document, dict):
        raise CodexSubscriptionBridgeError(
            "Codex diagnostic completion requires a JSON object")
    return document


def _diagnostic_completed_turn(
        stdout: bytes, *, first_error_ordinal: int,
        literal_carrier_counts: list[int] | None) -> tuple[bytes, int]:
    """Validate the entire one-shot legacy stream before accepting its result.

    This is reached only after the original decoder sees its first top-level
    error and the already selected subprocess itself exits normally. No
    lifecycle rules here change the legacy no-error decoder.
    """
    thread_started = False
    turn_started = False
    turn_completed = False
    final_message: str | None = None
    completion_usage: Mapping[str, Any] | None = None
    diagnostic_count = 0
    for ordinal, raw_line in enumerate(stdout.splitlines(), start=1):
        if not raw_line.strip():
            continue
        event = _diagnostic_json_document(raw_line)
        if turn_completed:
            raise CodexSubscriptionBridgeError(
                "Codex reported an event after its completed turn")
        unsupported = _unsupported_event_failure(event)
        if unsupported is not None:
            raise unsupported
        event_type = event["type"]
        if event_type == "thread.started":
            if (thread_started or turn_started or
                    set(event) != {"type", "thread_id"} or
                    not isinstance(event["thread_id"], str) or
                    not event["thread_id"].strip()):
                raise CodexSubscriptionBridgeError(
                    "Codex diagnostic completion lacks one initial thread")
            thread_started = True
            continue
        if not thread_started:
            raise CodexSubscriptionBridgeError(
                "Codex diagnostic completion precedes its thread")
        if event_type == "turn.started":
            if turn_started or set(event) != {"type"}:
                raise CodexSubscriptionBridgeError(
                    "Codex diagnostic completion lacks one started turn")
            turn_started = True
            continue
        if not turn_started:
            raise CodexSubscriptionBridgeError(
                "Codex diagnostic completion precedes its turn")
        if event_type == "turn.failed":
            raise _codex_event_failure(event)
        if event_type == "error":
            if (set(event) != {"type", "message"} or
                    not isinstance(event["message"], str) or
                    not event["message"].strip() or
                    (not diagnostic_count and ordinal != first_error_ordinal)):
                raise CodexSubscriptionBridgeError(
                    "Codex diagnostic completion is not a legacy error event")
            diagnostic_count += 1
            continue
        if event_type in {"item.started", "item.updated", "item.completed"}:
            if set(event) != {"type", "item"}:
                raise CodexSubscriptionBridgeError(
                    "Codex diagnostic completion has unknown item-event fields")
            item = event["item"]
            if event_type == "item.completed" and item["type"] == "agent_message":
                message = item.get("text")
                if (final_message is not None or not isinstance(message, str)
                        or not message):
                    raise CodexSubscriptionBridgeError(
                        "Codex diagnostic completion lacks one final message")
                final_message = message
            continue
        if event_type == "turn.completed":
            if set(event) - {"type", "usage"}:
                raise CodexSubscriptionBridgeError(
                    "Codex diagnostic completion has unknown terminal fields")
            usage = event.get("usage")
            if usage is not None and not isinstance(usage, Mapping):
                raise CodexSubscriptionBridgeError(
                    "Codex completion usage is malformed")
            completion_usage = usage
            turn_completed = True
    if not turn_completed or final_message is None or not diagnostic_count:
        raise CodexSubscriptionBridgeError(
            "Codex did not produce exactly one completed final message")
    response = _canonical_final_message(
        final_message, completion_usage,
        literal_carrier_counts=literal_carrier_counts,
        strict_diagnostic_json=True)
    return response, diagnostic_count


def _canonical_final_message(
        final_message: str, completion_usage: Mapping[str, Any] | None, *,
        literal_carrier_counts: list[int] | None, strict_diagnostic_json: bool = False) -> bytes:
    if literal_carrier_counts is None:
        try:
            response = (_diagnostic_json_document(final_message)
                        if strict_diagnostic_json else json.loads(final_message))
        except json.JSONDecodeError as exc:
            raise CodexSubscriptionBridgeError(
                "Codex final message is not a JSON response envelope") from exc
    else:
        from ._codex_typed_argument_carrier import TypedCarrierError, decode_literal_carrier
        try:
            response, count = decode_literal_carrier(final_message)
        except TypedCarrierError as exc:
            raise CodexSubscriptionBridgeError(str(exc)) from exc
        literal_carrier_counts.append(count)
    if not isinstance(response, dict):
        raise CodexSubscriptionBridgeError(
            "Codex final message is not a response object")
    if completion_usage is not None:
        response["usage"] = dict(completion_usage)
    try:
        return canonicalize_llm_response_payload(response)
    except LLMResponseProtocolError as exc:
        raise CodexSubscriptionBridgeError(str(exc)) from exc


def _canonical_response_from_codex_events(
        stdout: bytes, *, literal_carrier_counts: list[int] | None = None,
        _native_completed: subprocess.CompletedProcess[bytes] | None = None,
        _native_diagnostic_completion: dict[str, Any] | None = None) -> bytes:
    if not isinstance(stdout, bytes) or not stdout.strip():
        raise CodexSubscriptionBridgeError("Codex returned no JSONL events")
    final_messages: list[str] = []
    completion_usage: Mapping[str, Any] | None = None
    saw_completed_turn = False
    for ordinal, raw_line in enumerate(stdout.splitlines(), start=1):
        if not raw_line.strip():
            continue
        event = _event_document(raw_line, ordinal=ordinal)
        event_type = event.get("type")
        unsupported = _unsupported_event_failure(event)
        if unsupported is not None:
            raise unsupported
        if event_type in _CODEX_FAILURE_EVENT_TYPES:
            first_failure = _codex_event_failure(event)
            # A plain decoder call retains its original rejection. Only main's
            # actual completed subprocess and its same stdout can opt into
            # the private single-turn diagnostic completion lane.
            if (event_type != "error" or
                    type(_native_completed) is not subprocess.CompletedProcess or
                    _native_completed.returncode != 0 or
                    _native_completed.stdout is not stdout or
                    _native_diagnostic_completion is None):
                raise first_failure
            counts = None if literal_carrier_counts is None else []
            try:
                response, diagnostic_count = _diagnostic_completed_turn(
                    stdout, first_error_ordinal=ordinal,
                    literal_carrier_counts=counts)
            except (CodexSubscriptionBridgeError, ValueError, TypeError,
                    RecursionError, LLMResponseProtocolError):
                # A later conflict, malformed record or invalid envelope must
                # not mask this original first provider failure.
                raise first_failure from None
            if literal_carrier_counts is not None:
                literal_carrier_counts.extend(counts)
            _native_diagnostic_completion.update(
                marker="native_completed_after_diagnostic",
                first_error_ordinal=ordinal,
                first_error_code=first_failure.failure_code,
                error_event_count=diagnostic_count,
                terminal="completed", native_exit_code=0)
            return response
        if event_type in {"item.started", "item.updated", "item.completed"}:
            item = event.get("item")
            item_type = item.get("type") if isinstance(item, Mapping) else None
            if event_type == "item.completed" and item_type == "agent_message":
                text = item.get("text")
                if not isinstance(text, str) or not text:
                    raise CodexSubscriptionBridgeError(
                        "Codex completed an empty agent message")
                final_messages.append(text)
            continue
        if event_type == "turn.completed":
            if saw_completed_turn:
                raise CodexSubscriptionBridgeError(
                    "Codex reported more than one completed turn")
            usage = event.get("usage")
            if usage is not None and not isinstance(usage, Mapping):
                raise CodexSubscriptionBridgeError(
                    "Codex completion usage is malformed")
            completion_usage = usage
            saw_completed_turn = True
            continue
    if not saw_completed_turn or len(final_messages) != 1:
        raise CodexSubscriptionBridgeError(
            "Codex did not produce exactly one completed final message")
    return _canonical_final_message(
        final_messages[0], completion_usage,
        literal_carrier_counts=literal_carrier_counts)


def _codex_error_summary(stderr: bytes) -> str | None:
    if not isinstance(stderr, bytes) or not stderr.strip():
        return None
    text = stderr.decode("utf-8", errors="replace")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    return lines[-1][:1000]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Translate one framework LLM request through Codex")
    parser.add_argument("--codex", required=True, type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--model-context-window", required=True, type=int)
    parser.add_argument("--model-max-output-tokens", required=True, type=int)
    parser.add_argument("--output-token-policy", required=True)
    parser.add_argument("--reasoning-effort", required=True)
    parser.add_argument("--verbosity", required=True)
    parser.add_argument("--response-schema", required=True, type=Path)
    parser.add_argument(
        "--prompt-encoding", choices=("canonical_ascii_v1", "utf8_json_v1"),
        default="canonical_ascii_v1",
        help="Opt-in local UTF-8 JSON presentation after the original ASCII budget gate")
    parser.add_argument(
        "--prompt-layout", choices=("canonical_sorted_v1", "messages_last_v1"),
        default="canonical_sorted_v1",
        help="Opt-in messages-last order of the already admitted local JSON prompt")
    parser.add_argument(
        "--tool-argument-carrier", choices=("legacy_string_v1", "typed_stock_v1"),
        default="legacy_string_v1",
        help="Opt-in object arguments for the exact declared stock literal write_file branch")
    return parser


def _validate_args(args: argparse.Namespace) -> None:
    if not args.codex.is_absolute() or not args.codex.is_file():
        raise CodexSubscriptionBridgeError("Codex executable is unavailable")
    text_values = (
        args.model, args.output_token_policy, args.reasoning_effort,
        args.verbosity,
    )
    if any(not isinstance(value, str) or not value
           or value != value.strip()
           or any(ord(character) < 32 or ord(character) == 127
                  for character in value)
           for value in text_values):
        raise CodexSubscriptionBridgeError(
            "Codex bridge text configuration is invalid")
    if (isinstance(args.model_context_window, bool)
            or not isinstance(args.model_context_window, int)
            or args.model_context_window < 1
            or isinstance(args.model_max_output_tokens, bool)
            or not isinstance(args.model_max_output_tokens, int)
            or args.model_max_output_tokens < 1):
        raise CodexSubscriptionBridgeError(
            "Codex bridge token limits must be positive")
    if not args.response_schema.is_absolute() or not args.response_schema.is_file():
        raise CodexSubscriptionBridgeError("response schema is unavailable")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        _validate_args(args)
        request_bytes = sys.stdin.buffer.read()
        request = canonical_request_envelope_document(
            request_bytes,
            expected_model_condition=args.model,
            expected_max_output_tokens=args.model_max_output_tokens,
        )
        selected_carrier = None
        if args.tool_argument_carrier == "typed_stock_v1":
            from ._codex_typed_argument_carrier import select_literal_carrier
            selected_carrier = select_literal_carrier(
                request, response_schema=args.response_schema,
                original_instructions=RPNH_ENDPOINT_INSTRUCTIONS)
        endpoint_instructions = (RPNH_ENDPOINT_INSTRUCTIONS if selected_carrier is None
                                 else selected_carrier.instructions)
        prompt, budget = _prepare_endpoint_prompt(
            request, response_schema=args.response_schema,
            reserved_output_tokens=args.model_max_output_tokens,
            context_window_tokens=args.model_context_window,
            prompt_encoding=args.prompt_encoding,
            endpoint_instructions=endpoint_instructions,
            selected_schema_bytes=(None if selected_carrier is None
                                   else selected_carrier.schema_bytes))
        prompt, actual_layout = _apply_selected_outer_layout(
            request, prompt, budget, prompt_layout=args.prompt_layout)
        with tempfile.TemporaryDirectory(
                prefix="codex-subscription-endpoint-", dir=Path.cwd()) as root:
            runtime_root = Path(root)
            instructions_file = runtime_root / "rpnh-endpoint-instructions.txt"
            instructions_file.write_text(endpoint_instructions, encoding="utf-8")
            instructions_file.chmod(0o600)
            schema_path = args.response_schema
            if selected_carrier is not None:
                schema_path = runtime_root / "rpnh-typed-literal-response-schema.json"
                schema_path.write_bytes(selected_carrier.schema_bytes)
                schema_path.chmod(0o600)
            command = _codex_argv(
                codex_binary=args.codex,
                model=args.model,
                response_schema=schema_path,
                working_directory=Path(root),
                reasoning_effort=args.reasoning_effort,
                model_context_window=args.model_context_window,
                verbosity=args.verbosity,
                instructions_file=instructions_file,
            )
            previous_umask = os.umask(0o077)
            try:
                completed = subprocess.run(
                    command, input=prompt.encode("utf-8"),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    check=False, shell=False,
                    env=_codex_process_environment(runtime_root=runtime_root),
                )
            finally:
                os.umask(previous_umask)
        if completed.returncode != 0:
            event_failure = _codex_failure_from_events(completed.stdout)
            if event_failure is not None:
                raise event_failure
            detail = _codex_error_summary(completed.stderr)
            raise CodexSubscriptionBridgeError(
                f"Codex endpoint exited with status {completed.returncode}"
                + (f": {detail}" if detail else ""),
                failure_code="codex_endpoint_exit")
        literal_counts = None if selected_carrier is None else []
        native_diagnostic_completion: dict[str, Any] = {}
        response_bytes = _canonical_response_from_codex_events(
            completed.stdout, literal_carrier_counts=literal_counts,
            _native_completed=completed,
            _native_diagnostic_completion=native_diagnostic_completion)
    except (
        CodexSubscriptionBridgeError, ResponseEnvelopeError, OSError, ValueError,
    ) as exc:
        failure_code = getattr(exc, "failure_code", "codex_bridge_failure")
        diagnostic = getattr(exc, "diagnostic", None)
        diagnostic_text = (
            " | diagnostic=" + json.dumps(asdict(diagnostic), sort_keys=True)
            if diagnostic is not None else "")
        print(
            f"{_BRIDGE_FAILURE_PREFIX}{failure_code} | {exc}{diagnostic_text}",
            file=sys.stderr,
        )
        return 1
    safe_budget = budget.as_document()
    if native_diagnostic_completion:
        safe_budget["native_diagnostic_completion"] = native_diagnostic_completion
    if literal_counts is not None:
        # Existing safe per-attempt diagnostic only: no values, body, or IDs.
        safe_budget.update(argument_carrier="typed_literal_write_v1",
                           typed_literal_converted_count=literal_counts[0])
    if args.prompt_layout != "canonical_sorted_v1":
        safe_budget.update(prompt_layout_requested=args.prompt_layout,
                           prompt_layout_used=actual_layout)
    print("bridge: request_budget: " + json.dumps(
        safe_budget, sort_keys=True, separators=(",", ":")), file=sys.stderr)
    sys.stdout.buffer.write(response_bytes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CodexSubscriptionBridgeError", "main",
]
