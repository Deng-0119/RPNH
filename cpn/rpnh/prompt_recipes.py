"""Explicit user-selected ordinary task text recipes; no execution or discovery."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import shlex
from string import Template
from typing import Sequence

SCHEMA = "rpnh/ordinary_prompt_recipes/v1"
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_MISSING = object()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate catalog field: {key!r}")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError("catalog does not admit non-finite JSON numbers")


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str
    default: str | object = _MISSING


@dataclass(frozen=True, slots=True)
class Recipe:
    id: str
    description: str
    parameters: tuple[Parameter, ...]
    template: str

    def summary(self):
        return {"id": self.id, "description": self.description,
                "parameters": [
                    {"name": p.name, "has_default": p.default is not _MISSING}
                    for p in self.parameters]}

    def preview(self, assignments: Sequence[str]) -> dict[str, object]:
        values: dict[str, str] = {}
        names = {p.name for p in self.parameters}
        for assignment in assignments:
            name, separator, value = assignment.partition("=")
            if not separator or name not in names:
                raise ValueError(f"unknown or invalid recipe argument name: {name!r}")
            if name in values:
                raise ValueError(f"duplicate recipe argument: {name!r}")
            values[name] = value
        for parameter in self.parameters:
            if parameter.name not in values:
                if parameter.default is _MISSING:
                    raise ValueError(f"missing recipe argument: {parameter.name!r}")
                values[parameter.name] = parameter.default
        # Strict, single named replacement: a parameter's value is not a
        # template, shell command, file selection or second evaluation.
        text = Template(self.template).substitute(values)
        if not text.strip():
            raise ValueError("expanded ordinary user text must be nonempty")
        return {"id": self.id, "user_text": text, "not_sent": True,
                "parameter_names": [p.name for p in self.parameters]}


def _recipe(document) -> Recipe:
    if (type(document) is not dict
            or set(document) != {"id", "description", "parameters", "template"}
            or type(document["id"]) is not str or not document["id"].strip()
            or type(document["description"]) is not str
            or type(document["parameters"]) is not list
            or type(document["template"]) is not str):
        raise ValueError("recipe requires id, description, parameters and template")
    names: set[str] = set()
    parameters: list[Parameter] = []
    for item in document["parameters"]:
        if (type(item) is not dict or set(item) not in ({"name"}, {"name", "default"})
                or type(item["name"]) is not str
                or _NAME.fullmatch(item["name"]) is None
                or ("default" in item and type(item["default"]) is not str)):
            raise ValueError("recipe parameter requires a named identifier and optional string default")
        name = item["name"]
        if name in names:
            raise ValueError(f"duplicate recipe parameter: {name!r}")
        names.add(name)
        parameters.append(Parameter(name, item.get("default", _MISSING)))
    template = Template(document["template"])
    if not template.is_valid():
        raise ValueError("invalid named recipe template")
    if set(template.get_identifiers()) != names:
        raise ValueError("recipe parameter definitions and template identifiers differ")
    return Recipe(document["id"], document["description"], tuple(parameters),
                  document["template"])


def load_catalog(path: Path) -> dict[str, Recipe]:
    """Read just the explicitly selected data file; no search or side effect."""
    document = json.loads(path.read_text(encoding="utf-8"),
                          object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant)
    if (type(document) is not dict or set(document) != {"schema", "recipes"}
            or document["schema"] != SCHEMA or type(document["recipes"]) is not list):
        raise ValueError(f"catalog requires schema {SCHEMA} and a recipes list")
    result: dict[str, Recipe] = {}
    for item in document["recipes"]:
        recipe = _recipe(item)
        if recipe.id in result:
            raise ValueError(f"duplicate recipe id: {recipe.id!r}")
        result[recipe.id] = recipe
    return result


def catalog_summary(path: Path) -> list[dict[str, object]]:
    return [recipe.summary() for recipe in load_catalog(path).values()]


def render_recipe(path: Path, recipe_id: str, assignments: Sequence[str]) -> dict[str, object]:
    recipes = load_catalog(path)
    try:
        recipe = recipes[recipe_id]
    except KeyError:
        raise ValueError(f"unknown recipe id: {recipe_id!r}") from None
    return recipe.preview(assignments)


def preview_arguments(line: str) -> tuple[str, list[str]]:
    words = shlex.split(line)
    if not words or len(words[1:]) % 2:
        raise ValueError("usage: /prompt preview ID [--arg NAME=VALUE ...]")
    assignments = []
    for option, assignment in zip(words[1::2], words[2::2]):
        if option != "--arg":
            raise ValueError("usage: /prompt preview ID [--arg NAME=VALUE ...]")
        assignments.append(assignment)
    return words[0], assignments


def display_catalog(rows: Sequence[dict[str, object]]) -> str:
    from cpn.rpnh.basic_terminal import terminal_text
    lines = ["Ordinary user prompt recipes (data only, not sent):"]
    for row in rows:
        lines.append(f"  {terminal_text(row['id'])}: {terminal_text(row['description'])}")
        parameters = ", ".join(
            terminal_text(p["name"]) + (" (default)" if p["has_default"] else " (required)")
            for p in row["parameters"])
        lines.append(f"    parameters: {parameters or '(none)'}")
    return "\n".join(lines)


class PendingRecipe:
    """Only the current displayed ordinary text, not a draft store or sender."""
    def __init__(self, path: Path):
        self.path = path.absolute()
        self._pending: str | None = None

    def list(self) -> None:
        print(display_catalog(catalog_summary(self.path)), flush=True)

    def preview(self, arguments: str) -> None:
        # Even invalid syntax, read, rendering and display errors invalidate
        # the previous candidate. Set pending only after successful display.
        self._pending = None
        recipe_id, assignments = preview_arguments(arguments)
        result = render_recipe(self.path, recipe_id, assignments)
        text = result["user_text"]
        from cpn.rpnh.basic_terminal import terminal_text
        print("[Ordinary recipe preview: "
              + terminal_text(recipe_id) + "; target main; not sent]\n"
              + terminal_text(text, multiline=True)
              + "\n[End preview. Terminal controls are escaped for display. "
                "Use /prompt send to send this text once or /prompt cancel.]",
              flush=True)
        self._pending = text

    def cancel(self) -> None:
        self._pending = None

    def take(self) -> str:
        text = self._pending
        self._pending = None
        if text is None:
            raise ValueError("no successfully displayed recipe preview; use /prompt preview")
        return text
