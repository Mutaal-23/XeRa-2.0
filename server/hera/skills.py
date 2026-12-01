"""Owner-defined local skills: exact argv, bounded timeout, approval-gated.

A skill is a row in ``config/skills.yaml``. It names an exact argv list and a
working directory; the runtime never builds a shell string and never accepts a
command from the model. ``skill.run`` shows the gate whether a particular skill
is safe enough to skip approval, but the gate itself still binds the arguments
and writes the audit trail (D-014 / D-029).

This module is deliberately small: load, validate, build argv, execute. It does
not download skills, call an MCP server, or sandbox beyond the declared argv.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "skills.yaml"

PERMISSIONS = ("read", "change", "network", "execute")
ARG_TYPES = ("string", "integer", "number", "boolean")

_SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
_SAFE_ARG = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,40}$")
_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 600
MAX_OUTPUT = 4000


class SkillError(RuntimeError):
    """A skill is invalid, disabled or cannot be run."""


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    description: str
    permissions: frozenset[str]
    requires_approval: bool
    command: tuple[str, ...]
    cwd: Path
    timeout: int
    args: dict = field(default_factory=dict)
    required_args: frozenset[str] = frozenset()
    enabled: bool = True

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "permissions": sorted(self.permissions),
            "requires_approval": self.requires_approval,
            "enabled": self.enabled,
            "command": list(self.command),
            "cwd": str(self.cwd),
            "cwd_available": self.cwd.is_dir(),
            "timeout": self.timeout,
            "args": self.args,
        }


def _check_type(expected: str, value: object) -> bool:
    checks = {
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: type(v) is int,
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
    }
    return checks[expected](value)


def _parse_args(raw: object) -> dict | None:
    """Return a validated argument schema, or None when the row is invalid."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        return None
    spec: dict = {}
    for name, entry in raw.items():
        if not isinstance(name, str) or not _SAFE_ARG.fullmatch(name):
            return None
        if not isinstance(entry, dict):
            return None
        arg_type = entry.get("type", "string")
        if arg_type not in ARG_TYPES:
            return None
        required = entry.get("required", False)
        if not isinstance(required, bool):
            return None
        spec[name] = {"type": arg_type, "required": required}
        if "description" in entry:
            spec[name]["description"] = str(entry["description"])[:200]
    return spec


def _requires_approval(permissions: frozenset[str], row: dict) -> bool | None:
    """Resolve the approval flag; None means the row is invalid.

    Approval is the default. An owner may opt out only by marking a skill
    ``safe: true`` and keeping permissions read/execute only. An explicit
    ``approval: true`` always wins.
    """
    safe = row.get("safe", False)
    approval = row.get("approval", None)
    if not isinstance(safe, bool):
        return None
    if approval is not None and not isinstance(approval, bool):
        return None
    if not safe:
        return True
    if approval is True:
        return True
    return bool(permissions & {"change", "network"})


def _parse_row(row: object) -> Skill | None:
    if not isinstance(row, dict):
        return None

    skill_id = str(row.get("id", ""))
    name = str(row.get("name", "")).strip()
    if not _SAFE_ID.fullmatch(skill_id) or not name:
        return None

    raw_command = row.get("command")
    if not isinstance(raw_command, list) or not raw_command:
        return None
    if not all(isinstance(token, str) and token and "\x00" not in token for token in raw_command):
        return None
    command = tuple(raw_command)

    raw_permissions = row.get("permissions", ["execute"])
    if not isinstance(raw_permissions, list) or not raw_permissions:
        return None
    permissions = frozenset(str(p) for p in raw_permissions)
    if not permissions <= set(PERMISSIONS):
        return None

    requires_approval = _requires_approval(permissions, row)
    if requires_approval is None:
        return None

    timeout = row.get("timeout", DEFAULT_TIMEOUT)
    if type(timeout) is not int or not (1 <= timeout <= MAX_TIMEOUT):
        return None

    enabled = row.get("enabled", True)
    if not isinstance(enabled, bool):
        return None

    args_spec = _parse_args(row.get("args"))
    if args_spec is None:
        return None

    placeholders: set[str] = set()
    for token in command:
        placeholders.update(_PLACEHOLDER.findall(token))
    if not placeholders <= set(args_spec):
        return None

    raw_cwd = row.get("cwd", "~")
    if raw_cwd is None:
        raw_cwd = "~"
    cwd = Path(str(raw_cwd)).expanduser().resolve()

    return Skill(
        id=skill_id,
        name=name[:80],
        description=str(row.get("description", "")).strip()[:400],
        permissions=permissions,
        requires_approval=requires_approval,
        command=command,
        cwd=cwd,
        timeout=timeout,
        args=args_spec,
        required_args=frozenset(placeholders),
        enabled=enabled,
    )


def list_skills() -> list[Skill]:
    """Load and validate every skill. Invalid rows are skipped, never guessed."""
    try:
        data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return []
    rows = data.get("skills", []) if isinstance(data, dict) else []
    if not isinstance(rows, list):
        return []
    skills: list[Skill] = []
    seen: set[str] = set()
    for row in rows:
        skill = _parse_row(row)
        if skill is None or skill.id in seen:
            continue
        seen.add(skill.id)
        skills.append(skill)
    return skills


def get_skill(skill_id: str) -> Skill:
    for skill in list_skills():
        if skill.id == skill_id:
            return skill
    raise SkillError(f"unknown skill: {skill_id}")


def validate_skill_args(skill: Skill, values: object) -> str | None:
    """Validate caller-supplied arguments against the skill's schema."""
    if values is None:
        values = {}
    if not isinstance(values, dict):
        return "skill args must be an object"
    unknown = set(values) - set(skill.args)
    if unknown:
        return "unknown skill argument(s): " + ", ".join(sorted(unknown))
    for name, spec in skill.args.items():
        if name not in values:
            if name in skill.required_args or spec.get("required"):
                return f"missing required argument: {name}"
            continue
        value = values[name]
        if not _check_type(spec["type"], value):
            return f"argument {name} must be {spec['type']}"
        if isinstance(value, str) and "\x00" in value:
            return f"argument {name} must not contain NUL"
    return None


def _render(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, str)):
        return str(value)
    raise SkillError("skill argument must be a string, number or boolean")


def build_argv(skill: Skill, values: dict) -> list[str]:
    """Substitute declared arguments into the exact argv. No shell is involved."""
    def substitute(token: str) -> str:
        return _PLACEHOLDER.sub(lambda m: _render(values[m.group(1)]), token)

    try:
        return [substitute(token) for token in skill.command]
    except KeyError as exc:
        raise SkillError(f"missing skill argument: {exc.args[0]}") from None


async def _execute(
    argv: list[str],
    cwd: str,
    timeout: int,
    runner=None,
) -> dict:
    if runner is not None:
        return await runner(tuple(argv), cwd, timeout)

    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        stdout, stderr = await proc.communicate()
        return {
            "exit_code": None,
            "timed_out": True,
            "stdout": stdout.decode("utf-8", errors="replace")[-MAX_OUTPUT:],
            "stderr": stderr.decode("utf-8", errors="replace")[-MAX_OUTPUT:],
        }
    return {
        "exit_code": proc.returncode,
        "timed_out": False,
        "stdout": stdout.decode("utf-8", errors="replace")[-MAX_OUTPUT:],
        "stderr": stderr.decode("utf-8", errors="replace")[-MAX_OUTPUT:],
    }


async def run_skill(
    skill_id: str,
    values: dict | None = None,
    *,
    runner=None,
) -> dict:
    """Run one enabled, validated skill with its exact argv and bounded timeout."""
    skill = get_skill(skill_id)
    if not skill.enabled:
        raise SkillError(f"skill is disabled: {skill_id}")
    values = {} if values is None else values
    error = validate_skill_args(skill, values)
    if error:
        raise SkillError(error)
    if not skill.cwd.is_dir():
        raise SkillError(f"skill directory is unavailable: {skill_id}")

    argv = build_argv(skill, values)
    result = await _execute(argv, str(skill.cwd), skill.timeout, runner)

    if result["timed_out"]:
        text = f"Skill '{skill.name}' timed out after {skill.timeout}s."
    elif result["exit_code"] == 0:
        text = f"Skill '{skill.name}' finished."
    else:
        text = f"Skill '{skill.name}' exited with code {result['exit_code']}."

    return {
        "skill": skill.id,
        "exit_code": result["exit_code"],
        "timed_out": result["timed_out"],
        "stdout": result["stdout"],
        "stderr": result["stderr"],
        "text": text,
    }
