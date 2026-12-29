"""Small, dependency-free presentation layer for the built-in terminal."""
from __future__ import annotations

from contextlib import contextmanager
import math
import os
from pathlib import Path
import shutil
import sys
from typing import Iterator, Mapping


BASIC_COMMANDS = (
    ("/help [TOPIC]", "show commands or offline guidance (for example: viewer)"),
    ("/clear", "clear the screen, keeping this conversation"),
    ("/status", "show session, model and current focus"),
    ("/status details", "show current main selection and observed status (no model)"),
    ("/history", "show the last 10 main-conversation messages"),
    ("/context preview ABS_FILE", "list private plan candidates for /context send TEXT"),
    ("/context show [TURN] | off", "inspect registered main sources or clear the selection"),
    ("/agent-direct-user PROMPT", "explicitly deliver the exact human request directly in an ordinary Worker user message"),
    ("/agent-files --root ABS_ROOT --file RELATIVE_TEXT -- PROMPT",
     "launch one Worker with explicit local UTF-8 text selections"),
    ("/hooks watch MANIFEST ID1 ID2 [ID ...] [--idle]",
     "observe explicitly chosen children; /hooks poll or off"),
    ("/frontend [NAME]", "choose or switch the interface for this session"),
    ("/resume", "continue a paused turn or settle its result"),
    ("/rollback", "return a paused main turn to the prior completed turn"),
    ("/quit", "leave the interface; /exit also works"),
)


PROMPT_RECIPE_COMMANDS = (
    ("/prompts", "list the selected ordinary user prompt catalog"),
    ("/prompt preview ID", "preview ordinary text with optional --arg NAME=VALUE"),
    ("/prompt send", "send the last successfully displayed preview to main once"),
    ("/prompt cancel", "clear the current unsent recipe preview"),
)


def terminal_text(value: object, *, multiline: bool = False) -> str:
    """Show untrusted display text without interpreting terminal controls."""
    out = []
    for char in str(value):
        code = ord(char)
        if (code < 32 or 127 <= code <= 159
                or 0x202A <= code <= 0x202E or 0x2066 <= code <= 0x2069):
            out.append(char if multiline and char in "\n\t" else f"\\u{code:04x}")
        else:
            out.append(char)
    return "".join(out)

def _mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: object) -> tuple | list:
    return value if isinstance(value, (tuple, list)) else ()


def _label(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _number(value: object, *, fractional: bool = False) -> int | float | None:
    if type(value) is int:
        return value
    if fractional and type(value) is float and math.isfinite(value):
        return value
    return None


def selected_profile_status(document: Mapping) -> dict[str, object]:
    """Safe scalar view of this Owner's one already-successful profile write."""
    registry = _mapping(document.get("registry_policy"))
    runtime = _mapping(registry.get("runtime"))
    physical = _mapping(registry.get("profile_identity"))
    return {
        "selection_id": _label(document.get("selection_id")),
        "provider": _label(document.get("provider")),
        "model_condition": _label(document.get("model_condition")),
        "reasoning_effort": _label(document.get("reasoning_effort")),
        "adapter_kind": _label(document.get("adapter_kind")),
        "physical_profile": _label(physical.get("physical_profile")),
        "max_output_tokens": _number(registry.get("max_output_tokens")),
        "main_history_message_limit": _number(
            runtime.get("main_history_message_limit")),
        "context_window_tokens": _number(registry.get("context_window_tokens")),
        "context_compaction_retained_tokens": _number(
            registry.get("context_compaction_retained_tokens")),
        "context_pressure_trigger_ratio": _number(
            runtime.get("context_pressure_trigger_ratio"), fractional=True),
    }


def _ref_label(value: object) -> str:
    if value is None:
        return "none"
    ref = _mapping(value)
    labels = tuple(_label(ref.get(k)) for k in
                   ("entity_type", "logical_id", "version_id"))
    return " / ".join(labels) if all(labels) else "unknown"


def _registered_native(input_document: Mapping) -> tuple[str, list[str]]:
    """Selection labels only; never the config, declarations' schemas or payloads."""
    if "native_plugins" not in input_document:
        return "no optional native plugin selection recorded", []
    native = _mapping(input_document.get("native_plugins"))
    if "catalog_snapshot" not in native:
        if _label(native.get("catalog_digest")) is not None:
            return "legacy registered selection; exact operations not projected", []
        return "unknown", []
    snapshot = _mapping(native.get("catalog_snapshot"))
    identity = _mapping(snapshot.get("identity"))
    revision = _label(identity.get("revision"))
    bindings = snapshot.get("bindings")
    if (snapshot.get("schema_version") != "rpnh/plugin_catalog_snapshot/v1"
            or identity.get("schema_version") != "rpnh/plugin_catalog/v2"
            or revision is None or not isinstance(bindings, (list, tuple))):
        return "unknown", []
    rows = []
    incomplete = False
    for item in bindings:
        binding = _mapping(item)
        definition = _mapping(binding.get("definition"))
        name, version, bound = (_label(definition.get("name")),
                                _label(definition.get("version")),
                                _label(binding.get("binding_revision")))
        ops = definition.get("operations")
        if not all((name, version, bound)) or not isinstance(ops, (list, tuple)):
            incomplete = True
            continue
        for item_op in ops:
            op = _mapping(item_op)
            op_name, declaration = (_label(op.get("name")),
                                    _label(op.get("declaration_revision")))
            if op.get("identity_version") != "v2" or not all((op_name, declaration)):
                incomplete = True
                continue
            rows.append(f"{name}/{op_name} | plugin version {version} | "
                        f"binding {bound} | declaration {declaration}")
    state = f"registered native workflow-node selection; catalog revision {revision}"
    if incomplete:
        state += "; other operation labels unknown"
    elif not rows:
        state += "; no registered operation labels"
    return state, rows


def _registered_managed(input_document: Mapping) -> tuple[str, list[str]]:
    if "agent_task_settings" not in input_document:
        return "no optional main managed binding recorded", []
    settings = input_document.get("agent_task_settings")
    if not isinstance(settings, Mapping):
        return "unknown", []
    if "main_turn" not in settings:
        return "no optional main managed binding recorded", []
    main = settings.get("main_turn")
    if not isinstance(main, Mapping):
        return "unknown", []
    bindings = main.get("managed_bindings", {})
    if not isinstance(bindings, Mapping):
        return "unknown", []
    if "main" not in bindings:
        return "no optional main managed binding recorded", []
    selected = _mapping(bindings.get("main"))
    tools = selected.get("tools")
    if not isinstance(tools, Mapping):
        return "unknown", []
    effects = selected.get("admitted_effects")
    if "admitted_effects" not in selected:
        effect_label = "not explicitly selected"
    elif (isinstance(effects, (list, tuple)) and effects
          and all(isinstance(item, str) and item in
                  {"pure", "external_read", "external_write"} for item in effects)):
        effect_label = ", ".join(effects)
    else:
        effect_label = "unknown"
    rows = []
    incomplete = False
    for visible, declaration in tools.items():
        selector = _label(_mapping(declaration).get("selector"))
        if _label(visible) is None or selector is None:
            incomplete = True
            continue
        rows.append(f"main/{visible} -> {selector} | explicit effects: {effect_label}")
    state = "registered managed binding for main turn"
    if "managed_tool_policy" not in main:
        state += "; scheduler policy not explicitly selected"
    else:
        policy = _mapping(main.get("managed_tool_policy"))
        policy_id, capacity = _label(policy.get("policy_id")), _number(policy.get("max_in_flight"))
        if policy_id in {"managed_pure_parallel/v1", "managed_conflict_domains/v1"} and type(capacity) is int and capacity > 0:
            state += f"; declared policy {policy_id} | max in flight {capacity}"
        else:
            state += "; declared scheduler labels unknown"
    if incomplete:
        state += "; other binding labels unknown"
    elif not rows:
        state += "; no declared tool labels"
    return state, rows


def main_status_projection(*, root: Path, cwd: Path | None,
                           profile: Mapping | None, parent: Mapping,
                           committed_messages: int, active: Mapping | None) -> dict:
    """Project already-observed same-owner facts, with no reads, catalog or effects."""
    observed = _mapping(active)
    active_ref = parent.get("active_turn_ref")
    latest = parent.get("latest_turn_ref")
    committed = parent.get("latest_committed_turn_ref")
    actual_state = _label(observed.get("state")) if active is not None else "ready"
    state = actual_state or "unknown"
    selection_ref = None
    source = None
    origin = "not admitted / tool availability not yet observed"
    ordinal = None
    if active is not None:
        ordinal = _number(observed.get("ordinal"))
        if active_ref is not None and observed.get("main_turn_ref") == active_ref:
            selection_ref = active_ref
            source = observed.get("user_input")
            origin = "active turn registered selection (not current live catalog)"
        else:
            origin = "active registered selection unknown"
    elif committed is not None:
        for record in _sequence(parent.get("committed_history")):
            item = _mapping(record)
            if item.get("turn_ref") == committed:
                selection_ref = committed
                source = item.get("user_input")
                origin = "last committed turn registered selection (historical)"
                break
        else:
            origin = "last committed registered selection unknown"
    elif latest is not None:
        origin = "no active/committed selection observed; another recorded turn exists"

    if isinstance(source, Mapping):
        native_state, native_rows = _registered_native(source)
        managed_state, managed_rows = _registered_managed(source)
    else:
        native_state = managed_state = ("unknown" if selection_ref is not None else "not observed")
        native_rows, managed_rows = [], []
    links = []
    if selection_ref is not None:
        for row in _sequence(parent.get("child_registry_links")):
            link = _mapping(row)
            if link.get("origin_main_turn_ref") != selection_ref:
                continue
            task = _label(link.get("task_control_id"))
            relation = _label(link.get("state"))
            if task is not None and relation in {"launch_registered", "registry_attached"}:
                links.append(f"{task} | parent relation {relation}")
    child = (_mapping(observed.get("observation"))
             if active_ref is not None and selection_ref == active_ref else {})
    return {
        "root": str(root), "cwd": None if cwd is None else str(cwd),
        "turn_state": state, "active_ordinal": ordinal,
        "thread_ref": _ref_label(parent.get("thread_ref")),
        "active_ref": _ref_label(active_ref), "latest_ref": _ref_label(latest),
        "latest_committed_ref": _ref_label(committed),
        "committed_messages": committed_messages, "profile": profile,
        "selection_origin": origin,
        "selection_ref": ("unknown" if selection_ref is None and
                          (active is not None or committed is not None) else
                          _ref_label(selection_ref)),
        "native_state": native_state, "native_rows": native_rows,
        "managed_state": managed_state, "managed_rows": managed_rows,
        "child_task_ref": _ref_label(child.get("child_task_ref")),
        "child_run_ref": _ref_label(child.get("child_run_ref")),
        "child_result_ref": _ref_label(child.get("terminal_result_ref")),
        "child_outcome": _label(child.get("outcome")),
        "child_run_outcome": _label(child.get("run_outcome")),
        "observed_child": bool(child), "child_links": links,
    }


def _status_value(value: object, *, missing: str = "unknown") -> str:
    return missing if value is None else terminal_text(value)


class BasicTerminal:
    """Render ordinary scrollback and use the platform line editor when present.

    History stays in memory: no second conversation store or shell history file.
    Non-terminal input continues to use the same plain input protocol.
    """

    def __init__(self, root: Path, model: str, *, prompt_recipes: bool = False) -> None:
        self.root, self.model = root, model
        self.prompt_recipes = prompt_recipes
        self.input_terminal = sys.stdin.isatty()
        self.interactive = (
            self.input_terminal and sys.stdout.isatty()
            and os.environ.get("TERM", "") != "dumb")
        self.color = self.interactive and "NO_COLOR" not in os.environ
        self._readline = None
        self._saved_completer = None
        self._saved_delimiters = ""
        self._saved_history: list[str] = []

    def _style(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    @property
    def width(self) -> int:
        return max(12, min(shutil.get_terminal_size((80, 24)).columns, 88))

    def welcome(self) -> None:
        if not self.interactive:
            print("RPNH — AI assistant")
            print(f"session: {terminal_text(self.root)}")
            print("Type /help for basic commands.")
            return
        print()
        print(self._style("╭─ RPNH · Basic " + "─" * max(0, self.width - 17) + "╮", "36"))
        print("  " + self._style("AI assistant", "1"))
        print(f"  Model    {terminal_text(self.model)}")
        print(f"  Folder   {terminal_text(Path.cwd())}")
        print(f"  Session  {terminal_text(self.root)}")
        print(self._style("╰" + "─" * (self.width - 2) + "╯", "36"))
        print("  Send a message to begin. /help for commands · /help viewer for the graph")

    def help(self) -> None:
        print(self._style("Basic commands", "1;36"))
        for command, description in BASIC_COMMANDS:
            print(f"  {command:<20} {description}")
        if self.prompt_recipes:
            for command, description in PROMPT_RECIPE_COMMANDS:
                print(f"  {command:<20} {description}")
        print("\nEnter sends · trailing \\ continues on another line")
        print("Up/Down recalls input · Tab completes commands (with readline)")
        print("Ctrl+C at input shows exit guidance · Ctrl+D leaves at an empty prompt")
        print("Task controls: /help tasks · Local guidance: /help viewer | /help provider")
        print("Use // to send literal text starting with /; /history is main-conversation history.")

    def clear(self) -> None:
        if self.interactive:
            print("\033[2J\033[H", end="", flush=True)
            self.welcome()
        else:
            print("Screen clearing is available in an interactive terminal.")

    def status(self, *, focus: str, turn_state: str) -> None:
        print(f"Frontend  basic\nModel     {terminal_text(self.model)}\nSession   {terminal_text(self.root)}")
        print(f"Focus     {terminal_text(focus)}\nTurn      {terminal_text(turn_state)}")

    def status_details(self, detail: Mapping) -> None:
        """Print only the current owner's already-projected status fields."""
        emit = lambda name, value, missing="unknown": print(
            f"{name}: {_status_value(value, missing=missing)}")
        print("Main status details (current local Owner; observation only)")
        emit("Frontend", "basic")
        emit("Focus", "main")
        emit("Session", detail["root"])
        emit("Current shell folder", detail["cwd"])
        emit("Main thread ref", detail["thread_ref"])
        emit("Turn", detail["turn_state"])
        emit("Active ordinal", detail["active_ordinal"],
             "not active" if detail["turn_state"] == "ready" else "unknown")
        emit("Active turn ref", detail["active_ref"])
        emit("Latest recorded turn ref", detail["latest_ref"])
        emit("Latest committed turn ref", detail["latest_committed_ref"])
        emit("Committed conversation messages", detail["committed_messages"])
        print("Ready means no active main turn; it is not a child or history verdict.")
        print("Selected execution (last successful Owner profile persistence, not provider observation)")
        profile = detail["profile"]
        p = _mapping(profile)
        if profile is None:
            print("Profile selection: unknown")
        for field, title in (
            ("selection_id", "Logical selection"), ("physical_profile", "Physical profile"),
            ("provider", "Provider"), ("model_condition", "Model condition"),
            ("reasoning_effort", "Reasoning effort"), ("adapter_kind", "Adapter kind"),
        ):
            emit(title, p.get(field), "not selected / unknown" if field == "reasoning_effort" else "unknown")
        print("Selected context configuration (limits only; not measured use)")
        for field, title in (
            ("max_output_tokens", "Max output tokens"),
            ("main_history_message_limit", "Main history message limit"),
            ("context_window_tokens", "Context window tokens"),
            ("context_compaction_retained_tokens", "Compaction retained tokens"),
            ("context_pressure_trigger_ratio", "Context pressure trigger ratio"),
        ):
            emit(title, p.get(field), "not configured / unknown")
        emit("Registered selection source", detail["selection_origin"])
        emit("Selection turn ref", detail["selection_ref"])
        emit("Native workflow-node selection", detail["native_state"])
        for row in detail["native_rows"]:
            emit("  Native declaration", row)
        emit("Main managed selection", detail["managed_state"])
        for row in detail["managed_rows"]:
            emit("  Managed declaration", row)
        print("Registered labels are not model-visible tools, authorization or execution.")
        if detail["observed_child"]:
            print("Active child source (separate original observation)")
            emit("  Child task ref", detail["child_task_ref"])
            emit("  Child run ref", detail["child_run_ref"])
            emit("  Child observation", detail["child_outcome"])
            emit("  Child run outcome", detail["child_run_outcome"])
            emit("  Child terminal result ref", detail["child_result_ref"])
        for row in detail["child_links"]:
            emit("Parent link only (not current child state)", row)
        print("Actual last request tools, context tokens, usage and cost: not observed by this status command.")
        print("Use /status for current focus, /task ID status, /task ID audit or /task ID recovery-info for an exact lawful child.")

    def history(self, messages: list[tuple[str, str]]) -> None:
        recent = messages[-10:]
        if not recent:
            print("No conversation messages yet.")
            return
        print(self._style("Recent main conversation", "1;36"))
        for role, body in recent:
            print(self._style(f"\n{terminal_text(role.capitalize())}", "1"))
            print(terminal_text(body, multiline=True))

    def _complete(self, text: str, state: int) -> str | None:
        line = self._readline.get_line_buffer()
        candidates_for_line = self._prompt_candidates if self.prompt_recipes else self._candidates
        candidates = candidates_for_line(line, self._readline.get_begidx() == 0)
        matches = [candidate for candidate in candidates if candidate.startswith(text)]
        return matches[state] if state < len(matches) else None

    @staticmethod
    def _candidates(line: str, at_start: bool) -> tuple[str, ...]:
        line = line.lstrip()
        if line.startswith("/frontend "):
            candidates = ("basic", "codex", "opencode", "dsh")
        elif line.startswith("/status "):
            candidates = ("details",)
        elif line.startswith("/help "):
            from .help_catalog import help_topics
            candidates = ("tasks", *help_topics())
        elif at_start:
            candidates = tuple(dict.fromkeys(command.split()[0] for command, _ in BASIC_COMMANDS))
        else:
            candidates = ()
        return candidates

    @staticmethod
    def _prompt_candidates(line: str, at_start: bool) -> tuple[str, ...]:
        if line.lstrip().startswith("/prompt "):
            return ("preview", "send", "cancel")
        candidates = BasicTerminal._candidates(line, at_start)
        if at_start:
            return (*candidates, "/prompts", "/prompt")
        return candidates

    def __enter__(self) -> BasicTerminal:
        if not self.interactive:
            return self
        try:
            import readline
        except ImportError:
            return self
        self._readline = readline
        self._saved_completer = readline.get_completer()
        self._saved_delimiters = readline.get_completer_delims()
        self._saved_history = [
            readline.get_history_item(index) or ""
            for index in range(1, readline.get_current_history_length() + 1)]
        readline.clear_history()
        readline.set_completer_delims(" \t\n")
        readline.set_completer(self._complete)
        if "libedit" in (readline.__doc__ or ""):
            readline.parse_and_bind("bind ^I rl_complete")
        else:
            readline.parse_and_bind("tab: complete")
        return self

    def __exit__(self, *_args) -> None:
        if self._readline is not None:
            self._readline.set_completer(self._saved_completer)
            self._readline.set_completer_delims(self._saved_delimiters)
            self._readline.clear_history()
            for line in self._saved_history:
                self._readline.add_history(line)

    def read_message(self, *, focus: str, turn_state: str, idle_observer=None) -> str:
        if self.interactive:
            print()
            print(self._style("─" * self.width, "2"))
            print(self._style(
                f"  basic · {terminal_text(focus)} · main turn: {terminal_text(turn_state)}", "2"))
            # Readline needs nonprinting delimiters around ANSI prompt bytes.
            prompt = ("\001\033[36m\002›\001\033[0m\002 "
                      if self.color else "› ")
        else:
            prompt = f"RPNH[{terminal_text(focus)}] › "
        idle_input = None
        if self.interactive and idle_observer is not None:
            try:
                from .idle_prompt import read_line as idle_input
            except ModuleNotFoundError as exc:
                if exc.name not in {"prompt_toolkit", "wcwidth"}:
                    raise
                idle_observer.pause_idle()
                if getattr(idle_observer, "group_selected", False):
                    print("Automatic Hook notices need the terminal-hooks extra; /hooks poll still works.")
                else:
                    print("Automatic Hook notices need the terminal-hooks extra; hooks poll/wait still work.")
        lines: list[str] = []
        while True:
            current_prompt = prompt if not lines else "… "
            candidates = self._prompt_candidates if self.prompt_recipes else self._candidates
            line = (idle_input(current_prompt, idle_observer, self._readline, candidates)
                    if idle_input is not None and idle_observer.idle_active
                    else input(current_prompt))
            continued = self.input_terminal and line.endswith("\\")
            lines.append(line[:-1] if continued else line)
            if not continued:
                raw = "\n".join(lines)
                # Only the newly selected explicit direct-user command retains
                # its task-tail whitespace. All old Basic entries stay exact stock.
                if raw.lstrip().startswith("/agent-direct-user "):
                    return raw.lstrip()
                return raw.strip()

    @contextmanager
    def working(self) -> Iterator[None]:
        if self.interactive:
            print(self._style("\n● Working…  Ctrl+C to interrupt", "2"), flush=True)
        yield
