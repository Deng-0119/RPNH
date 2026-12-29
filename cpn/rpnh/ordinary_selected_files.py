"""Explicit Basic local text selection, not a file catalogue or authority source."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import shlex


# The existing controller recovery path reads at most this many spec bytes.
# The source aggregate is a separate bound; serialization is checked separately.
SELECTED_TEXT_BYTE_LIMIT = 16 * 1024 * 1024
_USAGE = "usage: /agent-files --root ABS_ROOT --file RELATIVE_TEXT_FILE [--file RELATIVE_TEXT_FILE] -- PROMPT"


@dataclass(frozen=True, slots=True)
class SelectedLocalTextInput:
    label: str
    text: str = field(repr=False)

    def __post_init__(self) -> None:
        from .skill_materials import relative_member
        relative_member(self.label)
        if type(self.text) is not str:
            raise TypeError("selected local material must be actual text")


def _split_header_prompt(value: str) -> tuple[list[str], str]:
    """Only a raw standalone unquoted -- ends the header; the prompt is opaque."""
    quote = None
    escaped = False
    token_start = None
    whitespace = " \t\r\n"
    for i, char in enumerate(value):
        if escaped:
            escaped = False
            continue
        if quote is not None:
            if char == quote:
                quote = None
            elif quote == '"' and char == "\\":
                escaped = True
            continue
        if char in whitespace:
            if token_start is not None and value[token_start:i] == "--":
                return shlex.split(value[:token_start]), value[i:].strip()
            token_start = None
            continue
        if token_start is None:
            token_start = i
        if char == "'":
            quote = char
        elif char == '"':
            quote = char
        elif char == "\\":
            escaped = True
    raise ValueError(_USAGE)


def parse_selected_text_command(value: str) -> tuple[Path, tuple[str, ...], str]:
    """Parse only the new command's tail. No paths are opened here."""
    header, prompt = _split_header_prompt(value)
    if (not prompt or len(header) < 4 or len(header) % 2
            or header[0] != "--root"
            or any(flag != "--file" for flag in header[2::2])):
        raise ValueError(_USAGE)
    root = Path(header[1])
    names = tuple(header[3::2])
    from .skill_materials import relative_member
    for name in names:
        relative_member(name)
    if len(set(names)) != len(names):
        raise ValueError("select each exact relative text file once")
    return root, names, prompt


def read_selected_local_texts(root: Path, names: tuple[str, ...]) -> tuple[SelectedLocalTextInput, ...]:
    """Snapshot the actual returned bytes; never read a path on resume."""
    from .skill_materials import relative_member, _selected_directory_reader
    if type(names) is not tuple or not names or len(set(names)) != len(names):
        raise ValueError("select each exact relative text file once")
    for name in names:
        relative_member(name)
    with _selected_directory_reader(root, SELECTED_TEXT_BYTE_LIMIT, kind="local text") as read:
        result = []
        for name in names:
            raw = read(name)
            try:
                value = raw.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError("selected local text is not strict UTF-8") from None
            result.append(SelectedLocalTextInput(name, value))
        return tuple(result)
