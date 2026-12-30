"""One-step, consent-based onboarding for local agent clients."""

from contextlib import closing
from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time

from . import __version__
from .agent_plugin import (
    configure_agent,
    configure_claude_hooks,
    codex_hooks_path,
    configure_codex_hooks,
    configure_hooks,
    CLIENT_CONFIGS,
    _skill_markdown,
    cursor_rule_markdown,
    inspect_agent_config,
    mcp_available,
)
from .core import CloudMem
from .dsh_install import install_patch, patch_status
from .files import atomic_write, json_bytes, read_json
from .memory import AUTOSYNC_DIR, KINDS, _meta_set, policy as read_policy, promote_local_to_shared, set_policy
from .storage import normalize_config

ANTIGRAVITY = "antigravity"
DSH = "dsh"
CLAUDE = "claude"
CURSOR = "cursor"
GEMINI = "gemini"
CODEX = "codex"
AUTOSYNC_FILE = "autosync.json"
PAUSE_FILE = "pause-state.json"
LABELS = {
    ANTIGRAVITY: "Antigravity",
    DSH: "DeepSeek Harness",
    CLAUDE: "Claude Code",
    CURSOR: "Cursor",
    GEMINI: "Gemini CLI",
    CODEX: "Codex",
}
ALIASES = {
    ANTIGRAVITY: ANTIGRAVITY,
    "agy": ANTIGRAVITY,
    DSH: DSH,
    "deepseek": DSH,
    "deepseek-harness": DSH,
    "deepseek_harness": DSH,
    "ds": DSH,
    CLAUDE: CLAUDE,
    "claude-code": CLAUDE,
    "claude_code": CLAUDE,
    CURSOR: CURSOR,
    GEMINI: GEMINI,
    "gemini-cli": GEMINI,
    CODEX: CODEX,
}
PROFILE_NAME = re.compile(r"[A-Za-z0-9_-]+")
HANDOFF = (
    "重启已接入的客户端。在一个项目里正常完成一项工作，然后用另一个 AI 打开同一项目，"
    "新建对话说「接着上次的工作继续」，试试交接。"
)
LIMITATIONS = [
    "已回读本地配置并检查依赖；尚未验证客户端实际加载、重启或模型是否调用工具。",
    "进展提炼依赖客户端权限与模型调用。敏感信息过滤可能遗漏，可随时使用 cloudmem pause 暂停。",
    "授权绑定共享目录会同步已有非私密记录及附件，其他设备也能读取。",
    "暂停只关闭智能记忆自动处理和自动同步，手动工具、CLI 与资料库仍然可用。",
]


def _exists(path):
    try:
        return Path(path).exists()
    except OSError:
        return False


def _which_any(names):
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _flatten_clients(values):
    if isinstance(values, str):
        values = [values]
    names = []
    for value in values or ():
        if value is None:
            continue
        parts = [value] if isinstance(value, str) else list(value)
        for part in parts:
            for name in re.split(r"[,，\s]+", str(part)):
                if not name:
                    continue
                folded = name.casefold()
                if folded == "all":
                    selected = [ANTIGRAVITY, DSH, CLAUDE, CURSOR, GEMINI, CODEX]
                else:
                    key = ALIASES.get(folded)
                    if key is None:
                        raise ValueError(
                            f"未知客户端：{name}（可选 antigravity、dsh、claude、cursor、gemini、codex）")
                    selected = [key]
                for key in selected:
                    if key not in names:
                        names.append(key)
    return names


def _normalize_workspaces(values):
    if isinstance(values, (str, Path)):
        values = [values]
    result = []
    for item in values or ():
        if item is None:
            continue
        path = Path(item).expanduser().resolve()
        if _exists(path) and not path.is_dir():
            raise ValueError(f"工作区不是目录：{path}")
        if path not in result:
            result.append(path)
    return result


def _detect_antigravity(root):
    evidence = []
    for candidate in (
        root / ".gemini" / "config",
        root / ".gemini" / "antigravity",
        root / ".gemini" / "antigravity-cli",
    ):
        if _exists(candidate):
            evidence.append("配置目录")
            break
    if _which_any(["antigravity", "antigravity.cmd", "antigravity.exe", "antigravity.bat",
                   "agy", "agy.cmd", "agy.exe", "agy.bat"]):
        evidence.append("CLI")
    desktop = []
    for key, suffix in (
        ("LOCALAPPDATA", ("Programs", "Antigravity")),
        ("LOCALAPPDATA", ("Antigravity",)),
        ("APPDATA", ("Antigravity",)),
        ("PROGRAMFILES", ("Antigravity",)),
    ):
        base = os.environ.get(key)
        if base:
            desktop.append(Path(base).joinpath(*suffix))
    desktop.extend([
        root / "AppData" / "Local" / "Programs" / "Antigravity",
        root / "AppData" / "Local" / "Antigravity",
        root / "AppData" / "Roaming" / "Antigravity",
        root / ".local" / "share" / "Antigravity",
        root / ".config" / "Antigravity",
        Path("/Applications/Antigravity.app"),
        root / "Applications" / "Antigravity.app",
    ])
    if any(_exists(path) for path in desktop):
        evidence.append("桌面")
    return evidence


def _resolve_dsh_home(root, override):
    if override is not None:
        path = Path(override)
    elif os.environ.get("DSH_HOME"):
        path = Path(os.environ["DSH_HOME"])
    else:
        path = root / ".dsh"
    return path.expanduser().resolve()


def _dsh_profiles(dsh_home):
    folder = dsh_home / "profiles"
    if not folder.is_dir():
        return []
    names = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    for item in entries:
        if (item.is_dir() and PROFILE_NAME.fullmatch(item.name)
                and (item / "cordis.yml").is_file()):
            names.append(item.name)
    return sorted(names)


def _detect_dsh(root, dsh_home, profiles):
    evidence = []
    if profiles:
        evidence.append("profile")
    if _exists(dsh_home):
        evidence.append("配置目录")
    if _which_any(["dsh", "dsh.cmd", "dsh.exe", "dsh.bat"]):
        evidence.append("CLI")
    desktop = []
    for key, suffix in (
        ("LOCALAPPDATA", ("Programs", "DeepSeek Harness")),
        ("LOCALAPPDATA", ("Programs", "dsh")),
        ("LOCALAPPDATA", ("DeepSeek Harness",)),
        ("APPDATA", ("DeepSeek Harness",)),
        ("APPDATA", ("dsh",)),
        ("PROGRAMFILES", ("DeepSeek Harness",)),
    ):
        base = os.environ.get(key)
        if base:
            desktop.append(Path(base).joinpath(*suffix))
    desktop.extend([
        root / "AppData" / "Local" / "Programs" / "DeepSeek Harness",
        root / "AppData" / "Local" / "Programs" / "dsh",
        root / "AppData" / "Local" / "DeepSeek Harness",
        root / "AppData" / "Roaming" / "DeepSeek Harness",
        root / ".config" / "DeepSeek Harness",
        root / ".local" / "share" / "DeepSeek Harness",
        Path("/Applications/DeepSeek Harness.app"),
        root / "Applications" / "DeepSeek Harness.app",
    ])
    if any(_exists(path) for path in desktop):
        evidence.append("桌面")
    return evidence


def _detect_extra_clients(root):
    found = {}
    for key in (CLAUDE, CURSOR, GEMINI, CODEX):
        evidence = []
        if key == GEMINI:
            if (root / CLIENT_CONFIGS[key]).is_file():
                evidence.append("配置文件")
        elif _exists(root / f".{key}") or (key == CLAUDE and _exists(root / CLIENT_CONFIGS[key])):
            evidence.append("配置目录")
        if _which_any([key + ext for ext in ("", ".cmd", ".exe", ".bat")]):
            evidence.append("CLI")
        found[key] = evidence
    base = os.environ.get("LOCALAPPDATA")
    if base and any(_exists(Path(base) / p) for p in ("Programs/cursor", "cursor")):
        found[CURSOR].append("桌面")
    return found


def _codex_skill(home, *, legacy=False, continuation=True, suggest=True, turn_key=True):
    # 0.7 predates both client attribution and the CLI save example.
    return _skill_markdown(home, writable=True, artifact_directory=None, cli_only=True,
                           codex=not legacy, legacy=legacy, continuation=continuation,
                           suggest=suggest and not legacy, turn_key=turn_key).encode()


def _previous_codex_skills(home):
    return (
        _codex_skill(home, legacy=True),
        _codex_skill(home, turn_key=False),
        _codex_skill(home, continuation=False, suggest=False),
        _codex_skill(home, continuation=True, suggest=False),
    )


def _matches_file(path, content):
    return (not path.is_symlink() and path.is_file()
            and path.read_bytes().replace(b"\r\n", b"\n") == content)


def _install_file(path, content, preview, *, upgrade_from=()):
    if path.is_symlink() or path.exists():
        if _matches_file(path, content):
            return "unchanged"
        if not any(_matches_file(path, version) for version in upgrade_from):
            raise ValueError(f"已有不同的配置，未覆盖 {path}")
        if not preview:
            atomic_write(path, content)
        return "upgrade"
    if not preview:
        atomic_write(path, content, immutable=True)
    return "install"


def _configure_extra(key, root, home, artifact, *, preview):
    """Use the same paths and conflict checks for preview and installation."""
    result = dict(writable=True, preview=preview, restart_required=key != CODEX)
    if key == CODEX:
        path = root / ".codex/skills/cloudmem/SKILL.md"
        content = _codex_skill(home)
        action = _install_file(path, content, preview, upgrade_from=_previous_codex_skills(home))
        ok = preview or _matches_file(path, content)
    else:
        path = root / CLIENT_CONFIGS[key]
        result["smart"] = True
        action = configure_agent(path, home, writable=True, artifact_directory=artifact,
                                 preview=preview, smart=True)["status"]
        extra = "unchanged"
        if key == CLAUDE:
            hooks = root / ".claude/settings.json"
            result["hooks_config"] = str(hooks)
            extra = configure_claude_hooks(hooks, home, preview=preview)["status"]
        elif key == CURSOR:
            rule = root / ".cursor/rules/cloudmem.mdc"
            result["rule"] = str(rule)
            extra = _install_file(rule, cursor_rule_markdown(home), preview)
        if extra != "unchanged":
            action = extra
        if not preview:
            info = inspect_agent_config(path, home)
            ok = info.get("status") == "configured" and info.get("smart") is True
            if key == CLAUDE:
                ok = ok and configure_claude_hooks(hooks, home, preview=True)["status"] == "unchanged"
            elif key == CURSOR:
                ok = ok and _matches_file(rule, cursor_rule_markdown(home))
    result.update(config=str(path), action=action, status="preview")
    if not preview:
        result.update(verified=ok, status="configured" if ok else "needs_attention")
    return result


def _verify_read_write(client):
    try:
        # Roll the probe back even on failure, without touching existing memory.
        with closing(client.connect()) as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('_connect_probe', 'ok')")
            row = db.execute("SELECT value FROM meta WHERE name='_connect_probe'").fetchone()
            db.rollback()
        client.recall("CloudMemHealthProbe", compact=True)
        return row == ("ok",)
    except Exception:
        return False


def _build_summary_card(result):
    lines = ["CloudMem 已就绪" if result["ready"] else "CloudMem 部分就绪"]
    connected = []
    for key, info in result["clients"].items():
        if info.get("verified"):
            connected.append(f"{LABELS[key]} 已配置")
        elif info["status"] == "needs_profile":
            lines.append("请先启动一次 DSH，再运行 cloudmem connect。")
    if connected:
        lines.append(" · ".join(connected))
    lines.append("本机记忆读写验证通过" if result["verification"]["read_write"] == "verified"
                 else "本机读写验证失败，请运行 cloudmem doctor。")
    if result["autosync"]["enabled"]:
        lines.append(f'共享目录 {result["autosync"]["directory"]}')
    if connected:
        lines.append("请重启客户端并新建会话。运行 cloudmem ui，在「AI 助手」查看实际调用。")
        lines.append("试试在一个项目中说「请记住，周六十点开场，提前二十分钟到场」。")
        lines.append("然后在另一个 AI 中打开同一项目，问「请查找项目记忆，我几点到场？」")
    return "\n".join([*lines, *result["warnings"]])


def disconnect(home, key, *, dry_run=False, profile=None):
    """Remove only matching user-level registrations created by connect."""
    from .dsh_install import uninstall_patch
    root = Path.home()
    home = Path(home).expanduser().resolve()
    if key not in LABELS:
        raise ValueError("未知客户端")
    paths = []
    if key == DSH:
        base = _resolve_dsh_home(root, None)
        profiles = _dsh_profiles(base)
        if profile is not None:
            if profile not in profiles:
                raise ValueError("请检查 DSH profile")
            profiles = [profile]
        matched = [p for p in profiles if patch_status(base, p, _dsh_patch(home, None))["status"] == "configured"]
        if not matched:
            raise ValueError("没有匹配的 DSH 接入，请检查资料库、解释器及自定义配置")
        for p in matched:
            paths.append(str(base / "profiles" / p / "cordis.patch.yml"))
            if not dry_run:
                uninstall_patch(base, p)
    else:
        # Preflight every file before changing any part of a multi-file client.
        actions = []
        if key != CODEX:
            actions.append((configure_agent, root / CLIENT_CONFIGS[key], dict(writable=True, smart=True)))
        if key == ANTIGRAVITY:
            actions.append((configure_hooks, root / ".gemini/config/hooks.json", {}))
        if key == CLAUDE:
            actions.append((configure_claude_hooks, root / ".claude/settings.json", {}))
        generated = None
        if key == CODEX:
            if codex_hooks_path(root).exists():
                actions.append((configure_codex_hooks, codex_hooks_path(root), {}))
            generated = root / ".codex/skills/cloudmem/SKILL.md"
            content = _codex_skill(home)
        if key == CURSOR:
            generated = root / ".cursor/rules/cloudmem.mdc"
            content = cursor_rule_markdown(home)
        for fn, path, kwargs in actions:
            if fn(path, home, remove=True, preview=True, **kwargs)["status"] == "remove":
                paths.append(str(path))
        if generated and (generated.exists() or generated.is_symlink()):
            if key == CODEX:
                for variant in _previous_codex_skills(home):
                    if _matches_file(generated, variant):
                        content = variant
                        break
            _install_file(generated, content, True)
            paths.append(str(generated))
        if not dry_run:
            for fn, path, kwargs in actions:
                fn(path, home, remove=True, preview=False, **kwargs)
            if generated and str(generated) in paths and _install_file(generated, content, True) == "unchanged":
                generated.unlink()
    return {"client": key, "paths": paths, "preview": dry_run, "restart_required": bool(paths)}


def _antigravity_target(workspace, root):
    if workspace is not None:
        agents = workspace / ".agents"
        return {
            "scope": "workspace",
            "workspace": str(workspace),
            "label": f"Antigravity 工作区 {workspace}",
            "mcp_config": agents / "mcp_config.json",
            "hooks": agents / "hooks.json",
        }
    config = root / ".gemini" / "config"
    return {
        "scope": "global",
        "workspace": None,
        "label": "Antigravity 用户配置",
        "mcp_config": config / "mcp_config.json",
        "hooks": config / "hooks.json",
    }


def _dsh_patch(home, artifact_directory):
    plugin = Path(__file__).with_name("dsh-plugin.mjs").resolve().as_uri()
    config = {"home": str(home.resolve()), "python": sys.executable, "smart": True}
    if artifact_directory is not None:
        config["artifactDirectory"] = str(Path(artifact_directory).resolve())
    return [{"insert": [{"id": "cloudmem", "name": plugin, "config": config}]}]


def _dsh_registration(dsh_home, profile):
    """Return the current CloudMem entry, if any, without printing other profile settings."""
    try:
        import yaml
    except ImportError:
        return None
    target = dsh_home / "profiles" / profile / "cordis.patch.yml"
    if not target.is_file():
        return None
    try:
        root = yaml.safe_load(target.read_bytes())
    except (OSError, ValueError, yaml.YAMLError):
        return None
    if not isinstance(root, list):
        return None
    for item in root:
        if not isinstance(item, dict):
            continue
        inserts = item.get("insert")
        if not isinstance(inserts, list):
            continue
        for entry in inserts:
            if isinstance(entry, dict) and entry.get("id") == "cloudmem":
                return entry
    return None


def _config_directory(normalized):
    if normalized.get("provider") != "directory":
        return None
    root = normalized.get("options", {}).get("root")
    if not isinstance(root, str) or not root:
        return None
    return Path(root).expanduser().resolve()


def _check_shared_location(home, shared):
    if shared == home or home.is_relative_to(shared) or shared.is_relative_to(home):
        raise ValueError("共享目录必须是资料库之外的独立专用目录")


def _read_stdin_line(timeout=0.4):
    stream = sys.stdin
    if stream is None:
        return ""
    try:
        if stream.isatty():
            return stream.readline()
    except (OSError, ValueError):
        return ""
    if os.name == "nt":
        import ctypes
        import msvcrt

        try:
            handle = msvcrt.get_osfhandle(stream.fileno())
            file_type = ctypes.windll.kernel32.GetFileType(ctypes.c_void_p(handle))
            if file_type == 2:
                return stream.readline()
            if file_type == 3:
                available = ctypes.c_ulong(0)
                deadline = time.monotonic() + timeout
                while True:
                    ok = ctypes.windll.kernel32.PeekNamedPipe(
                        ctypes.c_void_p(handle), None, 0, None, ctypes.byref(available), None,
                    )
                    if not ok:
                        return ""
                    if available.value > 0:
                        break
                    if time.monotonic() >= deadline:
                        return ""
                    time.sleep(0.02)
            return stream.readline()
        except (OSError, ValueError, AttributeError, ImportError):
            return ""
    import select

    try:
        ready, _, _ = select.select([stream], [], [], timeout)
    except (OSError, ValueError):
        return ""
    if not ready:
        return ""
    try:
        return stream.readline()
    except (OSError, ValueError):
        return ""


def _confirm(message):
    sys.stderr.write(message)
    sys.stderr.flush()
    answer = _read_stdin_line().strip().casefold()
    return answer in {"y", "yes", "是", "同意", "确认", "继续", "1"}


def _verify_antigravity(target, home):
    info = inspect_agent_config(target["mcp_config"], home, hooks_path=target["hooks"])
    ok = (info.get("status") == "configured" and info.get("writable") is True
          and info.get("smart") is True and info.get("hooks") == "configured")
    return info, ok


def _library_report(home, *, dry_run, initialized, policy, policy_source, paused):
    report = {
        "home": str(home),
        "status": "preview" if dry_run else "ready",
        "initialized": bool(initialized),
        "preview": dry_run,
        "policy": policy,
        "policy_source": policy_source,
        "paused": paused,
    }
    if not dry_run and initialized:
        config = normalize_config(read_json(home / "config.json"))
        client = CloudMem(home)
        report.update(client.status())
        report["provider"] = config["provider"]
    elif initialized:
        try:
            config = normalize_config(read_json(home / "config.json"))
            report["provider"] = config["provider"]
        except (OSError, ValueError, TypeError):
            report["provider"] = None
    return report


def _base_result(home, *, dry_run, mcp_ok, discovery, wanted_directory):
    return {
        "home": str(home),
        "python": sys.executable,
        "version": __version__,
        "dry_run": dry_run,
        "mcp_available": mcp_ok,
        "discovery": discovery,
        "directory": wanted_directory,
        "warnings": [],
        "limitations": list(LIMITATIONS),
        "handoff": HANDOFF,
        "try_it": HANDOFF,
    }


def connect(
    home,
    *,
    clients=(),
    workspaces=(),
    dsh_home=None,
    profile=None,
    headless=False,
    headless_config=None,
    directory=None,
    yes=False,
    dry_run=False,
    artifact_directory=None,
):
    home = Path(home).expanduser().resolve()
    requested = _flatten_clients(clients)
    workspaces = _normalize_workspaces(workspaces)
    explicit_dsh = bool(profile or headless or dsh_home is not None or headless_config is not None)
    root = Path.home()
    project_workspaces = []
    for workspace in workspaces:
        if (workspace / ".agents").exists():
            project_workspaces.append(workspace)
        elif (workspace / ".gemini").exists() or (workspace / ".dsh").exists():
            root = workspace
        else:
            project_workspaces.append(workspace)

    if headless_config is not None:
        config_path = Path(headless_config).expanduser().resolve()
        if config_path.is_file():
            if (config_path.parent / "cordis.yml").is_file():
                dsh_home = dsh_home or config_path.parent.parent.parent
                profile = profile or config_path.parent.name
            else:
                raise ValueError("--headless-config 需要 DSH 配置目录或 profile 目录")
        elif _exists(config_path):
            if (config_path / "cordis.yml").is_file():
                dsh_home = dsh_home or config_path.parent.parent
                profile = profile or config_path.name
            else:
                dsh_home = dsh_home or config_path
                if not profile and not headless:
                    headless = True
        else:
            dsh_home = dsh_home or config_path
            if not profile and not headless:
                headless = True
        explicit_dsh = True

    artifact = None
    if artifact_directory is not None:
        artifact = Path(artifact_directory).expanduser().resolve()
        if not artifact.is_dir():
            raise ValueError("附件目录必须是已存在的目录")

    antigravity_allowed = not requested or ANTIGRAVITY in requested
    dsh_allowed = not requested or DSH in requested or explicit_dsh

    ag_evidence = _detect_antigravity(root) if antigravity_allowed else []
    ag_targets = []
    if antigravity_allowed:
        if project_workspaces:
            ag_targets = [_antigravity_target(workspace, root) for workspace in project_workspaces]
        elif ag_evidence or (requested and ANTIGRAVITY in requested):
            ag_targets = [_antigravity_target(None, root)]

    if project_workspaces and ag_targets:
        # A global server can shadow a workspace server with the same name.
        other = _antigravity_target(None, root)
        for config, nested in ((other["mcp_config"], True), (other["hooks"], False)):
            if config.is_file():
                raw = read_json(config)
                if "cloudmem" in (raw.get("mcpServers", {}) if nested else raw):
                    raise ValueError("已有全局 CloudMem 接入，可能覆盖工作区配置。请复用全局接入或使用独立的用户环境。")
    dsh_home_path = _resolve_dsh_home(root, dsh_home)
    dsh_profiles = _dsh_profiles(dsh_home_path)
    dsh_evidence = _detect_dsh(root, dsh_home_path, dsh_profiles) if dsh_allowed else []
    requested_profile = profile or ("headless" if headless else None)
    if requested_profile is not None and not PROFILE_NAME.fullmatch(requested_profile):
        raise ValueError(f"无效的 DSH profile 名称：{requested_profile}")
    dsh_target = None
    dsh_reason = None
    if dsh_allowed:
        if requested_profile:
            if requested_profile not in dsh_profiles:
                raise ValueError(
                    f"找不到 DSH profile：{requested_profile}，请先启动该 profile 或指定 --dsh-home")
            dsh_target = {"profile": requested_profile, "dsh_home": dsh_home_path}
        elif dsh_profiles:
            chosen = next((name for name in ("desktop", "web") if name in dsh_profiles),
                          dsh_profiles[0])
            dsh_target = {"profile": chosen, "dsh_home": dsh_home_path}
        elif explicit_dsh or (requested and DSH in requested):
            raise ValueError("找不到 DSH profile，请先启动 DSH 或指定 --dsh-home/--profile")
        elif dsh_evidence:
            dsh_reason = "needs_profile"

    discovery = {
        ANTIGRAVITY: {
            "detected": bool(ag_evidence) or bool(ag_targets),
            "evidence": ag_evidence,
            "targets": [target["label"] for target in ag_targets],
        },
        DSH: {
            "detected": bool(dsh_evidence) or bool(dsh_target),
            "evidence": dsh_evidence,
            "dsh_home": str(dsh_home_path),
            "profiles": dsh_profiles,
            "profile": dsh_target["profile"] if dsh_target else requested_profile,
            "reason": dsh_reason,
        },
    }
    extra_targets = []
    for key, evidence in _detect_extra_clients(root).items():
        if key in requested or (not requested and evidence):
            discovery[key] = {"detected": bool(evidence), "evidence": evidence}
            extra_targets.append(key)

    mcp_ok = mcp_available()
    shared = Path(directory).expanduser().resolve() if directory is not None else None
    wanted_directory = str(shared) if shared is not None else None
    result = _base_result(home, dry_run=dry_run, mcp_ok=mcp_ok, discovery=discovery,
                          wanted_directory=wanted_directory)
    warnings = result["warnings"]

    existing_config_path = home / "config.json"
    existing_index = home / "index.db"
    autosync_path = home / AUTOSYNC_FILE
    memory_path = home / "memory.json"
    pause_path = home / PAUSE_FILE
    has_config = _exists(existing_config_path)
    has_index = _exists(existing_index)
    library_exists = (has_config or has_index or _exists(home / "outbox")
                      or _exists(home / "attachments") or _exists(home / "candidates.db"))
    paused = _exists(pause_path)
    existing_autosync = None
    if autosync_path.is_symlink():
        raise ValueError("autosync.json 不能是符号链接")
    if _exists(autosync_path):
        try:
            existing_autosync = read_json(autosync_path)
        except (OSError, ValueError, TypeError) as error:
            raise ValueError("已有 autosync.json 无法读取，请先手动检查") from error
        if (not isinstance(existing_autosync, dict) or set(existing_autosync) != {"directory"}
                or not isinstance(existing_autosync.get("directory"), str)
                or not Path(existing_autosync["directory"]).is_absolute()):
            raise ValueError("已有 autosync.json 内容无效，请先手动检查")

    if not ag_targets and not dsh_target and not extra_targets and shared is None:
        needs_profile = dsh_reason == "needs_profile"
        result.update(
            status="needs_profile" if needs_profile else "no_clients",
            ready=False, restart_required=False, restart_clients=[], restart_instructions=[],
            clients=_client_map([], [], dsh_reason, None),
            autosync={"status": "not_requested", "enabled": False, "directory": None},
            library={"home": str(home), "initialized": library_exists, "paused": paused, "preview": dry_run},
            verification={"host_loaded": "not_tested", "host_session": "not_tested", "ready": False},
            message=("发现 DSH 但未找到可用 profile；请先启动一次 DSH 或指定 --profile/--dsh-home。"
                     if needs_profile else "未发现可接入的客户端，请用 --client 指定。"))
        return result

    # Preflight every target before creating a library or writing any configuration.
    ag_plans = []
    for target in ag_targets:
        try:
            mcp_preview = configure_agent(
                target["mcp_config"], home, writable=True, artifact_directory=artifact,
                remove=False, preview=True, smart=True,
            )
            hooks_preview = configure_hooks(target["hooks"], home, remove=False, preview=True)
        except (OSError, ValueError) as error:
            raise ValueError(f"antigravity 配置失败，{error}") from error
        ag_plans.append((target, mcp_preview, hooks_preview))

    dsh_patch = None
    dsh_preview = None
    yaml_ok = find_spec("yaml") is not None
    if dsh_target:
        dsh_patch = _dsh_patch(home, artifact)
        if yaml_ok:
            try:
                dsh_preview = install_patch(
                    dsh_target["dsh_home"], dsh_target["profile"], dsh_patch, preview=True)
            except (OSError, ValueError) as error:
                raise ValueError(f"dsh 配置失败，{error}") from error
            existing_entry = _dsh_registration(dsh_target["dsh_home"], dsh_target["profile"])
            if isinstance(existing_entry, dict) and isinstance(existing_entry.get("config"), dict):
                existing_home = existing_entry["config"].get("home")
                if (isinstance(existing_home, str) and existing_home
                        and Path(existing_home).expanduser().resolve() != home):
                    raise ValueError(
                        "dsh 配置失败，现有 profile 的 cloudmem 指向其他资料库，"
                        "请先用 dsh-uninstall 移除或使用原来的 --home")
        else:
            dsh_preview = {"status": "needs_dependency", "preview": True}

    extra_plans = {key: _configure_extra(key, root, home, artifact, preview=True) for key in extra_targets}
    needs_mcp = bool(ag_plans or any(k in extra_plans for k in (CLAUDE, CURSOR, GEMINI)))
    blockers = []
    if needs_mcp and not mcp_ok:
        blockers.append(
            '接入 MCP 客户端需要 MCP 依赖，请运行 "'
            f'{sys.executable}" -m pip install "mcp>=1.26,<2"')
    if dsh_target and not yaml_ok:
        blockers.append(
            'DSH 配置需要 PyYAML，请运行 "'
            f'{sys.executable}" -m pip install .[dsh]"')
    if blockers and not dry_run:
        raise ValueError("；".join(blockers))
    if blockers:
        warnings.extend(blockers)

    existing_config = None
    if has_config:
        try:
            existing_config = normalize_config(read_json(existing_config_path))
        except (OSError, ValueError, TypeError) as error:
            raise ValueError("已有资料库配置无法读取，请先手动检查") from error
    elif has_index:
        raise ValueError("已有索引但缺少 config.json，请恢复原配置或使用新的 --home")

    def _validate_shared_target(folder):
        if _exists(folder):
            try:
                entries = list(folder.iterdir())
            except OSError as error:
                raise ValueError("无法读取共享目录，未写入配置") from error
            marker = folder / ".cloudmem-directory.json"
            if entries and (marker.is_symlink() or not marker.is_file()
                            or read_json(marker) != {"cloudmem": 1}):
                raise ValueError("共享目录不是空的专用目录，请选择空目录或由 CloudMem 创建的共享目录")

    upgrading_local_library = False
    if shared is not None:
        if paused:
            raise ValueError("自动同步已暂停，请先运行 cloudmem resume 后再绑定目录")
        _check_shared_location(home, shared)
        if _exists(shared) and not shared.is_dir():
            raise ValueError("共享目录路径不是目录")
        if library_exists:
            default_local_dir = (home / "library").resolve()
            current_dir = _config_directory(existing_config) if has_config else None
            if has_config and existing_autosync is not None:
                if (current_dir != shared
                        or Path(existing_autosync["directory"]).expanduser().resolve() != shared):
                    raise ValueError("已有资料库已绑定其他存储或自动同步目录，不能自动更换；请使用新的 --home")
                autosync_plan = {"status": "unchanged", "directory": str(shared)}
            elif has_config and existing_autosync is None and current_dir == default_local_dir:
                _validate_shared_target(shared)
                upgrading_local_library = True
                autosync_plan = {"status": "upgrade", "directory": str(shared)}
            else:
                raise ValueError("已有资料库已绑定其他存储，不能自动迁移；请使用新的 --home 创建新库")
        else:
            if _exists(home):
                try:
                    existing_names = {item.name for item in home.iterdir()}
                except OSError as error:
                    raise ValueError("无法读取资料库目录，未写入配置") from error
                if existing_names - {"memory.json", PAUSE_FILE}:
                    raise ValueError(
                        "资料库目录不是全新的空库，不能用 --directory 自动绑定；请使用新的 --home 创建新库")
            _validate_shared_target(shared)
            if existing_autosync is not None:
                if Path(existing_autosync["directory"]).expanduser().resolve() != shared:
                    raise ValueError("已有 autosync.json 指向其他目录，请先手动检查")
                autosync_plan = {"status": "unchanged", "directory": str(shared)}
            else:
                autosync_plan = {"status": "install", "directory": str(shared)}
    else:
        if existing_autosync is not None:
            autosync_plan = {
                "status": "existing",
                "directory": str(Path(existing_autosync["directory"]).expanduser().resolve()),
            }
        else:
            autosync_plan = {"status": "not_requested", "directory": None}

    if _exists(memory_path):
        try:
            planned_policy = read_policy(home)
            policy_source = "existing"
        except (OSError, ValueError, TypeError) as error:
            raise ValueError("已有 memory.json 无法解析，请先手动检查") from error
        if planned_policy["mode"] != "manual":
            warnings.append(
                "沿用原有记忆设置，模型提炼的内容仍需在待审核中确认。")
    else:
        planned_policy = {"mode": "auto", "recall": True, "kinds": list(KINDS)}
        policy_source = "default"
    if paused:
        warnings.append("资料库当前处于暂停状态；运行 cloudmem resume 恢复自动记忆与自动同步。")

    # One concise authorization prompt, unless this is an explicitly pre-authorized Agent.
    authorized = bool(yes)
    if not dry_run and not yes:
        lines = ["CloudMem 将修改以下本机配置（需要你的明确授权）："]
        for target in ag_targets:
            lines.append(
                f"- Antigravity（{target['scope']}）：写入可写 MCP 配置和智能记忆钩子；"
                "可保存、同步与删除，相关记忆将提供给当前模型。")
        if dsh_target:
            lines.append(
                f"- DeepSeek Harness（DSH profile：{dsh_target['profile']}）：写入智能 DSH 插件；"
                "可保存、同步与删除，相关记忆将提供给当前模型。")
        for key in extra_plans:
            adapter = "CLI Skill" if key == CODEX else "可写 MCP"
            lines.append(f"- {LABELS[key]}：安装 {adapter}，可读取、保存、同步与删除记忆。")
        if upgrading_local_library:
            lines.append(f"- 将本机已有记录和附件同步至共享目录 {shared}（仅本机私密项目不会上传）。")
        elif shared is not None or existing_autosync:
            folder = shared or existing_autosync["directory"]
            lines.append(f"- 授权将新自动记忆写入共享目录 {folder}，并从中读取其他设备的记录。")
        else:
            lines.append(f"- 使用资料库：{home}。")
        if artifact or ag_targets or dsh_target or extra_plans.keys() - {CODEX}:
            lines.append(f"- 可归档产出文件，范围为 {artifact or '客户端进程的工作目录'}。")
        lines.append("确认继续？输入 y 同意，其他输入取消：")
        authorized = _confirm("\n".join(lines) + "\n")
        if not authorized:
            raise ValueError("未获得授权，未写入任何配置或资料库")

    result["authorized"] = authorized
    result["autosync"] = {
        "enabled": shared is not None or existing_autosync is not None,
        "directory": autosync_plan["directory"],
        "status": autosync_plan["status"],
        "file": str(autosync_path),
        "preview": dry_run,
    }

    if dry_run:
        ag_results = []
        for target, mcp_preview, hooks_preview in ag_plans:
            action = "unchanged" if (mcp_preview["status"] == "unchanged"
                                     and hooks_preview["status"] == "unchanged") else "install"
            ag_results.append({
                "status": "preview",
                "action": action,
                "scope": target["scope"],
                "workspace": target["workspace"],
                "label": target["label"],
                "config": str(target["mcp_config"]),
                "mcp_config": str(target["mcp_config"]),
                "hooks_config": str(target["hooks"]),
                "hooks": {
                    "config": str(target["hooks"]),
                    "status": hooks_preview["status"],
                    "preview": True,
                    "writable": True,
                    "smart": True,
                },
                "writable": True,
                "smart": True,
                "preview": True,
                "mcp_available": mcp_ok,
                "restart_required": True,
                "restart_hint": "请完全退出并重启 Antigravity（CLI/桌面），再新建会话。",
            })
        dsh_results = []
        if dsh_target:
            dsh_status = "preview" if yaml_ok else "blocked"
            dsh_action = "preview" if yaml_ok else "blocked"
            if yaml_ok and dsh_preview and dsh_preview.get("status") == "unchanged":
                dsh_action = "unchanged"
            dsh_results.append({
                "status": dsh_status,
                "action": dsh_action,
                "profile": dsh_target["profile"],
                "dsh_home": str(dsh_target["dsh_home"]),
                "patch": str(dsh_target["dsh_home"] / "profiles" / dsh_target["profile"]
                             / "cordis.patch.yml"),
                "smart": True,
                "writable": True,
                "preview": True,
                "yaml_available": yaml_ok,
                "restart_required": True,
                "restart_hint": "请从原入口重启 DeepSeek Harness（DSH），再新建会话。",
            })
        all_clients_preview = _client_map(ag_results, dsh_results, dsh_reason, dsh_target, extra_plans)
        result.update(
            status="preview",
            ready=False,
            would_be_ready=not blockers and not paused,
            clients=all_clients_preview,
            library={"home": str(home), "status": "preview", "initialized": library_exists,
                     "preview": True, "provider": (existing_config or {}).get("provider"),
                     "policy": planned_policy, "policy_source": policy_source, "paused": paused},
            restart_required=bool(ag_results or dsh_results or any(k != CODEX for k in extra_plans)),
            restart_clients=_restart_keys(ag_results, dsh_results, extra_plans),
            restart_instructions=_restart_lines(ag_results, dsh_results, extra_plans),
            message="预览完成：未写入任何文件、未创建资料库或共享目录。确认后去掉 --dry-run 执行。",
        )
        result["verification"] = {
            "config": "preview",
            "library": "preview",
            "autosync": "preview" if shared is not None else ("existing" if existing_autosync else "not_requested"),
            "mcp_dependency": "available" if mcp_ok else ("missing" if needs_mcp else "not_needed"),
            "yaml_dependency": "available" if yaml_ok else ("missing" if dsh_target else "not_needed"),
            "host_loaded": "not_tested",
            "host_session": "not_tested",
            "ready": False,
        }
        if needs_mcp and not mcp_ok:
            result["next_argv"] = [sys.executable, "-m", "pip", "install", "mcp>=1.26,<2"]
        elif dsh_target and not yaml_ok:
            result["next_argv"] = [sys.executable, "-m", "pip", "install", ".[dsh]"]
        else:
            result["next_argv"] = [sys.executable, "-m", "cloudmem", "--home", str(home),
                                   "connect", "--yes"]
        return result

    # Apply after all conflict and dependency checks passed and consent was granted.
    from .cli import setup_local

    try:
        if shared is not None:
            shared.mkdir(parents=True, exist_ok=True)
            if upgrading_local_library:
                promote_local_to_shared(CloudMem(home), shared)
                library_client = CloudMem(home)
            else:
                if not has_config:
                    library_client = setup_local(home, shared)
                else:
                    library_client = CloudMem(home)
                marker = shared / ".cloudmem-directory.json"
                if not marker.exists():
                    atomic_write(marker, json_bytes({"cloudmem": 1}))
                expected_autosync = json_bytes({"directory": str(shared)})
                if not autosync_path.exists() or autosync_path.read_bytes() != expected_autosync:
                    atomic_write(autosync_path, expected_autosync)
                if not has_config:
                    # Record consent before fetching existing records into a new home.
                    _meta_set(library_client, AUTOSYNC_DIR, str(shared))
                library_client.sync(pull_only=True)
        else:
            if has_config:
                library_client = CloudMem(home)
            else:
                library_client = setup_local(home)
        current_policy = read_policy(home)
    except (OSError, ValueError, TypeError) as error:
        raise ValueError(f"资料库初始化或配置失败，{error}") from error

    ag_results = []
    for target, _, _ in ag_plans:
        try:
            mcp_result = configure_agent(
                target["mcp_config"], home, writable=True, artifact_directory=artifact,
                remove=False, preview=False, smart=True,
            )
            hooks_result = configure_hooks(target["hooks"], home, remove=False, preview=False)
        except (OSError, ValueError) as error:
            raise ValueError(f"antigravity 配置失败，{error}") from error
        action = "unchanged" if (mcp_result["status"] == "unchanged"
                                 and hooks_result["status"] == "unchanged") else "install"
        info, verified = _verify_antigravity(target, home)
        ag_results.append({
            "status": "configured" if verified else "needs_attention",
            "action": action,
            "verified": verified,
            "scope": target["scope"],
            "workspace": target["workspace"],
            "label": target["label"],
            "config": str(target["mcp_config"]),
            "mcp_config": str(target["mcp_config"]),
            "hooks_config": str(target["hooks"]),
            "hooks": {
                "config": str(target["hooks"]),
                "status": hooks_result["status"],
                "verified": info.get("hooks") == "configured",
                "preview": False,
                "writable": True,
                "smart": True,
            },
            "writable": info.get("writable", True),
            "smart": info.get("smart", True),
            "preview": False,
            "mcp_available": mcp_ok,
            "restart_required": True,
            "restart_hint": "请完全退出并重启 Antigravity（CLI/桌面），再新建会话。",
        })

    dsh_results = []
    if dsh_target:
        target_path = (dsh_target["dsh_home"] / "profiles" / dsh_target["profile"]
                       / "cordis.patch.yml")
        before = target_path.read_bytes() if target_path.exists() else None
        try:
            install_patch(dsh_target["dsh_home"], dsh_target["profile"], dsh_patch)
        except (OSError, ValueError) as error:
            raise ValueError(f"dsh 配置失败，{error}") from error
        after = target_path.read_bytes() if target_path.exists() else None
        info = patch_status(dsh_target["dsh_home"], dsh_target["profile"], expected=dsh_patch)
        plugin_exists = Path(__file__).with_name("dsh-plugin.mjs").is_file()
        verified = info.get("status") == "configured" and plugin_exists
        dsh_results.append({
            "status": "configured" if verified else "needs_attention",
            "action": "unchanged" if before == after else "install",
            "verified": verified,
            "profile": dsh_target["profile"],
            "dsh_home": str(dsh_target["dsh_home"]),
            "patch": str(target_path),
            "smart": True,
            "writable": True,
            "preview": False,
            "yaml_available": yaml_ok,
            "plugin_available": plugin_exists,
            "restart_required": True,
            "restart_hint": "请从原入口重启 DeepSeek Harness（DSH），再新建会话。",
        })

    extra_results = {key: _configure_extra(key, root, home, artifact, preview=False) for key in extra_targets}

    autosync_verified = True
    if shared is not None:
        try:
            saved = read_json(autosync_path)
            autosync_verified = (isinstance(saved, dict)
                                 and saved.get("directory") == str(shared)
                                 and _config_directory(normalize_config(read_json(existing_config_path))) == shared)
        except (OSError, ValueError, TypeError):
            autosync_verified = False
        if not autosync_verified:
            warnings.append("autosync.json 或资料库后端回读不一致，请运行 cloudmem doctor 检查。")

    library_ok = _exists(existing_config_path)
    rw_verified = _verify_read_write(library_client) if library_ok else False
    clients = _client_map(ag_results, dsh_results, dsh_reason, dsh_target, extra_results)
    all_client_items = ag_results + dsh_results + list(extra_results.values())
    all_verified = all(item.get("verified") for item in all_client_items)
    if not all_client_items:
        warnings.append("未发现或未指定可接入的客户端；仅完成了资料库/自动同步配置。")
    if not all_verified:
        warnings.append("部分客户端配置回读未通过，请运行 cloudmem doctor 检查。")
    ready = bool(library_ok and rw_verified and autosync_verified and all_verified and not paused)
    restart_keys = _restart_keys(ag_results, dsh_results, extra_results)
    result.update(
        status="ready" if ready else "partial",
        ready=ready,
        clients=clients,
        library=_library_report(
            home, dry_run=False, initialized=True, policy=current_policy,
            policy_source=policy_source, paused=paused),
        restart_required=bool(restart_keys),
        restart_clients=restart_keys,
        restart_instructions=_restart_lines(ag_results, dsh_results, extra_results),
        message=("接入配置已写入并通过读写验证；请按提示重启已打开的客户端后即可直接使用。"
                 if ready else "配置已部分完成，请查看 warnings 与 verification 后处理。"),
    )
    if ready and not all_client_items:
        result["message"] = "资料库已配置并通过读写验证。尚未连接 AI，请先启动一次客户端，然后重新运行 cloudmem connect。"
    result["verification"] = {
        "config": "verified" if all_verified else "failed",
        "library": "verified" if library_ok else "failed",
        "read_write": "verified" if rw_verified else "failed",
        "autosync": ("verified" if autosync_verified else "failed") if shared is not None
        else ("existing" if existing_autosync else "not_requested"),
        "mcp_dependency": "available" if mcp_ok else "not_needed",
        "yaml_dependency": "available" if yaml_ok else ("missing" if dsh_target else "not_needed"),
        "host_loaded": "not_tested",
        "host_session": "not_tested",
        "ready": ready,
    }
    result["summary_card"] = _build_summary_card(result)
    result["next_argv"] = [sys.executable, "-m", "cloudmem", "--home", str(home), "doctor"]
    return result


def _client_map(ag_results, dsh_results, dsh_reason, dsh_target, extra_results=None):
    clients = {}
    if ag_results:
        first = dict(ag_results[0])
        first["targets"] = ag_results
        clients[ANTIGRAVITY] = first
    if dsh_results:
        clients[DSH] = dsh_results[0]
    elif dsh_target is None and dsh_reason == "needs_profile":
        clients[DSH] = {
            "status": "needs_profile",
            "action": "skipped",
            "profile": None,
            "reason": "在 DSH 配置目录中未找到带 cordis.yml 的 profile；请先启动一次 DSH 或指定 --profile。",
            "preview": True,
            "restart_required": False,
        }
    clients.update(extra_results or {})
    return clients


def _restart_keys(ag_results, dsh_results, extra_results=None):
    keys = []
    if ag_results:
        keys.append(ANTIGRAVITY)
    if dsh_results:
        keys.append(DSH)
    for key, val in (extra_results or {}).items():
        if val.get("restart_required"):
            keys.append(key)
    return keys


def _restart_lines(ag_results, dsh_results, extra_results=None):
    lines = []
    if ag_results:
        lines.append("Antigravity：请完全退出并重启 Antigravity（CLI/桌面），再新建会话。")
    if dsh_results:
        lines.append("DeepSeek Harness（DSH）：请从原入口重启 DeepSeek Harness（DSH），再新建会话。")
    for key, val in (extra_results or {}).items():
        if val.get("restart_required"):
            lines.append(f"{LABELS.get(key, key)}：请重启客户端或开启新会话使配置生效。")
    return lines


def _read_pause_state(home):
    path = home / PAUSE_FILE
    try:
        data = read_json(path)
    except (OSError, ValueError, TypeError) as error:
        raise ValueError("暂停状态文件损坏，请手动检查后再恢复") from error
    if not isinstance(data, dict) or data.get("paused") is not True:
        raise ValueError("暂停状态文件无效，请手动检查后再恢复")
    return data


def pause(home, *, dry_run=False):
    home = Path(home).expanduser().resolve()
    if not _exists(home):
        raise ValueError("找不到资料库，请先运行 cloudmem connect 或 setup")
    state_path = home / PAUSE_FILE
    if _exists(state_path):
        _read_pause_state(home)
        return {
            "status": "paused",
            "home": str(home),
            "changed": False,
            "paused": True,
            "dry_run": dry_run,
            "message": "CloudMem 已处于暂停状态；运行 cloudmem resume 恢复。",
        }
    memory_path = home / "memory.json"
    memory_raw = memory_path.read_bytes() if memory_path.exists() else None
    try:
        current_policy = read_policy(home)
    except (OSError, ValueError, TypeError) as error:
        raise ValueError("已有记忆策略无法读取，未修改") from error
    autosync_path = home / AUTOSYNC_FILE
    autosync_raw = autosync_path.read_bytes() if autosync_path.exists() else None
    if autosync_raw is not None:
        try:
            saved = json.loads(autosync_raw)
        except (ValueError, TypeError) as error:
            raise ValueError("autosync.json 无法解析，未暂停") from error
        if not isinstance(saved, dict) or not isinstance(saved.get("directory"), str):
            raise ValueError("autosync.json 内容无效，未暂停")
    if dry_run:
        return {
            "status": "preview",
            "home": str(home),
            "changed": False,
            "paused": True,
            "dry_run": True,
            "memory_mode": "manual",
            "autosync_paused": autosync_raw is not None,
            "message": "预览：将暂停自动记忆与自动同步，未修改任何文件。",
        }
    try:
        memory_text = memory_raw.decode("utf-8") if memory_raw is not None else None
        autosync_text = autosync_raw.decode("utf-8") if autosync_raw is not None else None
    except UnicodeDecodeError as error:
        raise ValueError("本地配置文件编码无效，未暂停") from error
    state = {
        "version": 1,
        "paused": True,
        "memory_present": memory_raw is not None,
        "memory_raw": memory_text,
        "policy": current_policy,
        "autosync_raw": autosync_text,
    }
    atomic_write(state_path, json_bytes(state))
    set_policy(home, "manual", False, current_policy["kinds"])
    if autosync_raw is not None:
        autosync_path.unlink()
    return {
        "status": "paused",
        "home": str(home),
        "changed": True,
        "paused": True,
        "dry_run": False,
        "memory_mode": "manual",
        "autosync_paused": autosync_raw is not None,
        "message": "已暂停自动记忆与自动同步；手动工具和资料库保留。运行 cloudmem resume 恢复。",
    }


def resume(home, *, dry_run=False):
    home = Path(home).expanduser().resolve()
    state_path = home / PAUSE_FILE
    if not _exists(state_path):
        return {
            "status": "active",
            "home": str(home),
            "changed": False,
            "paused": False,
            "dry_run": dry_run,
            "message": "CloudMem 当前未暂停。",
        }
    state = _read_pause_state(home)
    memory_path = home / "memory.json"
    autosync_path = home / AUTOSYNC_FILE
    policy = state.get("policy")
    if (not isinstance(policy, dict) or not isinstance(policy.get("recall"), bool)
            or not isinstance(policy.get("kinds"), list)):
        raise ValueError("暂停状态文件无效，请手动检查后再恢复")
    memory_present = state.get("memory_present") is True
    memory_raw = state.get("memory_raw")
    if memory_present and not isinstance(memory_raw, str):
        raise ValueError("暂停状态文件无效，请手动检查后再恢复")
    if _exists(memory_path):
        try:
            current = read_policy(home)
        except (OSError, ValueError, TypeError) as error:
            raise ValueError("暂停期间 memory.json 已变化，请手动检查后再恢复") from error
        expected = {"mode": "manual", "recall": False, "kinds": policy["kinds"]}
        if current != expected:
            raise ValueError("暂停期间记忆策略已被修改，未自动覆盖；请手动检查 memory.json")
    autosync_raw = state.get("autosync_raw")
    if autosync_raw is not None and not isinstance(autosync_raw, str):
        raise ValueError("暂停状态文件无效，请手动检查后再恢复")
    if autosync_raw is not None and _exists(autosync_path):
        raise ValueError("暂停期间 autosync.json 已存在，未自动覆盖；请手动检查")
    if dry_run:
        return {
            "status": "preview",
            "home": str(home),
            "changed": False,
            "paused": False,
            "dry_run": True,
            "autosync_restored": autosync_raw is not None,
            "message": "预览：将恢复暂停前的记忆策略与自动同步配置，未修改任何文件。",
        }
    if memory_present:
        atomic_write(memory_path, memory_raw.encode("utf-8"))
    else:
        memory_path.unlink(missing_ok=True)
    if autosync_raw is not None:
        atomic_write(autosync_path, autosync_raw.encode("utf-8"))
    state_path.unlink(missing_ok=True)
    return {
        "status": "resumed",
        "home": str(home),
        "changed": True,
        "paused": False,
        "dry_run": False,
        "autosync_restored": autosync_raw is not None,
        "message": "已恢复暂停前的记忆策略与自动同步配置；请重启正在运行的客户端或新建会话。",
    }
