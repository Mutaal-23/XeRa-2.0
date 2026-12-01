"""Delegate a coding task to the local OpenCode CLI.

OpenCode is a full agent: given a prompt in a directory it reads files, edits
them and runs commands. Hera never builds a shell string here; the argv is
exact, the model and agent come from an allowlist, the working directory must
sit inside an allowed root, and every invocation is approval-gated and audited
like any other XeRa tool (D-073).

The owner's own OpenCode session is untouched: ``opencode run`` creates a
separate session, which the owner can still see and continue in their client.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "opencode.yaml"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_MODEL = "opencode-go/deepseek-v4.1-flash"
DEFAULT_TIMEOUT = 300
MAX_TIMEOUT = 900
MAX_OUTPUT = 8000
MAX_PROMPT = 4000


class OpencodeError(RuntimeError):
    """OpenCode is missing, misconfigured, or the run failed."""


@dataclass(frozen=True)
class OpencodeConfig:
    command: str = "opencode"
    default_model: str = DEFAULT_MODEL
    allowed_models: tuple[str, ...] = (DEFAULT_MODEL,)
    default_agent: str = "build"
    allowed_agents: tuple[str, ...] = ("build", "plan")
    fallback_models: tuple[str, ...] = ()
    allowed_roots: tuple[Path, ...] = ()
    timeout: int = DEFAULT_TIMEOUT
    max_timeout: int = MAX_TIMEOUT
    max_output: int = MAX_OUTPUT
    max_prompt: int = MAX_PROMPT
    allow_auto: bool = False

    def public(self) -> dict:
        return {
            "configured": shutil.which(self.command) is not None,
            "command": self.command,
            "default_model": self.default_model,
            "allowed_models": list(self.allowed_models),
            "fallback_models": list(self.fallback_models),
            "default_agent": self.default_agent,
            "allowed_agents": list(self.allowed_agents),
            "allowed_roots": [str(root) for root in self.roots()],
            "timeout_seconds": self.timeout,
            "allow_auto": self.allow_auto,
        }

    def roots(self) -> tuple[Path, ...]:
        """Allowed working directories; the XeRa project is always included.

        The project comes first so "work on yourself" needs no absolute path;
        configured roots follow it and stay reachable by name.
        """
        roots: list[Path] = [PROJECT_ROOT]
        roots += [root for root in self.allowed_roots if root != PROJECT_ROOT]
        return tuple(roots)


def _expand(value: object) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return Path(value).expanduser()


def load_config(path: Path | None = None) -> OpencodeConfig:
    """Read ``config/opencode.yaml``; fall back to safe defaults."""
    source = path or CONFIG_PATH
    try:
        raw = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}

    def strings(key: str) -> tuple[str, ...]:
        value = raw.get(key)
        if not isinstance(value, list):
            return ()
        return tuple(item for item in value if isinstance(item, str) and item.strip())

    roots = tuple(root for root in (_expand(item) for item in strings("allowed_roots")) if root)

    def integer(key: str, default: int, low: int, high: int) -> int:
        value = raw.get(key, default)
        if type(value) is not int or not low <= value <= high:
            return default
        return value

    models = strings("allowed_models")
    default_model = raw.get("default_model")
    if not isinstance(default_model, str) or not default_model.strip():
        default_model = models[0] if models else DEFAULT_MODEL
    if not models:
        models = (default_model,)

    agents = strings("allowed_agents")
    default_agent = raw.get("default_agent")
    if not isinstance(default_agent, str) or not default_agent.strip():
        default_agent = agents[0] if agents else "build"
    if not agents:
        agents = (default_agent,)

    fallbacks = tuple(m for m in strings("fallback_models") if m in models)
    command = raw.get("command")
    return OpencodeConfig(
        command=command if isinstance(command, str) and command.strip() else "opencode",
        default_model=default_model.strip(),
        allowed_models=models,
        default_agent=default_agent.strip(),
        allowed_agents=agents,
        fallback_models=fallbacks,
        allowed_roots=roots,
        timeout=integer("timeout_seconds", DEFAULT_TIMEOUT, 30, MAX_TIMEOUT),
        max_timeout=integer("max_timeout_seconds", MAX_TIMEOUT, 30, MAX_TIMEOUT),
        max_output=integer("max_output_chars", MAX_OUTPUT, 500, 40_000),
        max_prompt=integer("max_prompt_chars", MAX_PROMPT, 200, 20_000),
        allow_auto=raw.get("allow_auto") is True,
    )


def resolve_directory(config: OpencodeConfig, raw: object) -> Path:
    """A working directory inside an allowed root, or an error."""
    roots = [root.resolve() for root in config.roots()]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return roots[0]
    if not isinstance(raw, str):
        raise OpencodeError("directory must be a path string")
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        options = [candidate]
    else:
        # A relative path such as "server/hera" is looked up inside every
        # allowed root, so the model does not need the absolute project path.
        options = [root / candidate for root in roots]
    for option in options:
        try:
            resolved = option.resolve()
        except OSError:
            continue
        if not any(_inside(resolved, root) for root in roots):
            continue
        if resolved.is_dir():
            return resolved
    if any(_inside(option.resolve(), root) for option in options for root in roots):
        raise OpencodeError("directory does not exist")
    raise OpencodeError("directory is outside the allowed roots")


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def resolve_model(config: OpencodeConfig, raw: object) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return config.default_model
    if not isinstance(raw, str):
        raise OpencodeError("model must be a string")
    # A variant suffix ("...#low") names the same allowlisted model.
    model = raw.strip().split("#", 1)[0]
    allowed = {item.lower(): item for item in config.allowed_models}
    if model.lower() not in allowed:
        raise OpencodeError("model is not in the allowed list (" + ", ".join(sorted(allowed)) + ")")
    return allowed[model.lower()]


_AGENT_ALIASES = {"general": "build", "primary": "build", "default": "build"}


def resolve_agent(config: OpencodeConfig, raw: object) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return config.default_agent
    if not isinstance(raw, str):
        raise OpencodeError("agent must be a string")
    agent = raw.strip().lower()
    agent = _AGENT_ALIASES.get(agent, agent)
    allowed = {item.lower(): item for item in config.allowed_agents}
    if agent not in allowed:
        raise OpencodeError("agent is not in the allowed list (" + ", ".join(sorted(allowed)) + ")")
    return allowed[agent]


def _child_env(cwd: Path) -> dict[str, str]:
    """Inherit the owner's environment without the service's own secrets.

    ``PWD`` must be rewritten: subprocess does not update it, and OpenCode
    resolves relative file paths from ``PWD`` rather than from ``getcwd()``.
    """
    env = {
        key: value for key, value in os.environ.items() if not key.startswith(("HERA_", "XERA_"))
    }
    env["PWD"] = str(cwd)
    env.setdefault("NO_COLOR", "1")
    return env


def _parse_events(stdout: str, limit: int) -> dict:
    """Collect the final text, tool calls and cost from ``--format json``."""
    texts: list[str] = []
    tools: list[dict] = []
    session: str | None = None
    cost = 0.0
    tokens_in = 0
    tokens_out = 0
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        session = event.get("sessionID") or session
        part = event.get("part")
        if not isinstance(part, dict):
            continue
        kind = part.get("type")
        if kind == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
        elif kind == "tool" and isinstance(part.get("tool"), str):
            state = part.get("state") if isinstance(part.get("state"), dict) else {}
            tools.append(
                {
                    "tool": part["tool"],
                    "status": str(state.get("status", "")),
                    "title": str(state.get("title", ""))[:120],
                }
            )
        elif kind == "step-finish":
            value = part.get("cost")
            if isinstance(value, (int, float)):
                cost += float(value)
            usage = part.get("tokens")
            if isinstance(usage, dict):
                tokens_in += int(usage.get("input", 0) or 0)
                tokens_out += int(usage.get("output", 0) or 0)
    text = "\n\n".join(part for part in texts if part.strip()).strip()
    return {
        "text": text[:limit],
        "truncated": len(text) > limit,
        "tools": tools[-20:],
        "session": session,
        "cost_usd": round(cost, 6),
        "tokens": {"input": tokens_in, "output": tokens_out},
    }


def run(
    prompt: str,
    *,
    directory: object = None,
    model: object = None,
    agent: object = None,
    session: object = None,
    timeout: object = None,
    auto: object = False,
    config: OpencodeConfig | None = None,
) -> dict:
    """Run one OpenCode turn and return its answer, tools and cost."""
    cfg = config or load_config()
    if shutil.which(cfg.command) is None:
        raise OpencodeError("opencode is not installed")
    if not isinstance(prompt, str) or not prompt.strip():
        raise OpencodeError("prompt is required")
    prompt = prompt.strip()
    if len(prompt) > cfg.max_prompt:
        raise OpencodeError(f"prompt is longer than {cfg.max_prompt} characters")
    cwd = resolve_directory(cfg, directory)
    chosen_model = resolve_model(cfg, model)
    chosen_agent = resolve_agent(cfg, agent)
    if session is not None and not isinstance(session, str):
        raise OpencodeError("session must be a session id string")
    if session is not None and len(session) > 100:
        raise OpencodeError("session id is too long")
    if auto and not cfg.allow_auto:
        raise OpencodeError("auto-approval is disabled in config/opencode.yaml")
    limit = cfg.timeout
    if timeout is not None:
        if type(timeout) is not int or not 30 <= timeout <= cfg.max_timeout:
            raise OpencodeError(f"timeout must be an integer 30..{cfg.max_timeout}")
        limit = timeout

    candidates = [chosen_model] + [m for m in cfg.fallback_models if m != chosen_model]
    result: dict | None = None
    for index, candidate in enumerate(candidates):
        result = _run_once(cfg, cwd, candidate, chosen_agent, session, auto, limit, prompt)
        if "error" not in result or not _model_error(result["error"]):
            if index and result.get("text"):
                result["fallback_from"] = chosen_model
            return result
    assert result is not None
    return result


def _terminate(process: subprocess.Popen[str]) -> None:
    """Ask the whole process group to stop, then insist."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except OSError:
            process.kill()
        try:
            process.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue


# Conditions that mean "this model cannot serve the request", where trying the
# next model down the chain is the right move. A genuine task failure is not
# retried.
_MODEL_ERRORS = (
    "unavailable", "trains on request data", "region", "not supported",
    "no access", "forbidden", "payment", "quota", "rate limit",
    "did not finish",
)


def _model_error(message: str) -> bool:
    low = message.lower()
    return any(marker in low for marker in _MODEL_ERRORS)


def _run_once(
    cfg: OpencodeConfig,
    cwd: Path,
    chosen_model: str,
    chosen_agent: str,
    session: object,
    auto: object,
    limit: int,
    prompt: str,
) -> dict:
    argv = [
        cfg.command,
        "run",
        # A private server per call: the shared background service resolves
        # file paths against *its* working directory, which silently writes
        # into the wrong project. Standalone makes ``cwd`` authoritative.
        "--standalone",
        "--format",
        "json",
        "--model",
        chosen_model,
    ]
    argv += ["--agent", chosen_agent]
    if session:
        argv += ["--session", session]
    if auto:
        argv.append("--auto")
    argv += ["--", prompt]

    started = time.monotonic()
    process = subprocess.Popen(
        argv,
        cwd=str(cwd),
        env=_child_env(cwd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=limit)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
        _terminate(process)
        stdout, stderr = process.communicate()
    elapsed = round(time.monotonic() - started, 2)

    parsed = _parse_events(stdout or "", cfg.max_output)
    result = {
        "directory": str(cwd),
        "model": chosen_model,
        "agent": chosen_agent,
        "duration_s": elapsed,
        **parsed,
    }
    if timed_out:
        return {
            "error": f"opencode did not finish within {limit}s",
            **result,
        }
    if process.returncode != 0:
        tail = (stderr or "").strip()[-800:]
        return {
            "error": f"opencode exited with {process.returncode}" + (f": {tail}" if tail else ""),
            **result,
        }
    return result


def available() -> bool:
    """Cheap check used on the hot path; no subprocess is started."""
    return shutil.which(load_config().command) is not None


def status(config: OpencodeConfig | None = None) -> dict:
    """Read-only capability report for the owner and the model."""
    cfg = config or load_config()
    binary = shutil.which(cfg.command)
    version = None
    if binary is not None:
        try:
            version = subprocess.run(
                [binary, "--version"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            ).stdout.strip()[:40]
        except (OSError, subprocess.SubprocessError):
            version = None
    return {**cfg.public(), "path": binary, "version": version}
