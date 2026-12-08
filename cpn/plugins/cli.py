"""Native owner-facing plugin entry; no provider profile is needed for pure tools."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from .catalog import load_catalog, read_config
from .runtime import build_plugin_module, plugin_registration, run_plugin


def main(argv=None):
    parser = argparse.ArgumentParser(prog="rpnh plugins")
    config = parser.add_mutually_exclusive_group()
    config.add_argument("--config", type=Path, help="owner-selected plugin JSON (or RPNH_PLUGIN_CONFIG)")
    config.add_argument("--mcp-selection", type=Path, help="explicit owner-selected local MCP JSON")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    inspect = sub.add_parser("inspect", help="inspect installed metadata and explicit selection without loading factories")
    inspect.add_argument("--diagnose-selection", action="store_true",
                         help="compare selection with inert declarations; not execution readiness")
    inspect.add_argument("--wheel", type=Path,
                         help="read inert metadata from this wheel without installing it")
    sub.add_parser("check")
    build = sub.add_parser("build")
    build.add_argument("operation")
    run = sub.add_parser("run")
    run.add_argument("operation")
    run.add_argument("--input", type=Path, required=True, help="schema-valid JSON request file")
    run.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "inspect":
        if args.wheel is not None:
            if args.config is not None or args.mcp_selection is not None or args.diagnose_selection:
                parser.error("--wheel only describes a local wheel; do not combine with selection options")
            from zipfile import BadZipFile
            from .catalog import inspect_plugin_wheel
            try:
                value = inspect_plugin_wheel(args.wheel)
            except BadZipFile:
                parser.error("--wheel must be a readable wheel archive")
            print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        if args.mcp_selection is not None:
            parser.error("--mcp-selection is not supported by inspect; use list or check")
        from .catalog import inspect_plugins
        value = inspect_plugins(read_config(args.config), diagnose_selection=args.diagnose_selection)
        print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if args.mcp_selection is None:
        catalog = load_catalog(read_config(args.config))
    else:
        from .local_mcp_selection import selection_catalog
        catalog = selection_catalog(read_config(args.mcp_selection))

    if args.command == "list":
        value = {**_identity_fields(catalog), "operations": catalog.describe()}
    elif args.command == "check":
        from cpn.rpnh.compiler import compile_module
        registration = plugin_registration(catalog)
        for operation in catalog.describe():
            compile_module(build_plugin_module(catalog, operation["selector"]), registration)
        value = {"valid": True, "operation_count": len(catalog.describe()), **_identity_fields(catalog),
                 "note": "Configuration/compilation only; no provider or plugin operation executed."}
    elif args.command == "build":
        from cpn.rpnh.compiler import compile_module
        module = build_plugin_module(catalog, args.operation)
        compile_module(module, plugin_registration(catalog))
        value = module.to_dict()
    else:
        with args.input.open(encoding="utf-8") as source:
            arguments = json.load(source)
        value = run_plugin(catalog, args.operation, arguments, run_dir=args.run_dir.resolve())
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if args.command != "run" or value["terminal_evidence_ref"] is not None else 1


def _identity_fields(catalog):
    if catalog.versioned:
        return {"catalog_identity": catalog.catalog_identity}
    return {"catalog_digest": catalog.digest}
