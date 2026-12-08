"""Interactive user-facing RPNH terminal."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import shlex
import sys
from typing import Sequence
from uuid import uuid4

from cpn.rpnh.agent_tasks import AgentStage
from cpn.rpnh.main_session import (
    MainSession,
    MainSessionExecutionFailed,
    MainSessionPaused,
)
from cpn.rpnh.user_config import (
    config_path,
    discover_profiles,
    interactive_setup,
    missing_credentials,
    profile_for_path,
    read_selected_path,
    resolve_execution_path,
    select_profile,
)


def _parser() -> argparse.ArgumentParser:
    from cpn.frontend.codex_app_server import CODEX_FRONTEND_VERSION
    from cpn.frontend.opencode_protocol import OPENCODE_VERSION
    from cpn.rpnh.frontend_config import FRONTENDS
    parser = argparse.ArgumentParser(
        prog="rpnh",
        description="RPNH — an AI assistant for conversations and tasks",
        epilog=(
            "Start with `rpnh init`; check configuration with `rpnh doctor`. "
            "Offline guidance: `rpnh help viewer` (no configuration or model call). "
            "Choose or configure an interface with `rpnh frontend`; "
            "commands: `rpnh config {init|add|build|list|show|use|setup|doctor|frontend}` and "
            "`rpnh net --run RUN_DIR` or `rpnh net --read-host-config FILE --view`; "
            "stream exact origin pages with `rpnh origin --read-host-config HOST.json "
            "--root ROOT.json` (NDJSON, one session/cut, nonzero means incomplete); "
            "export installed examples with "
            "`rpnh examples export --output DIR`; inspect data-only packages with "
            "`rpnh package {preview|resolve} ZIP`"),
    )
    parser.add_argument(
        "--execution", type=Path,
        help=("LLM execution selection; a resume without this option uses "
              "the session's persisted profile, while a fresh session uses "
              "RPNH_EXECUTION_CONFIG or the saved user default"),
    )
    parser.add_argument(
        "--save-default", action="store_true",
        help="save --execution as the user default, then start RPNH",
    )
    session = parser.add_mutually_exclusive_group()
    session.add_argument(
        "--session-dir", type=Path,
        help="absent operational directory for this fresh CLI session",
    )
    session.add_argument(
        "--resume", type=Path, metavar="SESSION_DIR",
        help="resume an existing RPNH main session",
    )
    parser.add_argument(
        "--prompt", help="run one main-session turn and exit the input loop",
    )
    parser.add_argument(
        "--frontend", choices=FRONTENDS, default=None,
        help=("choose a frontend explicitly; interactive fresh sessions show a menu, "
              "and resume reuses the session's last frontend; "
              f"auto uses Codex {CODEX_FRONTEND_VERSION} when available, "
              f"otherwise basic; OpenCode {OPENCODE_VERSION} and DSH are explicit"),
    )
    parser.add_argument(
        "--no-open-browser", action="store_true",
        help="DSH: print the local URL without opening a desktop browser",
    )
    return parser


def _print_json(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))


def _config_path() -> Path:
    return config_path()


def _execution_path(explicit: Path | None, *, save_default: bool) -> Path:
    return resolve_execution_path(
        explicit, save_default=save_default,
        allow_interactive_setup=False)


def _config_parser() -> argparse.ArgumentParser:
    from cpn.rpnh.frontend_config import FRONTENDS
    parser = argparse.ArgumentParser(
        prog="rpnh config",
        description="RPNH-owned provider and exact-model configuration",
    )
    commands = parser.add_subparsers(dest="config_command", required=True)
    frontend = commands.add_parser(
        "frontend", help="show or save the default presentation frontend")
    frontend.add_argument("preference", nargs="?", choices=FRONTENDS)
    frontend.add_argument("--dsh-source", type=Path,
                          help="prepared DSH source checkout for the DSH frontend")
    frontend.add_argument("--dsh-compatibility-profile",
                          help="persist a packaged DSH Web profile; managed changes require reconfiguration")
    init = commands.add_parser(
        "init", help="create an empty catalog for manual/scripted configuration")
    init.add_argument("--catalog", type=Path)
    commands.add_parser("list", help="list user-generated profiles")
    commands.add_parser("show", help="show the active profile")
    use = commands.add_parser(
        "use", help="select one user-configured profile or exact pair")
    use.add_argument("provider_or_profile")
    use.add_argument("model", nargs="?")
    use.add_argument(
        "--effort",
        help="select one effort declared for the chosen exact model")
    commands.add_parser("setup", help="create or select a model interactively")
    commands.add_parser("add", help="add a model without editing JSON")
    doctor = commands.add_parser("doctor", help="check local configuration without model calls")
    doctor.add_argument("--execution", type=Path)
    doctor.add_argument("--json", action="store_true")
    build = commands.add_parser(
        "build", help="generate profiles from one provider-model catalog")
    build.add_argument("--catalog", type=Path)
    build.add_argument("--output-root", type=Path)
    build.add_argument(
        "--check", action="store_true",
        help="verify generated profiles without changing files")
    return parser


def _config_command(argv: Sequence[str]) -> int:
    args = _config_parser().parse_args(argv)
    if args.config_command == "frontend":
        from cpn.rpnh.frontend_config import (
            read_frontend_preferences, save_frontend_preferences,
        )
        preference = read_frontend_preferences()
        if (args.preference is not None or args.dsh_source is not None
                or args.dsh_compatibility_profile is not None):
            preference = save_frontend_preferences(
                args.preference or preference.frontend,
                dsh_source=args.dsh_source,
                dsh_compatibility_profile=args.dsh_compatibility_profile)
        _print_json({"frontend": preference.frontend,
                     "dsh_source": (None if preference.dsh_source is None
                                    else str(preference.dsh_source)),
                     "dsh_compatibility_profile": preference.dsh_compatibility_profile,
                     "installation_id": preference.installation_id})
        return 0
    if args.config_command == "init":
        from cpn.rpnh.provider_setup import initialize_provider_catalog
        _print_json(initialize_provider_catalog(args.catalog))
        return 0
    if args.config_command == "list":
        selected = read_selected_path()
        profiles = discover_profiles()
        selected_profile = (
            None if selected is None else profile_for_path(selected))
        logical_profiles = [
            profile for profile in profiles
            if profile.reasoning_effort
            == profile.default_reasoning_effort]
        projected = []
        for logical in logical_profiles:
            public = logical
            if (selected_profile is not None
                    and selected_profile.selection_id
                    == logical.selection_id):
                public = selected_profile
            projected.append(public.as_public_dict(
                selected=selected_profile is not None
                and selected_profile.selection_id
                == logical.selection_id))
        _print_json(projected)
        return 0
    if args.config_command == "show":
        selected = read_selected_path()
        if selected is None:
            raise ValueError("no RPNH profile is selected")
        _print_json(profile_for_path(selected).as_public_dict(selected=True))
        return 0
    if args.config_command == "use":
        profile = select_profile(
            args.provider_or_profile, args.model,
            reasoning_effort=args.effort)
        _print_json(profile.as_public_dict(selected=True))
        return 0
    if args.config_command == "build":
        from cpn.rpnh.provider_setup import build_provider_catalog
        _print_json(build_provider_catalog(
            args.catalog, args.output_root, check=args.check))
        return 0
    if args.config_command == "doctor":
        return _doctor(args.execution, as_json=args.json)
    _require_setup_terminal()
    if args.config_command == "add":
        from cpn.rpnh.onboarding import setup_profile
        setup_profile(add_new=True)
    else:
        interactive_setup()
    return 0


def _require_setup_terminal() -> None:
    if not sys.stdin.isatty():
        raise ValueError(
            "interactive setup needs a terminal; run `rpnh init` there, or "
            "use `rpnh config init/build/use` for scripted configuration")


def _doctor(execution: Path | None = None, *, as_json: bool = False) -> int:
    from cpn.rpnh.onboarding import configuration_report
    report = configuration_report(execution)
    if as_json:
        _print_json(report)
    else:
        print("RPNH configuration check (offline)")
        for item in report["checks"]:
            print(f"  {item['status'].upper()}: {item['check']}: {item['detail']}")
        print("No provider request sent; this does not test network or model availability.")
        if report["ready"]:
            print("Local checks passed. Start with: rpnh")
    return 0 if report["ready"] else 1


def _native_frontend_options(frontend: str) -> dict:
    from cpn.rpnh.frontend_config import read_frontend_preferences

    preferences = read_frontend_preferences()
    binary = getattr(preferences, f"{frontend}_binary")
    if frontend == "codex":
        binary = os.environ.get("RPNH_CODEX_BIN") or binary
    profile = getattr(preferences, f"{frontend}_compatibility_profile")
    if frontend == "opencode":
        from cpn.frontend.opencode_protocol import OPENCODE_VERSION
        if profile == OPENCODE_VERSION:
            profile = None  # The existing launcher's default entry takes None.
    options = {}
    if binary is not None:
        options[f"{frontend}_binary"] = str(binary)
    if profile is not None:
        options["compatibility_profile"] = profile
    return options


def _choose_frontend(requested: str | None) -> str:
    from cpn.rpnh.frontend_config import read_frontend_preferences, preferences_path
    preferences = read_frontend_preferences()
    if requested is None:
        requested = preferences.frontend
    if requested != "auto":
        return requested
    if not sys.stdin.isatty():
        return "basic"
    if preferences.installation_id is not None:
        from cpn.rpnh.install_contract import read_installed
        record = read_installed(preferences_path().parent)
        return "codex" if "codex" in record["components"] else "basic"
    from cpn.frontend.codex_app_server import _compatibility_profile
    from cpn.rpnh.frontend_setup import frontend_status
    options = _native_frontend_options("codex")
    version = _compatibility_profile(options.get("compatibility_profile")).version
    status = frontend_status("codex")
    if not status["available"]:
        if (os.environ.get("RPNH_CODEX_BIN") or preferences.codex_binary is not None
                or preferences.codex_compatibility_profile is not None):
            raise RuntimeError(status["detail"])
        print(f"Using the built-in terminal. Optional Codex {version} frontend is unavailable.",
              file=sys.stderr)
        return "basic"
    return "codex"


def _startup_frontend(args: argparse.Namespace) -> str:
    from cpn.rpnh.frontend_config import read_frontend_preferences
    from cpn.rpnh.frontend_onboarding import choose_frontend
    from cpn.rpnh.session_frontend import read_session_frontend

    if args.prompt is not None:
        return "basic"
    requested = args.frontend
    if requested is None and args.resume is not None:
        requested = read_session_frontend(args.resume)
    if requested is not None:
        selected = _choose_frontend(requested)
        if requested != "auto" and sys.stdin.isatty():
            from cpn.rpnh.frontend_setup import frontend_status
            if not frontend_status(selected)["available"]:
                return choose_frontend(selected)
        return selected
    if sys.stdin.isatty():
        return choose_frontend()
    preference = read_frontend_preferences().frontend
    if preference == "auto":
        raise ValueError(
            "No frontend selected. Run `rpnh frontend setup` in a terminal, "
            "or select one explicitly with --frontend basic|codex|opencode|dsh.")
    return _choose_frontend(preference)


def _frontend_command(argv: Sequence[str]) -> int:
    from cpn.rpnh.frontend_onboarding import FRONTEND_LABELS, choose_frontend
    from cpn.rpnh.frontend_setup import frontend_status

    parser = argparse.ArgumentParser(
        prog="rpnh frontend", description="Choose, connect or switch RPNH frontends")
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("list", help="show frontend readiness without installing")
    setup = commands.add_parser("setup", help="connect or install a frontend")
    setup.add_argument("frontend", nargs="?", choices=tuple(FRONTEND_LABELS))
    setup.add_argument("--codex-bin", type=Path, dest="codex_binary")
    setup.add_argument("--opencode-bin", type=Path, dest="opencode_binary")
    setup.add_argument("--dsh-source", type=Path)
    setup.add_argument("--install", action="store_true", default=None,
                       help="explicitly allow missing frontend dependencies and assets to be prepared")
    setup.add_argument("--codex-compatibility-profile", help="packaged Codex profile; omitted keeps the saved selection")
    setup.add_argument("--opencode-compatibility-profile", help="packaged OpenCode profile; omitted keeps the saved selection")
    setup.add_argument("--dsh-compatibility-profile", help="packaged DSH Web profile; saved for subsequent launches")
    switch = commands.add_parser("switch", help="change the default or reopen a session in another frontend")
    switch.add_argument("frontend", choices=tuple(FRONTEND_LABELS))
    switch.add_argument("--resume", type=Path, metavar="SESSION_DIR")
    options = parser.parse_args(argv)
    if options.action == "list":
        _print_json([frontend_status(name) for name in FRONTEND_LABELS])
        return 0
    if options.action == "switch" and options.resume is not None:
        return main([
            "--frontend", options.frontend, "--resume", str(options.resume)])
    selected = getattr(options, "frontend", None)
    if selected is None:
        _require_setup_terminal()
    bindings = {
        key: getattr(options, key) for key in (
            "codex_binary", "opencode_binary", "dsh_source", "install",
            "codex_compatibility_profile", "opencode_compatibility_profile", "dsh_compatibility_profile")
        if getattr(options, key, None) is not None}
    selected = choose_frontend(selected, **bindings)
    print(f"Frontend configured: {selected}. Start with: rpnh")
    return 0


def _net_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rpnh net", description="RPNH read-only PetriNet viewer")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--run", type=Path)
    source.add_argument("--read-host-config", type=Path,
                        help="trusted local independent read-HOST JSON; use --view or --preflight")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--show-resources", action="store_true")
    parser.add_argument("--resources-only", action="store_true")
    parser.add_argument("--node")
    parser.add_argument("--output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--view", action="store_true")
    mode.add_argument("--preflight", action="store_true",
                      help="describe the selected read-HOST and close it without a listener or object query")
    mode.add_argument("--result-evidence", action="store_true",
                      help="inspect registered result/request evidence and existing stop limits for --run")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--max-checkpoints", type=int, default=2048)
    parser.add_argument("--max-firings", type=int, default=2000)
    parser.add_argument(
        "--session-timeout", type=float, default=3600.0, metavar="SECONDS",
        help="close the viewer after this duration (default 3600); 0 explicitly keeps it open until Ctrl+C")
    return parser


def _net_command(argv: Sequence[str]) -> int:
    args = _net_parser().parse_args(argv)
    if not math.isfinite(args.session_timeout) or args.session_timeout < 0:
        raise ValueError("--session-timeout must be finite and non-negative")
    if not args.view and args.session_timeout != 3600.0:
        raise ValueError("--session-timeout requires --view")
    if args.preflight or args.result_evidence:
        if (args.show_resources or args.resources_only or args.node is not None
                or args.output is not None or args.no_open
                or args.host != "127.0.0.1" or args.port != 0):
            raise ValueError("inspection modes cannot use viewer or resource-projection options")
        if args.preflight:
            if args.read_host_config is None:
                raise ValueError("--preflight requires --read-host-config")
            from cpn.rpnh.collaboration.reader_preflight import preflight_read_host
            preflight_read_host(args.read_host_config, emit=_print_json)
        else:
            if args.run is None:
                raise ValueError("--result-evidence requires --run")
            from cpn.rpnh.agent_result_inspection import project_registry_agent_results
            from cpn.rpnh.agent_tasks import agent_task_catalog
            _print_json(project_registry_agent_results(args.run, catalog=agent_task_catalog()))
        return 0
    if args.view:
        incompatible = []
        if args.resources_only:
            incompatible.append("--resources-only")
        if args.node is not None:
            incompatible.append("--node")
        if args.output is not None:
            incompatible.append("--output")
        if args.format != "text":
            incompatible.append("--format")
        if incompatible:
            raise ValueError(
                "rpnh net --view does not accept " + ", ".join(incompatible))
    if args.read_host_config is not None:
        if not args.view:
            raise ValueError("--read-host-config requires --view")
        from cpn.rpnh.collaboration.read_host_config import open_read_host_session
        from cpn.frontend.comparison_context import ComparisonProvider
        from cpn.frontend.server import serve_projection
        with open_read_host_session(args.read_host_config) as session:
            serve_projection(ComparisonProvider(session), host=args.host,
                             port=args.port, open_browser=not args.no_open,
                             show_resources=args.show_resources,
                             session_timeout_seconds=args.session_timeout)
        return 0
    forwarded = ["net", "view" if args.view else "show"]
    forwarded.extend(("--run", str(args.run)))
    if args.show_resources:
        forwarded.append("--show-resources")
    if args.view:
        if args.no_open:
            forwarded.append("--no-open")
        forwarded.extend(("--host", args.host, "--port", str(args.port)))
        forwarded.extend((
            "--max-checkpoints", str(args.max_checkpoints),
            "--max-firings", str(args.max_firings),
            "--session-timeout", str(args.session_timeout)))
    else:
        forwarded.extend(("--format", args.format))
        if args.resources_only:
            forwarded.append("--resources-only")
        if args.node is not None:
            forwarded.extend(("--node", args.node))
        if args.output is not None:
            forwarded.extend(("--output", str(args.output)))
    from cpn.cli import main as cpn_main
    return cpn_main(forwarded)


@dataclass(slots=True)
class _BasicFrontendState:
    """Process-local focus; task execution remains independent/background."""

    selected_task_id: str | None = None
    hooks: object | None = None


def _selected_task_id(state: _BasicFrontendState) -> str:
    if state.selected_task_id is None:
        raise ValueError("no child task is selected; use /switch TASK_ID")
    return state.selected_task_id


def _run_task_action(
        session: MainSession, task_id: str, action: str,
        payload: str | None,
) -> None:
    if action == "status" and payload is None:
        _print_json(session.task_control.status(task_id))
    elif action == "result" and payload is None:
        _print_json(session.task_control.result(task_id))
    elif action == "audit" and payload is None:
        from cpn.rpnh.task_audit import terminal_evidence
        _print_json(terminal_evidence(session.task_control, task_id))
    elif action == "net":
        options = shlex.split(payload or "")
        if not options:
            projection = session.task_control.net(task_id)
            _print_json({"source": projection["source"],
                         "summary": projection["summary"]})
        elif options[0] == "view":
            flags = options[1:]
            allowed = {"--show-resources", "--no-open"}
            if (any(flag not in allowed for flag in flags)
                    or len(flags) != len(set(flags))):
                raise ValueError(
                    "usage: /net view [--show-resources] [--no-open]")
            handle = session.task_control.get(task_id)
            arguments = ["--run", str(handle.run_dir), "--view", *flags]
            _net_command(arguments)
        else:
            raise ValueError(
                "usage: /net [view [--show-resources] [--no-open]]")
    elif action == "stop" and payload is None:
        _print_json(session.task_control.stop(task_id))
    elif action == "checkpoints" and payload is None:
        _print_json(session.task_control.checkpoints(task_id))
    elif action == "resume" and payload is None:
        _print_json(session.task_control.resume(task_id))
    elif action == "reopen" and payload:
        checkpoint, separator, reason = payload.partition(" :: ")
        checkpoint = checkpoint.strip()
        if not checkpoint or (separator and not reason.strip()):
            raise ValueError(
                "usage: /task ID reopen CHECKPOINT [:: REASON]")
        options = {}
        if separator:
            options["reason"] = reason.strip()
        _print_json(session.task_control.reopen(
            task_id, checkpoint, **options))
    elif action == "message" and payload:
        if " :: " in payload:
            target, body = payload.split(" :: ", 1)
            reply = session.task_control.message(
                task_id, body, target=target.strip())
        else:
            reply = session.task_control.message(task_id, payload)
        _print_json(reply)
    else:
        raise ValueError("invalid task command")


def _task_command(
        session: MainSession, line: str,
        state: _BasicFrontendState | None = None,
) -> bool:
    if line == "/help":
        from cpn.rpnh.basic_terminal import BasicTerminal
        BasicTerminal(session.root, "").help()
        return True
    if line == "/help tasks":
        print("""Commands:
  /tasks                       list child task objects
  /agent PROMPT                launch one independent single-agent task
  /agent-profile FILE -- PROMPT
                               launch one ordinary Worker using an explicit local TOML profile
  /workflow PROMPT             ask the main-session Designer to launch a graph workflow
  /switch ID | /switch main    change the CLI focus without stopping any task
  /current                     show the current CLI focus
  /frontend [NAME]              reopen this session in basic, codex, opencode or dsh
  /task ID status              inspect process and Registry projection
  /task ID hooks MANIFEST [--idle]   attach project-selected settlement notices
  /task ID hooks poll|wait SECONDS|off   read or detach the observer
  /task ID result              read the registered terminal result
  /task ID audit               inspect its current terminal evidence without reading the result
  /task ID net                 show PetriNet summary
  /task ID net view [--show-resources] [--no-open]
  /task ID message TEXT        queue input for a single-agent task
  /task ID message TARGET :: TEXT
  /task ID stop                checkpoint-stop this exact task process
  /task ID resume              resume an owner-stopped task from Registry
  /task ID checkpoints         list selectable committed Petri checkpoints
  /task ID reopen CHECKPOINT [:: REASON]
                               start a new generation with owner guidance
  /status | /result | /net | /message | /stop | /resume
                               operate on the selected child task
  /resume                      with main selected, settle terminal evidence or continue a paused turn
  /rollback                    with main selected, return to its prior completed turn
  TEXT                         talk to main, or message the selected single-agent
  /quit                        leave the main session without stopping tasks""")
        return True
    if line.startswith("/help "):
        from cpn.rpnh.help_catalog import help_command
        try:
            arguments = shlex.split(line)[1:]
        except ValueError:
            print("Help arguments have an unmatched quote. Use /help viewer.", file=sys.stderr)
            return True
        help_command(arguments)
        return True
    if line == "/tasks":
        session.reconcile_child_registry_links()
        _print_json(session.task_control.list())
        return True
    if line.startswith("/agent "):
        prompt = line[len("/agent "):].strip()
        handle = session.launch(prompt, (AgentStage(
            "worker", "Complete the requested task and return its result."),))
        print(f"launched {handle.task_id} (single_agent)")
        if state is not None:
            state.selected_task_id = handle.task_id
            print(f"selected {handle.task_id}")
        return True
    if line == "/agent-profile" or line.startswith("/agent-profile "):
        if state is None:
            raise ValueError("agent profiles require the interactive Basic frontend")
        from cpn.rpnh.independent_agent_profile import IndependentAgentProfile
        selected, separator, prompt = line[len("/agent-profile"):].strip().partition(" -- ")
        files = shlex.split(selected)
        if not separator or len(files) != 1 or not prompt.strip():
            raise ValueError("usage: /agent-profile FILE -- PROMPT")
        profile = IndependentAgentProfile.load(Path(files[0]))
        handle = session.launch(prompt.strip(), independent_profile=profile)
        print(f"launched {handle.task_id} (independent profile {profile.name})")
        state.selected_task_id = handle.task_id
        print(f"selected {handle.task_id}")
        return True
    if line.startswith("/workflow "):
        prompt = line[len("/workflow "):].strip()
        try:
            decision, handle = session.turn(
                prompt, required_task_kind="workflow")
        except MainSessionPaused:
            print(
                "[RPNH workflow design turn paused; use /resume to continue "
                "or /rollback to return to the prior completed main turn]")
            return True
        except MainSessionExecutionFailed as exc:
            print(f"[RPNH workflow design turn failed: {exc}]", file=sys.stderr)
            return True
        print(decision.reply)
        if handle is None:
            print("[main Designer returned no valid workflow graph]")
        else:
            print(f"launched {handle.task_id} (workflow)")
            if state is not None:
                state.selected_task_id = handle.task_id
                print(f"selected {handle.task_id}")
        return True
    if line.startswith("/switch "):
        if state is None:
            raise ValueError("task switching requires the interactive frontend")
        target = line[len("/switch "):].strip()
        if target == "main":
            state.selected_task_id = None
        else:
            session.task_control.get(target)
            state.selected_task_id = target
        print("selected " + (state.selected_task_id or "main"))
        return True
    if line == "/current":
        selected = None if state is None else state.selected_task_id
        _print_json({"selected": selected or "main"})
        return True
    if line.startswith("/task "):
        parts = line.split(maxsplit=3)
        if len(parts) < 3:
            raise ValueError(
                "usage: /task ID {status|result|net|message|stop|checkpoints|resume|reopen|hooks|audit}")
        if parts[2] == "hooks":
            if state is None:
                raise ValueError("Hooks require the interactive Basic frontend")
            from cpn.rpnh.basic_hooks import BasicHooks
            if state.hooks is None:
                state.hooks = BasicHooks()
            try:
                state.hooks.command(session, parts[1], None if len(parts) == 3 else parts[3])
            except KeyboardInterrupt:
                print("Hook wait interrupted")
            return True
        _run_task_action(
            session, parts[1], parts[2],
            None if len(parts) == 3 else parts[3])
        return True
    selected_commands = {
        "/status": "status", "/result": "result", "/stop": "stop",
    }
    if line == "/resume":
        if state is None:
            raise ValueError("resume requires interactive state")
        if state.selected_task_id is not None:
            _run_task_action(
                session, state.selected_task_id, "resume", None)
            return True
        try:
            snapshot = session.active_turn_snapshot()
            if snapshot is not None and snapshot.state == "terminal":
                reconciliation = session.reconcile_active_turn()
                if (reconciliation.state != "committed"
                        or reconciliation.decision is None):
                    raise RuntimeError(
                        "terminal main turn did not commit during explicit "
                        "reconciliation")
                decision, task = (
                    reconciliation.decision, reconciliation.child)
            else:
                decision, task = session.resume_paused_turn()
        except MainSessionPaused:
            print("[RPNH main turn paused again; its checkpoint is retained]")
            return True
        except MainSessionExecutionFailed as exc:
            print(f"[RPNH main turn failed: {exc}]", file=sys.stderr)
            return True
        _print_main_result(decision, task)
        return True
    if line == "/rollback":
        if state is None or state.selected_task_id is not None:
            raise ValueError(
                "main-session rollback requires /switch main")
        session.rollback_paused_turn()
        print(
            "[RPNH main session returned to the prior completed turn; "
            "the paused child Registry was retained]")
        return True
    if line in selected_commands:
        if state is None:
            raise ValueError("selected-task commands require interactive state")
        _run_task_action(
            session, _selected_task_id(state), selected_commands[line], None)
        return True
    if line == "/net" or line.startswith("/net "):
        if state is None:
            raise ValueError("selected-task commands require interactive state")
        _run_task_action(
            session, _selected_task_id(state), "net",
            None if line == "/net" else line[len("/net "):])
        return True
    if line.startswith("/message "):
        if state is None:
            raise ValueError("selected-task commands require interactive state")
        _run_task_action(
            session, _selected_task_id(state), "message",
            line[len("/message "):])
        return True
    return False


def _route_selected_input(
        session: MainSession, state: _BasicFrontendState, text: str,
) -> None:
    task_id = _selected_task_id(state)
    handle = session.task_control.get(task_id)
    if handle.kind == "workflow":
        if " :: " not in text:
            raise ValueError(
                "selected workflow input requires TARGET :: TEXT")
        target, body = text.split(" :: ", 1)
        reply = session.task_control.message(
            task_id, body, target=target.strip())
    else:
        reply = session.task_control.message(task_id, text)
    _print_json(reply)


def _print_main_result(decision, task) -> None:
    print(decision.reply)
    if not decision.protocol_valid:
        print("[main agent returned prose; no child task was launched]")
    if task is not None:
        print(f"[launched {task.task_id}: {task.kind}]")


def _run_turn(session: MainSession, text: str) -> bool:
    try:
        decision, task = session.turn(text)
    except MainSessionPaused:
        print(
            "[RPNH main turn paused at its checkpoint; use /resume to "
            "continue or /rollback to return to the prior completed turn]")
        return True
    except MainSessionExecutionFailed as exc:
        print(f"[RPNH main turn failed: {exc}]", file=sys.stderr)
        return False
    _print_main_result(decision, task)
    return True


def _run_basic_frontend(
        args: argparse.Namespace, root: Path, execution: Path,
) -> int:
    """Own one canonical MainSession root for the Basic frontend lifetime."""

    from cpn.rpnh.session_access import (
        MainSessionOwnerLease,
        inspect_main_session_root,
    )

    from cpn.rpnh.basic_terminal import BasicTerminal

    lease = None
    terminal = None
    snapshot = None
    frontend_state = None
    try:
        if args.resume is not None:
            descriptor = inspect_main_session_root(root)
            if descriptor.execution_config_path != execution.resolve():
                raise ValueError(
                    "resume execution profile differs from the session's "
                    "persisted exact profile")
            lease = MainSessionOwnerLease(descriptor)
            from cpn.rpnh.task_control import TaskControl

            # Adoption is observational; explicit actions activate execution.
            session = MainSession.resume(
                root, execution, task_control=object(), owner_lease=lease)
            session.task_control = TaskControl(
                session.child_path_root / "tasks",
                recover_pending_launches=False)
            snapshot = session.active_turn_snapshot()
            if (snapshot is not None and snapshot.state in {
                    "accepted", "pending_start", "running"}):
                raise RuntimeError(
                    "resumed main-session turn remains active; resolve or "
                    "interrupt it before accepting new input")
            if (snapshot is not None and snapshot.state not in {
                    "terminal", "stopped_by_owner"}):
                raise RuntimeError(
                    "unsupported resumed main-session state: "
                    f"{snapshot.state}")
        else:
            lease = MainSessionOwnerLease.reserve_for_creation(root)
            session = MainSession(
                root, execution, owner_root_reserved=True, owner_lease=lease)

        from cpn.rpnh.session_frontend import remember_session_frontend
        remember_session_frontend(root, "basic", lease=lease)
        if args.prompt is not None:
            print("RPNH — AI assistant")
            print(f"session: {session.root}")
            print("Type /help for task controls.")
            return 0 if _run_turn(session, args.prompt) else 1
        model = (profile_for_path(execution).model_condition
                 if execution.is_file() else execution.stem)
        terminal = BasicTerminal(session.root, model)
        terminal.__enter__()
        terminal.welcome()
        if (args.resume is not None and snapshot is not None
                and snapshot.state == "terminal"):
            print(
                "[RPNH main turn has terminal child evidence; use /resume "
                "to commit it and any declared child launch]")
        frontend_state = _BasicFrontendState()
        turn_state = snapshot.state if snapshot is not None else "ready"
        while True:
            try:
                focus = frontend_state.selected_task_id or "main"
                hooks = frontend_state.hooks
                line = terminal.read_message(
                    focus=focus, turn_state=turn_state,
                    idle_observer=hooks if hooks and hooks.idle_active else None)
            except EOFError:
                print()
                return 0
            except KeyboardInterrupt:
                print("\nUse /quit to leave; Ctrl+C interrupted only this input.")
                continue
            if not line:
                continue
            if line in {"/quit", "/exit"}:
                return 0
            try:
                if line == "/clear":
                    terminal.clear()
                    continue
                if line == "/history":
                    terminal.history(session.history)
                    continue
                if line == "/status" and frontend_state.selected_task_id is None:
                    snapshot = session.active_turn_snapshot()
                    turn_state = snapshot.state if snapshot is not None else "ready"
                    terminal.status(focus=focus, turn_state=turn_state)
                    continue
                if line == "/frontend" or line.startswith("/frontend "):
                    from cpn.rpnh.frontend_onboarding import (
                        FrontendSwitch, choose_frontend,
                    )
                    parts = shlex.split(line)
                    if len(parts) > 2:
                        raise ValueError("usage: /frontend [basic|codex|opencode|dsh]")
                    selected = choose_frontend(parts[1] if len(parts) == 2 else None)
                    if selected == "basic":
                        print("This session is already using Basic.")
                        continue
                    raise FrontendSwitch(selected)
                literal = line.startswith("//")
                if literal:
                    line = line[1:]
                working = (literal or not line.startswith("/") or line == "/resume"
                           or line.startswith(("/agent ", "/agent-profile ", "/workflow ")))
                with terminal.working() if working else nullcontext():
                    if literal or not _task_command(session, line, frontend_state):
                        if not literal and line.startswith("/"):
                            raise ValueError("unknown command; use /help")
                        if frontend_state.selected_task_id is None:
                            _run_turn(session, line)
                        else:
                            _route_selected_input(session, frontend_state, line)
                if (literal or not line.startswith("/")
                        or line in {"/resume", "/rollback"}
                        or line.startswith("/workflow ")):
                    snapshot = session.active_turn_snapshot()
                    turn_state = snapshot.state if snapshot is not None else "ready"
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
    finally:
        try:
            if frontend_state is not None and frontend_state.hooks is not None:
                frontend_state.hooks.close()
            if terminal is not None:
                terminal.__exit__(None, None, None)
        finally:
            if lease is not None:
                lease.close()


def main(argv: list[str] | None = None) -> int:
    from cpn.rpnh_console import run_guarded
    arguments = list(sys.argv[1:] if argv is None else argv)
    return run_guarded(arguments, _dispatch)


def _dispatch(arguments: list[str]) -> int:
    # Management commands take their own EX lease before the ordinary
    # runtime guard. Other software/configuration subcommands hold SH.
    if arguments and arguments[0] in {
            "frontend", "config", "net", "plugins", "package", "examples",
            "init", "doctor", "origin"}:
        from cpn.rpnh.update_install import lifecycle_lease
        with lifecycle_lease():
            return _main(arguments)
    return _main(arguments)

def _main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "schedule":
        from cpn.rpnh.schedule_cli import main as schedule_main
        return schedule_main(arguments[1:])
    if arguments and arguments[0] == "update":
        from cpn.rpnh.update_cli import main as update_main
        return update_main(arguments[1:])
    if arguments and arguments[0] == "help":
        from cpn.rpnh_console import offline_help
        return offline_help(arguments)
    # The selected interpreter invokes only this fixed, installed HOST entry.
    # The stdin contract is data; it cannot select a module to import.
    if arguments and arguments[0] == "_environment-host":
        from cpn.rpnh.collaboration.environment_host import main as host_main
        return host_main(arguments[1:])
    # This read-only transport owns safe diagnostics and must never fall through
    # to the generic exception formatter or interactive provider configuration.
    if arguments and arguments[0] == "origin":
        from cpn.rpnh.collaboration.origin_cli import main as origin_main
        return origin_main(arguments[1:])
    # Data-only package inspection must never enter plugin discovery or model
    # configuration. Import its command only when explicitly selected.
    if arguments and arguments[0] == "package":
        from cpn.rpnh.collaboration.package_cli import main as package_main
        try:
            return package_main(arguments[1:])
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"rpnh package: error: {exc}", file=sys.stderr)
            return 2
    from cpn.rpnh.onboarding import SetupCancelled
    if arguments and arguments[0] == "frontend":
        try:
            return _frontend_command(arguments[1:])
        except (SetupCancelled, KeyboardInterrupt) as exc:
            print(str(exc) or "Frontend setup cancelled.", file=sys.stderr)
            return 130
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"rpnh frontend: error: {exc}", file=sys.stderr)
            return 2
    if arguments and arguments[0] in {"init", "doctor"}:
        command = arguments[0]
        parser = argparse.ArgumentParser(
            prog=f"rpnh {command}", description=(
                "Create or select a model interactively" if command == "init"
                else "Check local configuration without sending a provider request"))
        if command == "doctor":
            parser.add_argument("--execution", type=Path)
            parser.add_argument("--json", action="store_true")
            parser.add_argument("--platform", action="store_true",
                                help="check local OS and Python API prerequisites without loading provider configuration")
        options = parser.parse_args(arguments[1:])
        try:
            if command == "doctor":
                if options.platform:
                    from cpn.rpnh.platform_support import main as platform_main
                    return platform_main(["--json"] if options.json else [])
                return _doctor(options.execution, as_json=options.json)
            _require_setup_terminal()
            interactive_setup()
            from cpn.rpnh.frontend_onboarding import choose_frontend
            choose_frontend()
            return 0
        except (SetupCancelled, KeyboardInterrupt) as exc:
            print(str(exc) or "Setup cancelled.", file=sys.stderr)
            return 130
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"rpnh {command}: error: {exc}", file=sys.stderr)
            return 2
    if arguments and arguments[0] == "plugins":
        from cpn.plugins.cli import main as plugins_main
        try:
            return plugins_main(arguments[1:])
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"rpnh plugins: error: {exc}", file=sys.stderr)
            return 2
    if arguments and arguments[0] == "examples":
        from cpn.examples.cli import main as examples_main
        try:
            return examples_main(arguments[1:])
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"rpnh examples: error: {exc}", file=sys.stderr)
            return 2
    if arguments and arguments[0] in {"config", "net"}:
        try:
            return (_config_command(arguments[1:])
                    if arguments[0] == "config"
                    else _net_command(arguments[1:]))
        except SetupCancelled as exc:
            print(str(exc), file=sys.stderr)
            return 130
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            print(f"rpnh: error: {exc}", file=sys.stderr)
            return 2
    parser = _parser()
    args = parser.parse_args(arguments)
    if args.frontend in {"opencode", "dsh"} and args.prompt is not None:
        parser.error(
            f"{args.frontend} is an interactive frontend; use --frontend basic "
            "for a one-shot prompt")
    try:
        if args.resume is not None:
            persisted_execution = (
                MainSession._persisted_execution_config_path(args.resume))
            if persisted_execution is None:
                raise ValueError(
                    "RPNH resume requires a persisted execution profile")
            if args.execution is None:
                if args.save_default:
                    raise ValueError("--save-default requires --execution")
                execution = persisted_execution
            else:
                execution = resolve_execution_path(
                    args.execution, save_default=args.save_default,
                    allow_interactive_setup=False)
                if execution.resolve() != persisted_execution.resolve():
                    raise ValueError(
                        "resume execution profile differs from the session's "
                        "persisted exact profile")
        else:
            execution = resolve_execution_path(
                args.execution,
                save_default=args.save_default,
                allow_interactive_setup=(
                    args.execution is None and args.prompt is None
                    and args.resume is None and sys.stdin.isatty()),
            )
        missing = missing_credentials(execution)
        if missing:
            raise ValueError(
                "selected provider requires environment variable(s): "
                + ", ".join(missing)
                + ". Set the key in your shell, then run `rpnh doctor`.")
    except SetupCancelled as exc:
        print(str(exc), file=sys.stderr)
        return 130
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    try:
        frontend = _startup_frontend(args)
    except (SetupCancelled, KeyboardInterrupt) as exc:
        print(str(exc) or "Frontend selection cancelled.", file=sys.stderr)
        return 130
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    root = (args.resume or args.session_dir or (
        Path.cwd() / ".rpnh" / "sessions" / (
            "session-" + uuid4().hex[:12])))
    from cpn.rpnh.frontend_onboarding import FrontendSwitch
    while True:
        try:
            from cpn.rpnh.updates import startup
            from cpn.rpnh.update_install import lifecycle_lease
            entry = "dsh-web" if frontend == "dsh" else frontend
            if startup(entry, interactive=(args.prompt is None and sys.stdin.isatty() and sys.stdout.isatty())):
                return 0
            with lifecycle_lease():
                if frontend == "dsh":
                    from cpn.frontend.dsh_launcher import run_dsh_frontend
                    headless_linux = sys.platform.startswith("linux") and not any(
                        os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "WSL_INTEROP"))
                    return run_dsh_frontend(
                        root, execution, resume=args.resume is not None,
                        open_browser=not (args.no_open_browser or headless_linux))
                if frontend == "opencode":
                    from cpn.frontend.opencode_launcher import run_opencode_frontend
                    return run_opencode_frontend(root, execution, resume=args.resume is not None,
                                                 **_native_frontend_options("opencode"))
                if frontend == "codex":
                    from cpn.frontend.codex_app_server import run_codex_frontend
                    return run_codex_frontend(root, execution, resume=args.resume is not None,
                                              **_native_frontend_options("codex"))
                from cpn.rpnh.frontend_launch import resolve_current_launch_spec
                resolve_current_launch_spec("basic")
                return _run_basic_frontend(args, root, execution)
        except FrontendSwitch as switch:
            frontend = switch.frontend
            args.resume = root
            args.prompt = None
        except (SetupCancelled, KeyboardInterrupt) as exc:
            print(
                f"\n[RPNH interrupted; session files retained at {root}]",
                file=sys.stderr)
            return 130
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ("main",)

