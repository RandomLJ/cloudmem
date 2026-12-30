"""Local per-client activity timestamps, capture telemetry and client configuration status.

Only timestamps, client identifiers, bounded capture counters and fixed enum
reason codes are stored. Message contents, queries, record bodies and attachment
names never enter the activity file. All updates and reads are fail-open so a
damaged activity file never breaks a client.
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
CAPTURE_OUTCOMES = ("saved", "duplicate", "skipped")
CAPTURE_REASONS = (
    "saved",
    "saved_fallback",
    "saved_agent",
    "duplicate",
    "agent_already_saved",
    "no_ticket",
    "expired_ticket",
    "prompt_opt_out",
    "prompt_secret",
    "prompt_quiet",
    "prompt_recap",
    "prompt_example",
    "prompt_transcript",
    "prompt_too_long",
    "privacy_cmd",
    "muted",
    "excluded_project",
    "policy_disabled",
    "ineligible",
    "reply_secret",
    "reply_opt_out",
    "reply_transcript",
    "no_work_signal",
    "error",
)
RECENT_CAPTURE_LIMIT = 10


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


def _normalize_capture(raw):
    if not isinstance(raw, dict):
        return None
    counts = {}
    for key in ("processed", "saved", "duplicate", "skipped"):
        value = raw.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return None
        counts[key] = value
    recent = []
    raw_recent = raw.get("recent", [])
    if isinstance(raw_recent, list):
        for item in raw_recent[:RECENT_CAPTURE_LIMIT]:
            if not isinstance(item, dict):
                continue
            at = _valid_time(item.get("at"))
            outcome = item.get("outcome")
            reason = item.get("reason")
            if at and outcome in CAPTURE_OUTCOMES and reason in CAPTURE_REASONS:
                recent.append({"at": at, "outcome": outcome, "reason": reason})
    last_outcome = raw.get("last_outcome")
    if last_outcome not in CAPTURE_OUTCOMES:
        last_outcome = recent[0]["outcome"] if recent else None
    last_reason = raw.get("last_reason")
    if last_reason not in CAPTURE_REASONS:
        last_reason = recent[0]["reason"] if recent else None
    last_at = _valid_time(raw.get("last_at")) or (recent[0]["at"] if recent else None)
    if not counts["processed"] and not recent:
        return None
    return {
        **counts,
        "last_outcome": last_outcome,
        "last_reason": last_reason,
        "last_at": last_at,
        "recent": recent,
    }


def _normalize_activity(raw):
    """Keep only valid client ids, timestamps and enum capture telemetry; ignore everything else."""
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
        capture = _normalize_capture(entry.get("capture"))
        if capture is not None:
            item["capture"] = capture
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


def _mutate(home, client_id, updater, *, at=None):
    if client_id not in RECORDABLE_IDS:
        return False
    try:
        home = Path(home).expanduser().resolve()
        home.mkdir(parents=True, exist_ok=True)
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
                    updater(entry, stamp)
                    clients[client_id] = entry
                    payload = {"version": 1, "clients": clients}
                    atomic_write(home / ACTIVITY_FILE, json_bytes(payload))
                    return True
            except Exception:
                return False
    except Exception:
        return False


def _update(home, client_id, operation, at=None):
    if operation not in ("read", "write", "stop"):
        return False
    key = "last_" + operation
    return _mutate(home, client_id, lambda entry, stamp: entry.__setitem__(key, stamp), at=at)


def record_capture(home, client_id, outcome, reason, *, at=None, mark_stop=False, mark_write=False):
    """Record one capture turn outcome using fixed enum reason codes only."""
    if outcome not in CAPTURE_OUTCOMES or reason not in CAPTURE_REASONS:
        return False

    def apply(entry, stamp):
        if mark_stop:
            entry["last_stop"] = stamp
        if mark_write:
            entry["last_write"] = stamp
        stats = dict(entry.get("capture") or {
            "processed": 0, "saved": 0, "duplicate": 0, "skipped": 0, "recent": [],
        })
        stats["processed"] = int(stats.get("processed", 0)) + 1
        stats[outcome] = int(stats.get(outcome, 0)) + 1
        stats["last_outcome"] = outcome
        stats["last_reason"] = reason
        stats["last_at"] = stamp
        recent = list(stats.get("recent") or [])
        recent.insert(0, {"at": stamp, "outcome": outcome, "reason": reason})
        stats["recent"] = recent[:RECENT_CAPTURE_LIMIT]
        entry["capture"] = stats

    return _mutate(home, client_id, apply, at=at)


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
        return True if any(_matches_file(path, _codex_skill(home, continuation=mode, suggest=suggest))
                           for mode in (True, False) for suggest in (True, False)) else None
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
        row = dict(id=name, name=NAMES[name], configured=configured, mode=mode,
                   last_read=entry.get("last_read"), last_write=entry.get("last_write"))
        if "capture" in entry:
            row["detail"] = {"capture": entry["capture"]}
        rows.append(row)
    return rows
