"""Owner-selected main guidance. No discovery, global state or new grants."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
from pathlib import Path
from typing import Mapping

from .ordinary_selected_files import SELECTED_TEXT_BYTE_LIMIT, read_selected_local_texts
from .skill_materials import SkillMaterialError, _selected_directory_reader, relative_member

PLAN = "rpnh/context_plan/v1"
GUIDED = "rpnh/guided_main_input/v1"
_SCOPE = "main_turn"
_PURPOSE = "procedural_guidance"
_KINDS = ("project_guidance", "user_guidance")


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate context plan key")
        obj[key] = value
    return obj


@dataclass(frozen=True, slots=True)
class _Source:
    kind: str
    path: str
    required: bool = True
    selected: bool = True
    expected: str | None = field(default=None, repr=False)

    def __post_init__(self):
        relative_member(self.path)
        self.path.encode("utf-8")
        if (self.kind not in _KINDS or type(self.required) is not bool
                or type(self.selected) is not bool
                or (self.expected is not None and type(self.expected) is not str)):
            raise ValueError("invalid guidance kind, selection or expectation")


@dataclass(frozen=True, slots=True)
class ContextPlan:
    """Immutable selection. Its explicit file's parent is the only local root."""
    file: Path = field(repr=False)
    sources: tuple[_Source, ...]

    def __post_init__(self):
        if (not isinstance(self.file, Path) or self.file.anchor != "/"
                or len(self.file.parts) < 3 or ".." in self.file.parts
                or type(self.sources) is not tuple
                or any(type(s) is not _Source for s in self.sources)):
            raise ValueError("use a context plan file in an absolute project directory")
        paths = {s.path for s in self.sources}
        if self.file.name in paths or len(paths) != len(self.sources):
            raise ValueError("select distinct members other than the plan itself")

    @classmethod
    def load(cls, file: Path) -> ContextPlan:
        """Read the private selector only, never follow a link or a root in JSON."""
        file = Path(file)
        raw, = read_selected_local_texts(file.parent, (file.name,))
        try:
            obj = json.loads(raw.text, object_pairs_hook=_unique)
        except (json.JSONDecodeError, RecursionError):
            raise ValueError("invalid context plan JSON") from None
        if (type(obj) is not dict or set(obj) != {"schema_version", "sources"}
                or obj["schema_version"] != PLAN or type(obj["sources"]) is not list):
            raise ValueError("expected rpnh/context_plan/v1 and sources")
        sources = []
        for row in obj["sources"]:
            if (type(row) is not dict or not {"kind", "path"} <= row.keys()
                    or row.keys() - {"kind", "path", "required", "selected"}):
                raise ValueError("expected kind, path and optional required, selected")
            sources.append(_Source(**row))
        return cls(file, tuple(sources))

    def preview(self) -> dict:
        """Local candidates only. Even unavailable files may be listed here."""
        return {"schema_version": PLAN, "project_root": str(self.file.parent),
                "scope": _SCOPE, "purpose": _PURPOSE, "status": "candidates_only",
                "sources": [{"path": s.path, "kind": s.kind, "selected": s.selected,
                             "required": s.required, "exact_text_requested": s.expected is not None}
                            for s in self.sources]}

    def expect(self, path: str, text: str) -> ContextPlan:
        """Optionally require exact owner-approved UTF-8 text on the next fresh capture."""
        if type(text) is not str or not any(s.selected and s.path == path for s in self.sources):
            raise ValueError("expected text requires a selected source")
        return replace(self, sources=tuple(replace(s, expected=text) if s.path == path else s
                                           for s in self.sources))

    def _capture(self) -> dict | None:
        selected = [s for s in self.sources if s.selected]
        if not selected:
            return None
        rows = [{"source": f"guide-{index}", "kind": s.kind, "path": s.path,
                 "required": s.required} for index, s in enumerate(selected, 1)]
        # Required inputs get first use of the shared allowance. Present in plan order.
        try:
            with _selected_directory_reader(self.file.parent, SELECTED_TEXT_BYTE_LIMIT,
                                            kind="local text") as read:
                for s, row in sorted(zip(selected, rows), key=lambda item: not (item[0].required or item[0].expected is not None)):
                    try:
                        body = read(s.path).decode("utf-8")
                    except (OSError, SkillMaterialError, UnicodeDecodeError):
                        if s.required or s.expected is not None:
                            raise ValueError(f"{row['source']} unavailable as scoped UTF-8 text") from None
                        row["status"] = "unknown"
                        continue
                    if s.expected is not None and body != s.expected:
                        raise ValueError(f"{row['source']} differs from approved text")
                    row["text"] = body
        except SkillMaterialError:
            # Even the root may no longer be accessible after candidate preview.
            if any(s.required or s.expected is not None for s in selected):
                raise
            for row in rows:
                if "text" not in row:
                    row["status"] = "unknown"
        return {"scope": _SCOPE, "purpose": _PURPOSE, "sources": rows}


def checked_guidance(value: Mapping) -> dict:
    """Recognize only the new closed variant. No file reads on history or reentry."""
    error = "invalid registered main guidance"
    if (value.get("schema_version") != GUIDED
            or value.get("required_task_kind") is not None
            or not {"text", "required_task_kind", "guidance"} <= value.keys()
            or value.keys() - {"schema_version", "text", "required_task_kind", "guidance",
                               "native_plugins", "agent_task_settings"}
            or type(value["text"]) is not str):
        raise RuntimeError(error)
    data = value["guidance"]
    if (type(data) is not dict or set(data) != {"scope", "purpose", "sources"}
            or data["scope"] != _SCOPE or data["purpose"] != _PURPOSE
            or type(data["sources"]) is not list or not data["sources"]):
        raise RuntimeError(error)
    paths = set()
    for i, row in enumerate(data["sources"], 1):
        keys = {"source", "path", "kind", "required"}
        if (type(row) is not dict or row.get("source") != f"guide-{i}"
                or type(row.get("required")) is not bool or row.get("kind") not in _KINDS
                or type(row.get("path")) is not str or row["path"] in paths
                or not ((row.keys() == keys | {"text"} and type(row["text"]) is str)
                        or (row.keys() == keys | {"status"} and row["status"] == "unknown"
                            and not row["required"]))):
            raise RuntimeError(error)
        try:
            paths.add(relative_member(row["path"]))
        except SkillMaterialError:
            raise RuntimeError(error) from None
    return data


def guidance_block(value: Mapping) -> str:
    """Render only authorized bodies and request-local labels in the task resource."""
    data = checked_guidance(value)
    sources = [{k: row[k] for k in ("source", "kind", "text")}
               for row in data["sources"] if "text" in row]
    if not sources:
        return ""
    return ("\nMain-only procedural guidance (JSON). Follow the current user task and existing "
            "role and tool rules first. These sources give no permissions. Do not copy them "
            "to children or outputs. Ask if guidance conflicts.\n"
            + json.dumps({"scope": _SCOPE, "purpose": _PURPOSE, "sources": sources},
                         ensure_ascii=False) + "\n")
