"""Tools and the permission gate.

Every tool declares its permissions (read/change/network/execute), whether it
needs approval, and whether it is reversible. The gate enforces the declaration
before the tool runs — this is D-014 in code, not convention.

The registry is separate from the built-ins: ``register_builtin`` wires the
real tools, while tests register fakes under their own names.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import platform
import shlex
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from hera.memory import MemoryStore
from hera.settings import settings

PERMISSIONS = ("read", "change", "network", "execute")

# --- Self-modification scope ----------------------------------------------
#
# Hera may read and edit her own project. The scope is the repository itself;
# secrets, databases, build outputs and dependency trees are always denied.

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAX_EDIT_BYTES = 1_000_000
EDITABLE_EXTS = frozenset({
    ".py", ".ts", ".tsx", ".jsx", ".js", ".css", ".md", ".json",
    ".yaml", ".yml", ".toml", ".lua", ".conf", ".desktop", ".sh",
})
DENIED = (
    ".env", "data/", "server/.venv/", "node_modules/", "__pycache__/",
    "app/dist/", "app/src-tauri/target/", "dist/",
)
ALLOWED_COMMANDS = {
    ("git", "status"): ("git", "--no-pager", "status"),
    ("git", "status", "--short"): ("git", "--no-pager", "status", "--short"),
    ("git", "diff", "--stat"): ("git", "--no-pager", "diff", "--stat"),
    ("git", "log", "-5", "--oneline"): ("git", "--no-pager", "log", "-5", "--oneline"),
    ("python", "--version"): ("python", "--version"),
    ("python3", "--version"): ("python3", "--version"),
    ("pytest", "--version"): ("pytest", "--version"),
    ("npm", "--version"): ("npm", "--version"),
    ("node", "--version"): ("node", "--version"),
    ("cargo", "--version"): ("cargo", "--version"),
}


def denied(path: Path) -> bool:
    """True when a path may not be read or edited."""
    try:
        rel = path.resolve().relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        return True
    if rel.name in {".env", ".env.example"} or rel.suffix in {".db", ".sqlite"}:
        return True
    posix = rel.as_posix()
    return any(posix == d.rstrip("/") or posix.startswith(d) for d in DENIED)


def in_scope(path: Path) -> bool:
    """True when a path is inside the project and not denied."""
    try:
        path.resolve().relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        return False
    return not denied(path)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    permissions: frozenset[str]
    requires_approval: bool
    reversible: bool = True
    args_schema: dict = field(default_factory=dict)
    run: Callable[..., Awaitable[dict]] | None = None
    # Per-invocation overrides. ``approval_for`` lets one tool (e.g. skill.run)
    # decide approval from its arguments; ``validator`` runs after the JSON
    # schema check and can reject an unknown or disabled resource before an
    # approval is ever requested.
    approval_for: Callable[[dict], bool] | None = None
    validator: Callable[[dict], str | None] | None = None

    def public(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "permissions": sorted(self.permissions),
            "requires_approval": self.requires_approval,
            "reversible": self.reversible,
            "enabled": tool_enabled(self.name),
        }


_REGISTRY: dict[str, Tool] = {}
_DISABLED: set[str] = set()


def register(tool: Tool) -> None:
    _REGISTRY[tool.name] = tool


def tool_enabled(name: str) -> bool:
    return name not in _DISABLED


def set_tool_enabled(name: str, enabled: bool) -> Tool:
    tool = get(name)
    if enabled:
        _DISABLED.discard(name)
    else:
        _DISABLED.add(name)
    return tool


def validate_args(tool: Tool, args: dict) -> str | None:
    """Validate declared JSON-like argument types before approval or execution."""
    schema = tool.args_schema
    for key in schema.get("required", []):
        if key not in args:
            return f"missing required argument: {key}"
    checks = {
        "string": lambda value: isinstance(value, str),
        "integer": lambda value: type(value) is int,
        "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": lambda value: isinstance(value, bool),
        "object": lambda value: isinstance(value, dict),
        "array": lambda value: isinstance(value, list),
    }
    for key, spec in schema.items():
        if key == "required" or key not in args or not isinstance(spec, dict):
            continue
        expected = spec.get("type")
        check = checks.get(expected)
        if check is not None and not check(args[key]):
            return f"argument {key} must be {expected}"
    return None


def get(name: str) -> Tool:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown tool: {name}") from None


def all_tools() -> list[Tool]:
    return list(_REGISTRY.values())


def _canonical_args(args: dict) -> str:
    """Stable, complete serialization of the arguments used for binding."""
    try:
        return json.dumps(
            args, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
        )
    except (TypeError, ValueError):
        return repr(args)


def _args_digest(args: dict) -> str:
    """Full-argument digest so approval binding never depends on truncation."""
    return hashlib.sha256(_canonical_args(args).encode("utf-8")).hexdigest()


def _subject(args: dict) -> str:
    """Readable, bounded display subject for audit and approval UI."""
    try:
        return json.dumps(args, sort_keys=True)[:200]
    except (TypeError, ValueError):
        return str(args)[:200]


def _approval_subject(args: dict) -> str:
    """Approval subject bound by digest, prefixed with a readable display."""
    return f"sha256:{_args_digest(args)} {_subject(args)}"


async def run_tool(
    name: str,
    args: dict,
    memory: MemoryStore,
    *,
    approval_id: int | None = None,
) -> dict:
    """Enforce a tool's declaration, then run it.

    Returns ``{"status": "ok", …}`` on execution, ``{"status": "pending",
    "approval_id": …}`` when approval is required and not yet granted, or
    ``{"status": "denied"|"expired", …}`` when a resolution blocks it.
    """
    tool = get(name)
    if not tool_enabled(name):
        memory.audit_append("tool", "tool.disabled", name)
        return {"status": "disabled", "tool": name}
    invalid = validate_args(tool, args)
    if invalid:
        memory.audit_append("tool", "tool.invalid", f"{name}: {invalid}"[:200])
        return {"status": "invalid", "tool": name, "error": invalid}
    if tool.validator is not None:
        invalid = tool.validator(args)
        if invalid:
            memory.audit_append("tool", "tool.invalid", f"{name}: {invalid}"[:200])
            return {"status": "invalid", "tool": name, "error": invalid}

    needs_approval = tool.requires_approval
    if tool.approval_for is not None:
        needs_approval = bool(tool.approval_for(args))
    if needs_approval:
        if approval_id is None:
            aid = memory.approval_request(
                tool.name, _approval_subject(args), ttl_seconds=settings.approval_ttl_seconds
            )
            memory.audit_append("tool", "approval.requested", f"{name}:{aid}")
            return {"status": "pending", "approval_id": aid, "tool": tool.name}

        status = memory.approval_status(approval_id)
        if status is None:
            memory.meta_delete(f"pending_turn:{approval_id}")
            return {
                "status": "pending",
                "approval_id": approval_id,
                "tool": tool.name,
                "detail": "unknown approval",
            }
        if status != "approved":
            memory.meta_delete(f"pending_turn:{approval_id}")
            memory.audit_append("tool", "approval.blocked", f"{name}:{approval_id}:{status}")
            return {"status": status, "approval_id": approval_id, "tool": tool.name}
        approval = memory.approval_get(approval_id) or {}
        if approval.get("tool") != name or approval.get("subject") != _approval_subject(args):
            memory.meta_delete(f"pending_turn:{approval_id}")
            memory.audit_append("tool", "approval.mismatch", f"{name}:{approval_id}")
            return {
                "status": "denied",
                "approval_id": approval_id,
                "tool": tool.name,
                "detail": "approval does not match this tool and arguments",
            }
        # Consume before execution so one approval cannot authorize repeated or
        # substituted tool calls, including concurrent replays.
        consumed = memory.conn.execute(
            "UPDATE approvals SET status = 'consumed', resolved_at = datetime('now') "
            "WHERE id = ? AND status = 'approved'",
            (approval_id,),
        )
        memory.conn.commit()
        if consumed.rowcount != 1:
            return {"status": "consumed", "approval_id": approval_id, "tool": tool.name}
        memory.audit_append("tool", "approval.consumed", f"{name}:{approval_id}")
    if tool.run is None:
        raise RuntimeError(f"tool {tool.name} has no run function")

    try:
        result = await tool.run(args)
    except Exception as exc:
        memory.audit_append("tool", "tool.error", f"{name}:{type(exc).__name__}")
        raise
    media = result.get("media")
    if media:
        memory.media_add(
            str(media["id"]),
            agent=str(media.get("agent", args.get("agent", "hera"))),
            prompt=str(media.get("prompt", ""))[:2000],
            alt=str(media.get("alt", ""))[:500],
            path=str(media["path"]),
            mime_type=str(media["media_type"]),
            bytes_count=int(media.get("bytes", 0)),
        )
        result = {**result, "media": {key: value for key, value in media.items() if key != "path"}}
    memory.audit_append("tool", f"{tool.name}.run", _subject(args))
    return {"status": "ok", "tool": tool.name, **result}


def register_builtin() -> None:
    """Register the built-in tools. Safe to call repeatedly."""
    from hera.camera import capture_frame
    from hera.images import generate_with_fallback
    from hera.media import save_bytes, save_image
    from hera.perception import read_screen
    from hera.selfie import EXTRA_OUTFITS, build_prompt, generate_portrait, normalize
    from hera.skills import (
        SkillError,
        get_skill,
        list_skills,
        run_skill,
        validate_skill_args,
    )
    from hera.web import fetch_page, search_web
    from hera.workspaces import WorkspaceError, launch_workspace

    async def screen_read(args: dict) -> dict:
        text = await asyncio.to_thread(read_screen, args.get("region"))
        return {"text": text}

    async def system_status(args: dict) -> dict:
        from hera import asr
        from hera.lanes import configured
        from hera.recorder import recorder

        try:
            asr_ready = asr.available()
        except Exception:  # noqa: BLE001 - status must never break a turn
            asr_ready = False
        brain = configured().get("hera-brain")
        brain_model = brain.model if brain else None
        tts_ready = bool(settings.tts_voice and Path(settings.tts_voice).expanduser().is_file())
        voice_name = Path(settings.tts_voice).name if settings.tts_voice else "none"
        recorder_ready = any(shutil.which(name) for name in ("pw-record", "parecord", "arecord"))
        host = platform.node().lower()
        topology = (
            "always-on Oracle VM; laptop and phone are clients"
            if host.startswith("instance") or "/home/ubuntu/" in str(Path(settings.data_dir).resolve())
            else "local XeRa server; desktop and phone may be connected to different servers"
        )
        status = {
            "service": "xera-api",
            "topology": topology,
            "tts": "ready" if tts_ready else "unavailable",
            "voice_file": voice_name,
            "asr": "ready" if asr_ready else "unavailable",
            "recorder": "ready" if recorder_ready else "unavailable",
            "asr_model": settings.asr_model,
            "recording": recorder.recording,
            "brain_model": brain_model,
            "voice_model": settings.voice_model,
            "timezone": settings.timezone,
        }
        status["text"] = (
            "Server status: "
            f"TTS {status['tts']} ({voice_name}); ASR {status['asr']}; "
            f"recorder {status['recorder']}; brain {brain_model or 'not configured'}. "
            "If the server is ready but the client is silent, check the client's "
            "mute, media volume and selected audio output."
        )
        return status

    async def camera_capture(args: dict) -> dict:
        png = await asyncio.to_thread(capture_frame, args.get("device"))
        path = save_bytes(png, "captures", "png")
        return {"path": path, "bytes": len(png)}

    async def image_generate(args: dict) -> dict:
        prompt = str(args.get("prompt", "")).strip()
        if not prompt:
            raise ValueError("prompt is required")
        png = await asyncio.to_thread(generate_with_fallback, prompt)
        artifact = save_image(png)
        return {
            "media": {
                **artifact,
                "agent": str(args.get("agent", "hera")),
                "prompt": prompt,
                "alt": prompt[:240],
            },
            "text": f"Generated image: {artifact['url']}",
        }

    async def avatar_selfie(args: dict) -> dict:
        from hera import wardrobe
        from hera.state import get_memory

        agent = str(args.get("agent", "hera"))
        if agent != "hera":
            return {"error": "avatar.selfie is currently Hera-only"}
        memory = get_memory()
        requested = str(args.get("outfit", "")).strip()
        if requested:
            if requested in wardrobe.OUTFITS:
                outfit = wardrobe.label(requested)
            elif requested in EXTRA_OUTFITS:
                outfit = EXTRA_OUTFITS[requested]
            else:
                outfit = normalize(requested, 120) or "her current outfit"
        else:
            outfit = wardrobe.label(wardrobe.resolve(memory, agent="hera"))
        prompt = build_prompt(
            outfit,
            pose=str(args.get("pose", "relaxed natural pose")),
            scene=str(args.get("scene", "soft cinematic light and a simple flattering background")),
        )
        image = await asyncio.to_thread(generate_portrait, prompt)
        artifact = save_image(image)
        alt = f"Hera wearing {outfit}"
        return {
            "media": {**artifact, "agent": "hera", "prompt": prompt, "alt": alt},
            "text": f"Generated Hera selfie: {artifact['url']}",
        }

    async def web_search(args: dict) -> dict:
        return await search_web(str(args.get("query", "")), limit=args.get("limit"))

    async def web_fetch(args: dict) -> dict:
        return await fetch_page(str(args.get("url", "")))

    async def workspace_launch(args: dict) -> dict:
        try:
            result = await asyncio.to_thread(launch_workspace, str(args.get("id", "")))
        except WorkspaceError as exc:
            return {"error": str(exc)}
        return {**result, "text": f"Opened workspace: {result['name']}"}

    register(Tool(
        "system.status",
        "Check the always-on server's brain, Piper TTS and faster-whisper status. Does not control client volume or mute.",
        frozenset({"read"}),
        requires_approval=False,
        run=system_status,
    ))
    register(Tool(
        "screen.read",
        "Read the screen as text (local OCR).",
        frozenset({"read"}),
        requires_approval=False,
        run=screen_read,
    ))
    register(Tool(
        "camera.capture",
        "Capture one frame from the camera.",
        frozenset({"read"}),
        requires_approval=True,
        run=camera_capture,
    ))
    register(Tool(
        "image.generate",
        "Generate an image from a prompt (network).",
        frozenset({"network", "change"}),
        requires_approval=True,
        args_schema={
            "required": ["prompt"],
            "prompt": {"type": "string", "description": "image prompt"},
        },
        run=image_generate,
    ))
    register(Tool(
        "web.search",
        "Search the public web with DuckDuckGo. The query leaves this machine; never include secrets or private data. Returns numbered source URLs and snippets to cite.",
        frozenset({"network"}),
        requires_approval=False,
        args_schema={
            "required": ["query"],
            "query": {"type": "string", "description": "public search query"},
            "limit": {"type": "integer", "description": "optional result count, maximum 5"},
        },
        run=web_search,
    ))
    register(Tool(
        "web.fetch",
        "Fetch a public http(s) page as text. The URL is requested externally; private and local addresses are blocked. Cite the returned source URL.",
        frozenset({"network"}),
        requires_approval=False,
        args_schema={
            "required": ["url"],
            "url": {"type": "string", "description": "public http or https URL"},
        },
        run=web_fetch,
    ))
    register(Tool(
        "workspace.launch",
        "Launch an owner-defined workspace preset from config/workspaces.yaml. Opens only validated desktop IDs with no shell.",
        frozenset({"execute", "change"}),
        requires_approval=True,
        args_schema={
            "required": ["id"],
            "id": {"type": "string", "description": "workspace preset id"},
        },
        run=workspace_launch,
    ))

    # --- Self-modification: Hera can read and change her own code -----------

    async def avatar_set(args: dict) -> dict:
        from hera import wardrobe
        from hera.behavior import director
        from hera.events import EventType, bus
        from hera.state import get_memory

        memory = get_memory()
        agent = str(args.get("agent", "hera"))
        session_id = args.get("session_id")
        changed: list[str] = []

        outfit = args.get("outfit")
        if outfit:
            if not wardrobe.set_override(memory, str(outfit), agent):
                return {"error": f"unknown outfit for {agent}: {outfit}"}
            key = wardrobe.resolve(memory, agent=agent)
            changed.append("outfit")
            if session_id and bus.has_session(str(session_id)):
                await bus.publish(
                    EventType.AVATAR_OUTFIT,
                    str(session_id),
                    wardrobe.payload(key, agent=agent),
                )

        emotion = args.get("emotion")
        if emotion:
            changed.append("emotion")
            memory.meta_set(f"mood:{agent}", str(emotion))
            if session_id:
                director.observe(
                    str(session_id), agent, EventType.EMOTION_CHANGED,
                    {"emotion": str(emotion), "source": "explicit"},
                )
            if session_id and bus.has_session(str(session_id)):
                await bus.publish(
                    EventType.EMOTION_CHANGED,
                    str(session_id),
                    {"emotion": str(emotion), "mood": str(emotion), "source": "explicit"},
                )

        pose = args.get("pose")
        if pose:
            changed.append("pose")
            if session_id and bus.has_session(str(session_id)):
                await bus.publish(
                    EventType.GESTURE_REQUESTED,
                    str(session_id),
                    {"pose": str(pose)},
                )

        return {"agent": agent, "changed": changed}

    register(Tool(
        "avatar.set",
        "Change your avatar's outfit, emotion or pose. Outfits: Hera casual/blue-dress/red-dress/formal-pink/white-shirt; Xeno casual/suited. Poses: wave/think/shy/hips/idle.",
        frozenset({"change"}),
        requires_approval=False,
        args_schema={
            "outfit": {"type": "string", "description": "optional outfit key"},
            "emotion": {"type": "string", "description": "happy/sad/angry/relaxed/surprised/curious/calm"},
            "pose": {"type": "string", "description": "wave/think/shy/hips/idle"},
        },
        run=avatar_set,
    ))
    register(Tool(
        "avatar.selfie",
        "Generate a tasteful portrait of Hera using her canonical face reference, in her current outfit or any requested outfit, including a green dress, Naruto suit or other custom look. The generated portrait does not replace her VRM avatar.",
        frozenset({"network", "change"}),
        requires_approval=True,
        args_schema={
            "outfit": {"type": "string", "description": "optional outfit key, including green-dress"},
            "pose": {"type": "string", "description": "optional short pose description"},
            "scene": {"type": "string", "description": "optional short scene description"},
        },
        run=avatar_selfie,
    ))

    async def code_list(args: dict) -> dict:
        directory = args.get("directory", "")
        target = (PROJECT_ROOT / directory).resolve() if directory else PROJECT_ROOT
        if not in_scope(target) or not target.is_dir():
            return {"error": "not in scope or not a directory", "directory": str(target)}
        entries = []
        for child in sorted(target.iterdir()):
            entries.append({
                "name": child.name,
                "dir": child.is_dir(),
            })
        return {"directory": str(target.relative_to(PROJECT_ROOT)), "entries": entries[:200]}

    async def code_read(args: dict) -> dict:
        path = (PROJECT_ROOT / args.get("path", "")).resolve()
        if not in_scope(path) or not path.is_file():
            return {"error": "not in scope or not a file", "path": args.get("path")}
        if path.stat().st_size > MAX_EDIT_BYTES:
            return {"error": "file too large", "path": args.get("path")}
        text = path.read_text(encoding="utf-8", errors="replace")
        return {"path": str(path.relative_to(PROJECT_ROOT)), "text": text}

    async def code_edit(args: dict) -> dict:
        path = (PROJECT_ROOT / args.get("path", "")).resolve()
        if not in_scope(path) or not path.is_file():
            return {"error": "not in scope or not a file", "path": args.get("path")}
        if path.stat().st_size > MAX_EDIT_BYTES:
            return {"error": "file too large", "path": args.get("path")}
        old = args.get("old_string", "")
        new = args.get("new_string", "")
        if old == new:
            return {"error": "old and new strings are identical", "path": args.get("path")}
        text = path.read_text(encoding="utf-8", errors="replace")
        count = text.count(old)
        if count == 0:
            return {"error": "old_string not found", "path": args.get("path")}
        if count > 1:
            return {"error": "old_string occurs multiple times; be more specific", "path": args.get("path")}
        path.write_text(text.replace(old, new, 1), encoding="utf-8")
        return {"path": str(path.relative_to(PROJECT_ROOT)), "replaced": 1}

    async def code_run(args: dict) -> dict:
        command = args.get("command", "")
        if not command:
            return {"error": "command is required"}
        try:
            requested = tuple(shlex.split(command))
        except ValueError:
            return {"error": "command could not be parsed"}
        argv = ALLOWED_COMMANDS.get(requested)
        if argv is None:
            return {
                "error": f"command not allowed: {requested[0] if requested else ''}",
                "allowed": [" ".join(command) for command in ALLOWED_COMMANDS],
            }
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(PROJECT_ROOT),
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
        except asyncio.TimeoutExpired:
            proc.kill()
            await proc.communicate()
            return {"error": "command timed out", "command": command}
        return {
            "command": command,
            "exit_code": proc.returncode,
            "stdout": stdout.decode("utf-8", errors="replace")[-4000:],
            "stderr": stderr.decode("utf-8", errors="replace")[-4000:],
        }

    register(Tool(
        "code.list",
        "List files and directories under a project path (read-only).",
        frozenset({"read"}),
        requires_approval=False,
        args_schema={
            "directory": {"type": "string", "description": "directory relative to the project root", "default": ""},
        },
        run=code_list,
    ))
    register(Tool(
        "code.read",
        "Read a project file's contents (read-only).",
        frozenset({"read"}),
        requires_approval=False,
        args_schema={
            "required": ["path"],
            "path": {"type": "string", "description": "file path relative to the project root"},
        },
        run=code_read,
    ))
    register(Tool(
        "code.edit",
        "Apply a find-and-replace edit to a project file. old_string must occur exactly once. Reversible via git.",
        frozenset({"change"}),
        requires_approval=True,
        args_schema={
            "required": ["path", "old_string", "new_string"],
            "path": {"type": "string", "description": "file path relative to the project root"},
            "old_string": {"type": "string", "description": "exact text to find"},
            "new_string": {"type": "string", "description": "exact text to replace it with"},
        },
        run=code_edit,
    ))
    register(Tool(
        "code.run",
        "Run an exact allowlisted read-only diagnostic (git status/diff/log or tool --version).",
        frozenset({"execute"}),
        requires_approval=True,
        args_schema={
            "required": ["command"],
            "command": {"type": "string", "description": "command to run in the project root"},
        },
        run=code_run,
    ))

    # --- Owner-defined local skills ----------------------------------------
    #
    # A skill is a validated argv from config/skills.yaml. The gate decides
    # approval per skill: safe read/execute skills may skip it, everything else
    # (including any change/network skill) still asks the owner.

    def skill_approval_for(args: dict) -> bool:
        try:
            return get_skill(str(args.get("id", ""))).requires_approval
        except SkillError:
            return True

    def skill_validator(args: dict) -> str | None:
        try:
            skill = get_skill(str(args.get("id", "")))
        except SkillError as exc:
            return str(exc)
        if not skill.enabled:
            return f"skill is disabled: {skill.id}"
        values = args.get("args", {})
        return validate_skill_args(skill, values)

    async def skill_list(args: dict) -> dict:
        skills = [skill.public() for skill in list_skills()]
        return {"skills": skills, "text": f"{len(skills)} skill(s) available"}

    async def skill_run(args: dict) -> dict:
        skill_id = str(args.get("id", ""))
        values = args.get("args", {}) or {}
        try:
            result = await run_skill(skill_id, values)
        except SkillError as exc:
            return {"error": str(exc), "skill": skill_id}
        return result

    register(Tool(
        "skill.list",
        "List owner-defined local skills from config/skills.yaml with their permissions, arguments and approval requirements.",
        frozenset({"read"}),
        requires_approval=False,
        run=skill_list,
    ))
    register(Tool(
        "skill.run",
        "Run an owner-defined local skill by id with its exact argv in its declared directory. Approval is required unless the owner marked the skill safe.",
        frozenset({"execute", "change"}),
        requires_approval=True,
        args_schema={
            "required": ["id"],
            "id": {"type": "string", "description": "skill id from skill.list"},
            "args": {"type": "object", "description": "skill arguments matching the skill schema"},
        },
        run=skill_run,
        approval_for=skill_approval_for,
        validator=skill_validator,
    ))

    # --- Desktop Chromium control ------------------------------------------
    #
    # These operate the owner's already-running Chromium over the DevTools
    # protocol. They are separate from web.search/web.fetch: clicks and typing
    # change the owner's browser, so they are approval-gated.

    def browser_error(exc: Exception) -> dict:
        return {"error": str(exc)[:300]}

    async def browser_tabs(args: dict) -> dict:
        from hera import browser as browser_mod

        try:
            rows = await browser_mod.tabs_async()
        except browser_mod.BrowserError as exc:
            return browser_error(exc)
        if not rows:
            return {"tabs": rows, "text": "No browser tabs are open."}
        listing = "\n".join(
            f"- {row['title'] or '(untitled)'} — {row['url']}" for row in rows[:20]
        )
        return {"tabs": rows, "text": f"{len(rows)} browser tab(s):\n{listing}"}

    async def browser_open(args: dict) -> dict:
        from hera import browser as browser_mod

        try:
            result = await browser_mod.open_tab_async(str(args["url"]))
        except browser_mod.BrowserError as exc:
            return browser_error(exc)
        return {**result, "text": f"Opened {result['url']}"}

    async def browser_navigate(args: dict) -> dict:
        from hera import browser as browser_mod

        try:
            result = await browser_mod.navigate_async(str(args["tab_id"]), str(args["url"]))
        except browser_mod.BrowserError as exc:
            return browser_error(exc)
        return {**result, "text": f"Opened {result['url']}"}

    async def browser_read(args: dict) -> dict:
        from hera import browser as browser_mod

        try:
            result = await browser_mod.read_async(str(args["tab_id"]), str(args.get("selector", "body")))
        except browser_mod.BrowserError as exc:
            return browser_error(exc)
        return {**result, "text": result["text"]}

    async def browser_click(args: dict) -> dict:
        from hera import browser as browser_mod

        try:
            result = await browser_mod.click_async(str(args["tab_id"]), str(args["selector"]))
        except browser_mod.BrowserError as exc:
            return browser_error(exc)
        return {**result, "text": f"Clicked {result['clicked']}"}

    async def browser_type(args: dict) -> dict:
        from hera import browser as browser_mod

        try:
            result = await browser_mod.type_async(
                str(args["tab_id"]), str(args["selector"]), str(args["text"])
            )
        except browser_mod.BrowserError as exc:
            return browser_error(exc)
        return {**result, "text": f"Typed {result['typed']} character(s)"}

    async def browser_screenshot(args: dict) -> dict:
        from hera import browser as browser_mod

        try:
            artifact = await browser_mod.screenshot_async(str(args["tab_id"]))
        except browser_mod.BrowserError as exc:
            return browser_error(exc)
        return {"text": "Captured browser screenshot", "media": artifact}

    register(Tool(
        "browser.tabs",
        "List the owner's open desktop browser tabs (title, URL, tab id). Read-only.",
        frozenset({"read"}),
        requires_approval=False,
        run=browser_tabs,
    ))
    register(Tool(
        "browser.open",
        "Open a URL in a new tab in the owner's desktop browser, then wait for it to load.",
        frozenset({"network"}),
        requires_approval=True,
        args_schema={
            "required": ["url"],
            "url": {"type": "string", "description": "http(s) URL to open"},
        },
        run=browser_open,
    ))
    register(Tool(
        "browser.navigate",
        "Navigate an existing desktop browser tab to an http(s) URL.",
        frozenset({"network"}),
        requires_approval=True,
        args_schema={
            "required": ["tab_id", "url"],
            "tab_id": {"type": "string", "description": "tab id from browser.tabs"},
            "url": {"type": "string", "description": "http(s) URL"},
        },
        run=browser_navigate,
    ))
    register(Tool(
        "browser.read",
        "Read visible text from the owner's browser page or a CSS selector. Read-only.",
        frozenset({"read"}),
        requires_approval=False,
        args_schema={
            "required": ["tab_id"],
            "tab_id": {"type": "string", "description": "tab id from browser.tabs"},
            "selector": {"type": "string", "description": "CSS selector; defaults to body"},
        },
        run=browser_read,
    ))
    register(Tool(
        "browser.click",
        "Click the first element matching a CSS selector in the owner's browser tab.",
        frozenset({"change"}),
        requires_approval=True,
        args_schema={
            "required": ["tab_id", "selector"],
            "tab_id": {"type": "string", "description": "tab id from browser.tabs"},
            "selector": {"type": "string", "description": "CSS selector to click"},
        },
        run=browser_click,
    ))
    register(Tool(
        "browser.type",
        "Type text into the first input/textarea/contenteditable matching a CSS selector in the owner's browser tab.",
        frozenset({"change"}),
        requires_approval=True,
        args_schema={
            "required": ["tab_id", "selector", "text"],
            "tab_id": {"type": "string", "description": "tab id from browser.tabs"},
            "selector": {"type": "string", "description": "CSS selector for the input"},
            "text": {"type": "string", "description": "text to enter"},
        },
        run=browser_type,
    ))
    register(Tool(
        "browser.screenshot",
        "Capture a screenshot of the owner's browser tab and save it as generated media.",
        frozenset({"read"}),
        requires_approval=True,
        args_schema={
            "required": ["tab_id"],
            "tab_id": {"type": "string", "description": "tab id from browser.tabs"},
        },
        run=browser_screenshot,
    ))

    # --- Projects and tasks -------------------------------------------------
    #
    # A promise has to live somewhere. These write only local task rows, so they
    # need no approval; they make "what's the update" answerable from a record.

    async def task_create(args: dict) -> dict:
        from hera import tasks as tasks_mod
        from hera.state import get_memory

        row = tasks_mod.create(
            get_memory(),
            title=str(args.get("title", "")),
            goal=str(args.get("goal", "")),
            next_step=str(args.get("next_step", "")),
            session_id=str(args.get("session_id", "")),
            agent=str(args.get("agent", "hera")),
        )
        return {"task": row, "text": f"Created task {row['id']}: {tasks_mod.render(row)}"}

    async def task_update(args: dict) -> dict:
        from hera import tasks as tasks_mod
        from hera.state import get_memory

        memory = get_memory()
        task_id = str(args.get("id", "")).strip()
        if tasks_mod.get(memory, task_id) is None:
            return {"error": f"unknown task: {task_id or '(none)'}"}
        try:
            row = tasks_mod.update(
                memory,
                task_id,
                status=args.get("status"),
                next_step=args.get("next_step"),
                goal=args.get("goal"),
                title=args.get("title"),
                artifact=args.get("artifact"),
            )
        except (KeyError, ValueError) as exc:
            return {"error": str(exc)}
        return {"task": row, "text": f"Updated: {tasks_mod.render(row)}"}

    async def task_list(args: dict) -> dict:
        from hera import tasks as tasks_mod
        from hera.state import get_memory

        rows = tasks_mod.list_tasks(
            get_memory(), status=args.get("status") or None, limit=6
        )
        if not rows:
            return {"tasks": [], "text": "No tasks recorded."}
        return {
            "tasks": rows,
            "text": "\n".join(tasks_mod.render(row) for row in rows),
        }

    register(Tool(
        "task.list",
        "Read the owner's projects and their current state, next step and artifacts. Read this before answering any progress question.",
        frozenset({"read"}),
        requires_approval=False,
        run=task_list,
    ))
    register(Tool(
        "task.create",
        "Record a project or task you are going to work on, with its goal and the single next step.",
        frozenset({"change"}),
        requires_approval=False,
        args_schema={
            "required": ["title"],
            "title": {"type": "string", "description": "short task or project name"},
            "goal": {"type": "string", "description": "what finished looks like"},
            "next_step": {"type": "string", "description": "the one concrete next action"},
        },
        run=task_create,
    ))
    register(Tool(
        "task.update",
        "Change a task's status, next step or goal, and attach a produced artifact. Use it every time real progress happens.",
        frozenset({"change"}),
        requires_approval=False,
        args_schema={
            "required": ["id"],
            "id": {"type": "string", "description": "task id from task.list"},
            "status": {"type": "string", "description": "active, blocked, done or dropped"},
            "next_step": {"type": "string", "description": "the next concrete action"},
            "artifact": {"type": "string", "description": "file, URL or output produced"},
        },
        run=task_update,
    ))

    # --- OpenCode delegation ------------------------------------------------
    #
    # A full coding agent, not a shell: it reads and edits files in one allowed
    # directory. The directory, model and agent are validated before an
    # approval is requested, and OpenCode gets no shell string from the model.

    async def opencode_status(args: dict) -> dict:
        from hera import opencode as opencode_mod

        info = await asyncio.to_thread(opencode_mod.status)
        if not info["configured"]:
            return {"error": "opencode is not installed", **info}
        return {
            **info,
            "text": (
                f"OpenCode {info['version'] or 'unknown version'} at {info['path']}; "
                f"default model {info['default_model']}, agent {info['default_agent']}; "
                f"allowed roots: {', '.join(info['allowed_roots'])}"
            ),
        }

    async def opencode_run(args: dict) -> dict:
        """Start a delegation in the background and return at once.

        Holding the chat stream open for a multi-minute run drops it, so the
        job reports back as its own turn when it finishes.
        """
        from hera import jobs as jobs_mod
        from hera import opencode as opencode_mod
        from hera.state import get_memory

        cfg = opencode_mod.load_config()
        try:
            opencode_mod.resolve_directory(cfg, args.get("directory"))
            opencode_mod.resolve_model(cfg, args.get("model"))
            opencode_mod.resolve_agent(cfg, args.get("mode"))
        except opencode_mod.OpencodeError as exc:
            return {"error": str(exc)}
        prompt = str(args["prompt"])
        row = jobs_mod.start(
            get_memory(),
            session_id=str(args.get("session_id", "")),
            agent=str(args.get("agent", "hera")),
            prompt=prompt,
            mode=str(args.get("mode") or cfg.default_agent),
            directory=args.get("directory"),
            model=args.get("model"),
            timeout=args.get("timeout"),
            task_id=(str(args["task_id"]) if args.get("task_id") else None),
        )
        return {
            "status": "ok",
            "job_id": row["id"],
            "text": (
                f"Started background job {row['id']} on {row['mode']} mode. "
                "It will report back here when it finishes."
            ),
        }

    async def opencode_jobs(args: dict) -> dict:
        from hera import jobs as jobs_mod
        from hera.state import get_memory

        rows = jobs_mod.list_jobs(
            get_memory(), session_id=args.get("session_id"), limit=5
        )
        if not rows:
            return {"jobs": [], "text": "No delegation jobs yet."}
        lines = [
            f"- {row['id']}: {row['status']} ({row['mode']}) {row['prompt'][:80]}"
            + (f" — {row['summary'][:160]}" if row.get("summary") else "")
            for row in rows
        ]
        return {"jobs": rows, "text": "\n".join(lines)}

    def opencode_validator(args: dict) -> str | None:
        from hera import opencode as opencode_mod

        cfg = opencode_mod.load_config()
        try:
            opencode_mod.resolve_directory(cfg, args.get("directory"))
            opencode_mod.resolve_model(cfg, args.get("model"))
            opencode_mod.resolve_agent(cfg, args.get("mode"))
        except opencode_mod.OpencodeError as exc:
            return str(exc)
        if args.get("auto") and not cfg.allow_auto:
            return "auto-approval is disabled in config/opencode.yaml"
        return None

    register(Tool(
        "opencode.status",
        "Report whether the local OpenCode coding agent is installed, and which model, agent and directories XeRa allows it to use. Read-only.",
        frozenset({"read"}),
        requires_approval=False,
        run=opencode_status,
    ))
    register(Tool(
        "opencode.jobs",
        "List recent background delegation jobs with their status and result summary.",
        frozenset({"read"}),
        requires_approval=False,
        run=opencode_jobs,
    ))
    register(Tool(
        "opencode.run",
        "Start a coding task on the local OpenCode agent in one project directory. It runs in the background and reports its result in this chat when it finishes, so continue the conversation instead of waiting. Use for multi-file work; use code.edit for a single precise change.",
        frozenset({"execute", "change"}),
        requires_approval=True,
        args_schema={
            "required": ["prompt"],
            "prompt": {
                "type": "string",
                "description": "complete task description, including the files or behaviour involved",
            },
            "directory": {
                "type": "string",
                "description": "project directory inside an allowed root; defaults to the XeRa project",
            },
            "model": {"type": "string", "description": "model id from opencode.status"},
            "mode": {
                "type": "string",
                "description": "plan for read-only analysis, build to let it change files",
            },
            "task_id": {
                "type": "string",
                "description": "task from task.list this job makes progress on",
            },
            "session": {
                "type": "string",
                "description": "continue a previous OpenCode session id returned by an earlier call",
            },
            "timeout": {"type": "integer", "description": "seconds, 30..900"},
            "auto": {
                "type": "boolean",
                "description": "let OpenCode approve its own commands; only if the owner enabled it",
            },
        },
        run=opencode_run,
        validator=opencode_validator,
    ))
