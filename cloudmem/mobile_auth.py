"""Personal authorization through the official CLI."""

from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit


def authorization_result(response):
    safe = {}
    pending = [response]
    while pending:
        value = pending.pop()
        if not isinstance(value, dict):
            continue
        for key, item in value.items():
            if isinstance(item, dict):
                pending.append(item)
            elif key == "authPageUrl" and isinstance(item, str):
                url = urlsplit(item)
                if url.scheme == "https" and url.hostname and not url.username and not url.password and not re.search(r"[\r\n]", item):
                    safe["authorization_url"] = item
            elif key in {"code", "status", "state", "authState"} and isinstance(item, (str, int)):
                if re.fullmatch(r"[A-Za-z0-9_-]{1,50}", str(item)):
                    safe.setdefault(key, item)
            elif key == "ok" and isinstance(item, bool):
                safe.setdefault(key, item)
    return safe


def require_mobile_dependencies():
    if any(find_spec(name) is None for name in ("requests", "Crypto", "keyring")):
        raise OSError('请先用 mobile 选项安装 CloudMem（在源码目录运行 python -m pip install ".[mobile]"）')


def run_component(skill_root: Path, domain: str, action: str, profile: str | None, *params, host_scope=False):
    """Use the official generic host identity only inside the connector subprocess."""
    if domain not in {"auth", "files", "agent", "operation"}:
        raise ValueError("未知的移动云盘命令域")
    skill_root = skill_root.resolve()
    entry = skill_root / "scripts" / f"cm_cloud_{domain}_api.py"
    if not entry.is_file():
        raise ValueError("找不到中移互联网官方云盘技能的 CLI，请提供解压后的技能目录")
    args = [sys.executable, "-B", str(entry), action, *params, "--format", "json"]
    if profile:
        args.extend(["--profile", profile])
    env = os.environ.copy()
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    if not host_scope:
        env["CMCLOUD_AGENT_CODE"] = "other"
    try:
        result = subprocess.run(args, cwd=skill_root, capture_output=True, timeout=90 if domain == "auth" else 360,
                                env=env, check=False)
    except subprocess.TimeoutExpired:
        raise OSError("移动云盘官方命令超时，写入结果未知，请先核对云端") from None
    try:
        response = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        stderr = result.stderr.decode("utf-8", errors="replace")
        if "WinError 5" in stderr or "PermissionError" in stderr:
            raise OSError("移动云盘官方组件无法写入本机缓存或授权目录，请从有写权限的本机终端运行") from None
        raise OSError("移动云盘官方 CLI 未返回可读的执行结果，请检查官方组件依赖") from None
    if not isinstance(response, dict):
        raise OSError("移动云盘官方 CLI 未返回有效的执行结果")
    return result.returncode, response


def mobile_login(skill_root: Path, profile: str | None = None, *, host_scope=False):
    exit_code, raw = run_component(skill_root, "auth", "login", profile, host_scope=host_scope)
    response = authorization_result(raw)
    if not response or (exit_code and "authorization_url" not in response):
        raise OSError("移动云盘授权命令未成功，使用官方 CLI 检查账号或依赖")
    return response


def mobile_status(skill_root: Path | None, profile: str | None = None, *, host_scope=False):
    if skill_root is None:
        return {"status": "component_not_installed", "local_only": True}
    exit_code, raw = run_component(skill_root, "auth", "status", profile, host_scope=host_scope)
    status = raw.get("status")
    if status not in ("SUCCESS", "EMPTY") and exit_code:
        raise OSError("无法查询移动云盘本机凭据状态")
    data = raw.get("data")
    credentials = data.get("localCredentials") if isinstance(data, dict) else None
    ticket = credentials.get("ticket") if isinstance(credentials, dict) else None
    present = ticket.get("present") if isinstance(ticket, dict) else None
    result = {"status": "checked", "local_only": True,
              "local_ticket_present": present if isinstance(present, bool) else None}
    identity = credentials.get("deviceIdentity") if isinstance(credentials, dict) else None
    agent = identity.get("agentCode") if isinstance(identity, dict) else None
    if isinstance(agent, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,30}", agent):
        result["agent"] = agent
    return result
