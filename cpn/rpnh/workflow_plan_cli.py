"""Offline ordinary workflow graph preview, without Owner or execution."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .workflow_plan import displayed_graph,plan_document,read_plan


def main(argv: list[str]) -> int:
    parser=argparse.ArgumentParser(prog="rpnh workflow",
        description="Preview an explicitly selected original workflow graph without launching")
    commands=parser.add_subparsers(dest="action",required=True)
    preview=commands.add_parser("preview",help="read and display the original typed graph")
    preview.add_argument("file",type=Path)
    preview.add_argument("--format",choices=("json","text"),default="text")
    preview.add_argument("--reuse-selection",type=Path,
                         help="display the explicit selected original TEXT ingress, without reading its body")
    options=parser.parse_args(argv)
    try:
        graph=read_plan(options.file)
        reuse_selection=None
        if options.reuse_selection is not None:
            from .workflow_reuse_ingress import read_selection
            reuse_selection=read_selection(options.reuse_selection,graph)
        if options.format=="json":
            print(json.dumps(plan_document(graph,reuse_selection=reuse_selection),ensure_ascii=False,indent=2),flush=True)
        else:
            print(displayed_graph(graph,reuse_selection=reuse_selection),flush=True)
        return 0
    except KeyboardInterrupt:
        print("workflow graph review interrupted; no graph launch requested",file=sys.stderr)
        return 130
    except (OSError,RuntimeError,TypeError,ValueError) as exc:
        from .basic_terminal import terminal_text
        print(f"rpnh workflow: error: {terminal_text(exc)}",file=sys.stderr)
        return 2
