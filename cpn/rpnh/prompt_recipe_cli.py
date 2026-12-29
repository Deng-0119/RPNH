"""Pure, explicit catalog list/preview command for ordinary user task text."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .prompt_recipes import catalog_summary, display_catalog, render_recipe


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="rpnh prompts", description="Read a user-selected prompt recipe catalog; never send")
    parser.add_argument("--catalog", required=True, type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    list_parser = actions.add_parser("list", help="list the selected catalog and parameter names")
    list_parser.add_argument("--format", choices=("text", "json"), default="text")
    preview_parser = actions.add_parser("preview", help="render ordinary user text without submitting")
    preview_parser.add_argument("id")
    preview_parser.add_argument("--arg", action="append", default=[], metavar="NAME=VALUE")
    preview_parser.add_argument("--format", choices=("text", "json"), default="text")
    options = parser.parse_args(argv)
    try:
        if options.action == "list":
            result = catalog_summary(options.catalog)
            if options.format == "json":
                print(json.dumps({"recipes": result, "not_sent": True}, ensure_ascii=False), flush=True)
            else:
                print(display_catalog(result), flush=True)
        else:
            result = render_recipe(options.catalog, options.id, options.arg)
            if options.format == "json":
                print(json.dumps(result, ensure_ascii=False), flush=True)
            elif sys.stdout.isatty():
                from .basic_terminal import terminal_text
                print(terminal_text(result["user_text"], multiline=True), flush=True)
            else:
                # Explicit nonterminal text output is data, exact with no
                # appended newline. This command never calls a sender.
                sys.stdout.write(result["user_text"])
                sys.stdout.flush()
        return 0
    except KeyboardInterrupt:
        print("recipe observation interrupted; nothing was sent", file=sys.stderr)
        return 130
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        from .basic_terminal import terminal_text
        print(f"rpnh prompts: error: {terminal_text(exc)}", file=sys.stderr)
        return 2
