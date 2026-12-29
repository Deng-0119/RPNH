"""Lightweight installed entry for offline help; all other modes use the full CLI."""
from __future__ import annotations

import sys


def run_guarded(arguments, command):
    from cpn.update_context import reject_candidate_runtime
    try:
        reject_candidate_runtime()
        return command(arguments)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        print(f"rpnh: error: {exc}", file=sys.stderr)
        return 2


def offline_help(arguments):
    from cpn.rpnh.help_catalog import help_command
    return help_command(arguments[1:])


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "help":
        return run_guarded(arguments, offline_help)
    if arguments and arguments[0] == "sessions":
        from cpn.rpnh_sessions import entry
        return run_guarded(arguments[1:], entry)
    if arguments and arguments[0] == "exec":
        from cpn.rpnh_exec import entry
        return entry(arguments[1:])
    if arguments and arguments[0] == "drafts":
        from cpn.rpnh_drafts import cli
        return run_guarded(arguments[1:], cli)
    if arguments and arguments[0] == "context":
        from cpn.rpnh_context import main as context_main
        return run_guarded(arguments[1:], context_main)
    from cpn.rpnh_cli import main as full_main
    return full_main(arguments)
