"""Local per-client activity timestamps and client configuration status.

Only timestamps and client identifiers are stored. Message contents, queries,
record bodies and attachment names never enter the activity file. All updates
and reads are fail-open so a damaged activity file never breaks a client.
"""

from datetime import datetime, timezone
from pathlib import Path
import time

from .files import atomic_write, exclusive_lock, json_bytes, read_json

CLIENT_IDS = ("antigravity", "dsh", "claude", "cursor", "gemini", "codex")
UNKNOWN_MCP_ID = "mcp"
RECORDABLE_IDS = (*CLIENT_IDS, UNKNOWN_MCP_ID)
NAMES = {
    "antigravity": "Antigravity",
    "dsh": "DeepSeek Harness",
    "claude": "Claude Code",
    "cursor": "Cursor",
    "gemini": "Gemini CLI",
    "codex": "Codex",
    UNKNOWN_MCP_ID: "Shared MCP",
}
MODES = {
    "antigravity": "hook",
    "dsh": "hook",
    "claude": "hook",
    "cursor": "tool",
    "gemini": "tool",
    "codex": "skill",
    UNKNOWN_MCP_ID: "tool",
}
ACTIVITY_FILE = "activity.json"
ACTIVITY_LOCK = "activity.lock"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _valid_time(value):
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return value


def _normalize_activity(raw):
    """Keep only valid client ids and timestamp fields; ignore everything else."""
    if not isinstance(raw, dict):
        return {}
    clients = raw.get("clients")
    if not isinstance(clients, dict):
        # Tolerate a simple top-level mapping if one exists on disk.
        clients = raw
    result = {}
    for client_id, entry in clients.items():
        if client_id not in RECORDABLE_IDS or not isinstance(entry, dict):
            continue
        item = {}
        for key in ("last_read", "last_write", "last_stop"):
            value = _valid_time(entry.get(key))
            if value is not None:
                item[key] = value
        if item:
            result[client_id] = item
    return result


def _load_activity(home):
    path = Path(home) / ACTIVITY_FILE
    try:
        if path.is_symlink() or not path.is_file():
            return {}
        raw = read_json(path)
    except (OSError, ValueError, TypeError):
        return {}
    return _normalize_activity(raw)


def _update(home, client_id, operation, at=None):
    if client_id not in RECORDABLE_IDS or operation not in ("read", "write", "stop"):
        return False
    try:
        home = Path(home).expanduser().resolve()
        home.mkdir(parents=True, exist_ok=True)
        key = "last_" + operation
        stamp = _valid_time(at) if at is not None else _now()
        if stamp is None:
            stamp = _now()
        deadline = time.monotonic() + 0.15
        while True:
            try:
                with exclusive_lock(home / ACTIVITY_LOCK) as acquired:
                    if not acquired:
                        if time.monotonic() >= deadline:
                            return False
                        time.sleep(0.01)
                        continue
                    clients = _load_activity(home)
                    entry = dict(clients.get(client_id, {}))
                    entry[key] = stamp
                    clients[client_id] = entry
                    payload = {"version": 1, "clients": clients}
                    atomic_write(home / ACTIVITY_FILE, json_bytes(payload))
                    return True
            except Exception:
                return False
    except Exception:
        return False


def record(home, client_id, operation, *, at=None):
    """Record one successful client read/write. Never stores content or raises."""
    return _update(home, client_id, operation, at=at)


def record_read(home, client_id, *, at=None):
    return _update(home, client_id, "read", at=at)


def record_write(home, client_id, *, at=None):
    return _update(home, client_id, "write", at=at)


mark_read = record_read
mark_write = record_write


def _configured(root, home, name):
    from .agent_plugin import (CLIENT_CONFIGS, configure_claude_hooks,
                               hook_status, inspect_agent_config)
    from .onboarding import _codex_skill, _matches_file, _dsh_profiles, _resolve_dsh_home, _dsh_patch
    from .dsh_install import patch_status

    if name == "codex":
        path = root / ".codex/skills/cloudmem/SKILL.md"
        if not path.exists():
            return False
        return True if any(_matches_file(path, _codex_skill(home, continuation=mode))
                           for mode in (True, False)) else None
    if name == "dsh":
        base = _resolve_dsh_home(root, None)
        results = [patch_status(base, p, _dsh_patch(home, None))["status"] for p in _dsh_profiles(base)]
        if "configured" in results:
            return True
        return None if any(v != "missing" for v in results) else False
    info = inspect_agent_config(root / CLIENT_CONFIGS[name], home)
    if info["status"] == "missing":
        return False
    if info["status"] != "configured" or not info.get("smart"):
        return None
    if name == "antigravity" and hook_status(home) != "configured":
        return None
    if name == "claude":
        result = configure_claude_hooks(root / ".claude/settings.json", home, preview=True)
        if result["status"] != "unchanged":
            return None
    return True


def report(home):
    """Only user-level configuration can be checked outside the client."""
    root, home = Path.home(), Path(home).resolve()
    activity = _load_activity(home)
    rows = []
    for name in RECORDABLE_IDS:
        mode = MODES[name]
        if name == UNKNOWN_MCP_ID:
            if name not in activity:
                continue
            configured = None
        else:
            try:
                configured = _configured(root, home, name)
                if name == "codex":
                    from .agent_plugin import codex_hooks_path, configure_codex_hooks
                    path = codex_hooks_path(root)
                    if path.exists() and configure_codex_hooks(path, home, preview=True)["status"] == "unchanged":
                        mode, configured = "hook", True
            except (OSError, ValueError, TypeError, RecursionError):
                configured = None
        entry = activity.get(name, {})
        rows.append(dict(id=name, name=NAMES[name], configured=configured, mode=mode,
                         last_read=entry.get("last_read"), last_write=entry.get("last_write")))
    return rows
