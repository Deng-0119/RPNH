"""An explicitly selected Basic role; grants no new runtime capabilities."""
from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib

from .agent_tasks import AgentStage

MAX_SELECTED_SKILL_BYTES = 16_384


@dataclass(frozen=True, slots=True)
class IndependentAgentProfile:
    name: str
    stage: AgentStage
    managed_tools: tuple[str, ...]
    skill_text: str | None = field(default=None, repr=False)

    @classmethod
    def load(cls, path: Path, *, expected_name: str | None = None):
        with path.open("rb") as stream:
            doc = tomllib.load(stream)
        required = {"name", "instruction", "managed_tools"}
        if set(doc) not in (required, required | {"skill_directory"}):
            raise ValueError("profile needs name, instruction and managed_tools; Skill directory is opt-in")
        name, tools = doc["name"], doc["managed_tools"]
        if not isinstance(name, str) or re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", name) is None:
            raise ValueError("profile name must be a lowercase identifier")
        if expected_name is not None and name != expected_name:
            raise ValueError("Agent name does not match selected profile")
        if (not isinstance(tools, list) or any(not isinstance(t, str) or not t for t in tools)
                or len(tools) != len(set(tools))):
            raise ValueError("managed_tools must list distinct names selected by this HOST")
        stage = AgentStage("worker", doc["instruction"])
        skill_text = None
        if "skill_directory" in doc:
            from .skill_materials import SkillMaterialError, prepare_directory_member_inputs
            raw = doc["skill_directory"]
            if not isinstance(raw, str) or not raw:
                raise ValueError("skill_directory must name one explicit Skill directory")
            directory = Path(raw)
            if not directory.is_absolute():
                directory = path.absolute().parent / directory
            # Do not resolve away symlink components before the original
            # descriptor-relative no-follow file selection.
            try:
                selected, _inputs = prepare_directory_member_inputs(
                    directory, {"SKILL.md": "skill"}, max_bytes=MAX_SELECTED_SKILL_BYTES)
            except (OSError, SkillMaterialError, ValueError) as exc:
                raise ValueError("explicit SKILL.md selection is unreadable or invalid") from exc
            skill_text = selected.text
        return cls(name, stage, tuple(tools), skill_text)

    def narrow_settings(self, settings):
        narrowed = dict(settings)
        bindings = narrowed.get("managed_bindings", {})
        if (set(bindings) - {"worker"}
                or any(narrowed.get(key) is not None for key in
                       ("managed_accounts", "managed_account_provider", "tool_program_policy"))):
            raise ValueError("agent profiles require an ordinary single-worker HOST selection")
        worker = bindings.get("worker", {})
        allowed = worker.get("tools", {})
        if any(name not in allowed for name in self.managed_tools):
            raise ValueError("agent profile requested a managed tool not selected by this HOST")
        if self.managed_tools:
            narrowed["managed_bindings"] = {"worker": {
                **worker, "tools": {name: allowed[name] for name in self.managed_tools}}}
        else:
            narrowed.pop("managed_bindings", None)
            narrowed.pop("managed_tool_policy", None)
        return narrowed
