"""Loopback-only UI. The startup URL carries a per-process key in its fragment."""

from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
from threading import Lock
import os
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit, urlunsplit
import webbrowser

from . import __version__
from . import memory, projects
from .cli import setup_local
from .core import ID, StaleRevision
from .files import atomic_write, json_bytes, read_json
from .onboarding import PAUSE_FILE as PAUSE_STATE, pause, resume
from .storage import normalize_config

WEB = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/i18n.js": ("i18n.js", "text/javascript"),
          "/assistants.js": ("assistants.js", "text/javascript"),
          "/assistants.css": ("assistants.css", "text/css"),
          "/style.css": ("style.css", "text/css")}


def _safe_url(url):
    try:
        parts = urlsplit(url)
        if not parts.scheme or not parts.hostname:
            return None
        host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
        netloc = f"{host}:{parts.port}" if parts.port else host
        return urlunsplit((parts.scheme, netloc, parts.path, "", ""))
    except ValueError:
        return None


def _same_path(left, right):
    if not left or not right:
        return False
    try:
        return os.path.normcase(str(Path(left).resolve())) == os.path.normcase(str(Path(right).resolve()))
    except OSError:
        return left == right


def _read_autosync(home):
    path = home / "autosync.json"
    if not path.exists():
        return {"status": "none", "directory": None, "name": None, "exists": False}
    try:
        if path.is_symlink() or not path.is_file():
            return {"status": "invalid", "directory": None, "name": None, "exists": False}
        data = read_json(path)
        raw = data.get("directory") if isinstance(data, dict) else None
        if not isinstance(raw, str) or not raw.strip():
            return {"status": "invalid", "directory": None, "name": None, "exists": False}
        target = Path(raw)
        if not target.is_absolute():
            return {"status": "invalid", "directory": None, "name": None, "exists": False}
        exists = target.is_dir()
        return {
            "status": "configured" if exists else "missing",
            "directory": str(target),
            "name": target.name or str(target),
            "exists": exists,
        }
    except (OSError, ValueError, TypeError):
        return {"status": "invalid", "directory": None, "name": None, "exists": False}


def _storage_status(home, demo=False, config=None):
    if demo:
        return {
            "demo": True,
            "provider": "directory",
            "local_only": True,
            "shared_target": None,
            "manual_differs": False,
            "autosync": {"status": "none", "directory": None, "name": None, "exists": False},
        }
    if config is None:
        config = normalize_config(read_json(home / "config.json"))
    provider = config["provider"]
    options = config.get("options", {})
    autosync = _read_autosync(home)
    default_root = (home / "library").resolve()
    shared_target = None
    is_default_local = False
    if provider == "directory":
        root_raw = options.get("root")
        try:
            root_path = Path(root_raw).resolve()
            is_default_local = _same_path(root_path, default_root)
            if not is_default_local:
                shared_target = str(root_path)
        except (OSError, TypeError, ValueError):
            shared_target = str(root_raw) if root_raw else None
    elif provider == "webdav":
        url = options.get("url")
        if isinstance(url, str) and url.strip():
            shared_target = _safe_url(url)
    manual_differs = bool(shared_target) and not (
        provider == "directory" and autosync["directory"] and _same_path(shared_target, autosync["directory"])
    )
    return {
        "demo": False,
        "provider": provider,
        "local_only": is_default_local and autosync["status"] == "none",
        "shared_target": shared_target,
        "manual_differs": manual_differs,
        "autosync": autosync,
    }


def _memory_paused(home):
    try:
        return memory.policy(home)["mode"] == "manual"
    except (OSError, ValueError):
        return False


def _set_memory_paused(home, paused):
    if paused:
        pause(home)
    elif (home / PAUSE_STATE).exists():
        resume(home)
    else:
        current = memory.policy(home)
        if current["mode"] == "manual":
            memory.set_policy(home, "auto", True, current["kinds"] or list(memory.KINDS))


def snapshot(client, demo=False):
    records = reversed(client.indexed_notes().values())
    config = normalize_config(read_json(client.home / "config.json"))
    privacy = {"local_only_projects": [], "excluded_projects": [], "mute_until": 0.0} if demo else memory.read_privacy(client.home)
    return {"version": __version__, "items": sorted(records, key=lambda n: n["date"], reverse=True),
            "status": client.status(), "provider": config["provider"],
            "library": client.home.name, "demo": demo, "candidates": memory.candidates(client),
            "paused": _memory_paused(client.home), "privacy": privacy, "aliases": projects.aliases(client.home),
            "storage": _storage_status(client.home, demo, config)}


def update(client, data):
    action = data.get("action")
    if action in ("approve", "discard"):
        return memory.review(client, data["id"], action == "approve")
    if action == "sync":
        return client.sync()
    if action == "refresh":
        return client.sync(pull_only=True)
    if action == "forget":
        return client.forget(data["id"], "Dashboard")
    if action == "save":
        note = {key: data[key] for key in ("topic", "title", "summary")}
        note.update(state="confirmed", source="CloudMem UI")
        parents = data.get("parents", [])
        if (not isinstance(parents, list)
                or any(not isinstance(p, str) or not ID.fullmatch(p) for p in parents)
                or len(parents) != len(set(parents))):
            raise ValueError("无效的版本清单")
        if parents:
            # Check the entire conflict set, even when merging in groups of five.
            note.update(previous=parents[0], supersedes=parents[1:5])
        return client.queue(note, expected_heads=set(parents) if parents else None)
    raise ValueError("未知操作")


def settings(server, data):
    from .agent_plugin import hook_status
    from .service import runtime
    from .updates import supported, upgrade

    home = server.client.home
    action = data["action"]
    if server.demo and action != "settings":
        raise ValueError("演示模式不能修改本机设置")
    if action == "assistants":
        from .activity import report, _load_activity
        from .codex_setup import executable
        from .onboarding import (_detect_antigravity, _detect_dsh, _detect_extra_clients,
                                 _resolve_dsh_home, _dsh_profiles)
        root = Path.home()
        dsh = _resolve_dsh_home(root, None)
        found = _detect_extra_clients(root)
        found["antigravity"] = _detect_antigravity(root)
        found["dsh"] = _detect_dsh(root, dsh, _dsh_profiles(dsh))
        cli = executable()
        if cli:
            found["codex"] = [cli]
        codex = _load_activity(home).get("codex", {})
        latest = max((note["date"] for note, _ in server.client.rows()
                      if note["source"] == "Codex" and note.get("kind")), default=None)
        return {"clients": [dict(row, detected=bool(found.get(row["id"]))) for row in report(home)],
                "codex_capture": latest, "codex_stop": codex.get("last_stop"),
                "codex_capture_stats": codex.get("capture"),
                "codex_available": bool(cli), "paused": memory.policy(home)["mode"] == "manual"}
    if action == "codex-review":
        from .codex_setup import review_state
        return {"state": review_state(home)}
    if action == "project-alias":
        return {"aliases": projects.change(server.client, data["source"], data["target"])}
    if action == "client-plan" or action == "client-apply":
        from .onboarding import connect, disconnect, LABELS
        from .agent_plugin import codex_hooks_path, configure_codex_hooks
        from .codex_setup import executable, open_review
        name = data["client"]
        op = data["operation"]
        auto = name == "codex" and op in ("automatic", "authorize")
        if name not in LABELS or (not auto and op not in ("connect", "disconnect")):
            raise ValueError("Invalid client or operation")
        if auto:
            path = codex_hooks_path(Path.home())
            hooks = configure_codex_hooks(path, home, preview=True)
            if not executable():
                raise ValueError("未找到 Codex CLI，请先使用按需接入。Codex CLI unavailable.")
            if op == "authorize" and hooks["status"] != "unchanged":
                raise ValueError("请先完成 Codex 接入。Connect Codex first.")
        def change(preview):
            if op == "authorize":
                return {"paths": [str(path)]}
            if op == "disconnect":
                return disconnect(home, name, dry_run=preview)
            return connect(home, clients=[name], dry_run=preview, yes=not preview)
        preview = change(True)
        if op in ("connect", "automatic"):
            info = preview["clients"][name]
            if info.get("status") == "blocked" or preview.get("blockers"):
                raise ValueError(" / ".join(preview.get("blockers", [])) or "请检查安装依赖")
            paths = [info[k] for k in ("config", "hooks_config", "rule", "patch")
                     if isinstance(info.get(k), str)]
            if auto:
                paths.append(str(path))
        else:
            paths = preview["paths"]
        plan = (op, name, paths, hooks["status"] if auto else None)
        if action == "client-plan":
            token = secrets.token_urlsafe(20)
            server.client_plan = (token, plan)
            return {"token": token, "paths": paths}
        pending = getattr(server, "client_plan", None)
        server.client_plan = None
        if pending != (data.get("token"), plan):
            raise ValueError("配置已变化，请刷新并重试。Refresh and try again.")
        change(False)
        if auto:
            if op == "automatic":
                configure_codex_hooks(path, home, preview=False)
            return {"status": "ok", "opened": open_review()}
        return {"status": "ok"}
    if action == "project-privacy":
        topic = data["topic"]
        if not isinstance(topic, str) or not any(n["topic"] == topic for n in server.client.indexed_notes().values()):
            raise ValueError("Unknown project")
        if data["local"] is True:
            memory._mark_project_local_only(server.client, topic)
        elif data["local"] is False:
            rules = memory.read_privacy(home)
            rules["local_only_projects"] = [p for p in rules["local_only_projects"]
                                             if p.casefold() != topic.casefold()]
            memory.write_privacy(home, rules)
        else:
            raise ValueError("Invalid setting")
        return {"status": "ok"}
    if action == "memory-pause":
        paused = data.get("paused")
        if not isinstance(paused, bool):
            raise ValueError("设置值无效")
        _set_memory_paused(home, paused)
    if action == "memory-settings":
        memory.set_policy(home, data["mode"], data["recall"], data["kinds"])
        (home / PAUSE_STATE).unlink(missing_ok=True)
    if action == "stop":
        if not server.background:
            raise ValueError("请在前台按 Ctrl+C 退出")
        server.shutdown()
        return {"status": "stopping"}
    if action == "check-update":
        return upgrade(home, check=True)
    if action == "install-update":
        if not server.background or not isinstance(data.get("version"), str):
            raise ValueError("请使用后台模式并先检查版本")
        result = upgrade(home, expected=data["version"], from_ui=True)
        if result["status"] == "updated":
            server.restart = True
            server.shutdown()
        return result
    prefs = runtime(home).with_suffix(".prefs") if not server.demo else None
    if action == "preferences":
        value = data.get("enabled")
        if not isinstance(value, bool):
            raise ValueError("设置值无效")
        if data.get("name") == "automatic" and supported() and server.background:
            atomic_write(prefs, json_bytes(value))
        else:
            raise ValueError("此安装不支持该设置")
    pol = memory.policy(home)
    return {"version": __version__, "background": server.background,
            "memory": {**pol, "paused": pol["mode"] == "manual",
                       "hooks": not server.demo and hook_status(home) == "configured"},
            "storage": _storage_status(home, server.demo),
            "automatic": bool(prefs and prefs.exists() and read_json(prefs) is True),
            "supported": supported() and server.background, "demo": server.demo}


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass

    def send(self, content, mime="application/json", status=200, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if filename:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename))
        try:
            self.end_headers()
            self.wfile.write(content)
        except ConnectionError:
            # A page reload may cancel an outstanding discovery request.
            self.close_connection = True

    def do_GET(self):
        if self.headers.get("Host") != self.server.authority or self.path not in ASSETS:
            return self.send(b"", status=404)
        cached = getattr(self.server, "assets", None)
        if cached is not None:
            payload, content_type = cached[self.path]
            return self.send(payload, content_type)
        name, mime = ASSETS[self.path]
        self.send((WEB / name).read_bytes(), mime + "; charset=utf-8")

    def do_POST(self):
        host = self.server.authority
        if (self.path != "/api" or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get_content_type() != "application/json"
                or not secrets.compare_digest(self.headers.get("X-CloudMem", "").encode(), self.server.key.encode())):
            return self.send(b"", status=403)
        client = self.server.client
        action = None
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 16384:
                raise ValueError("请求长度无效")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("请求格式错误")
            action = data.get("action")
            if action == "ping":
                from .updates import installation_id
                result = {"status": "running", "port": self.server.server_port, "version": __version__,
                          "pid": os.getpid(), "installation_id": installation_id()}
            elif action == "codex-review":
                result = settings(self.server, data)
            elif action in ("settings", "preferences", "memory-settings", "memory-pause", "stop",
                            "assistants", "client-plan", "client-apply", "project-privacy", "project-alias",
                            "check-update", "install-update"):
                with self.server.management:
                    result = settings(self.server, data)
            elif action == "list":
                result = snapshot(client, self.server.demo)
            elif action == "download":
                if not ID.fullmatch(data["id"]):
                    raise ValueError("记录 ID 无效")
                with TemporaryDirectory() as tmp:
                    target = Path(tmp) / "download"
                    client.open(data["id"], data["name"], target)
                    return self.send(target.read_bytes(), "application/octet-stream", filename=data["name"])
            elif action == "read":
                result = {"markdown": client.open(data["id"])}
            else:
                result = update(client, data)
            self.send(json_bytes(result))
        except StaleRevision as error:
            self.send(json_bytes({"error": str(error)}), status=409)
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            self.send(json_bytes({"error": str(error)}), status=400)
        except (OSError, sqlite3.Error, subprocess.SubprocessError):
            error = ("更新失败，请检查 GitHub 连接、磁盘空间和安装目录权限。" if action in ("check-update", "install-update") else
                     "读写失败，请检查存储和网络，刷新后查看待同步项目。")
            self.send(json_bytes({"error": error}), status=503)


def make_server(client, port=0, demo=False):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = False
    server.management = Lock()
    server.background = server.restart = False
    server.client = client
    server.authority = "127.0.0.1:" + str(server.server_port)
    server.demo = demo
    server.key = secrets.token_urlsafe(32)
    return server


def seed(client):
    def add(topic, title, summary, source, **kwargs):
        return client.queue(dict(topic=topic, title=title, summary=summary, source=source,
                                 state="confirmed", **kwargs))["id"]

    doc = client.home / "brief.md"
    doc.write_text("# Aurora\n\nExport the first cut in stereo at 48 kHz.", encoding="utf-8")
    add("Aurora", "声音设计", "片头使用现场录音，保留海浪声。音频以 48 kHz 立体声导出。", "Antigravity", files=[str(doc)])
    add("个人偏好", "写作风格", "先给结论，再列出证据。保留原始资料的出处。", "CloudMem UI")
    add("CloudMem", "存储方式", "原件与 Markdown 放在共享目录，每台设备维护自己的 SQLite 索引。", "DeepSeek Harness")
    old = add("Aurora", "第一期上线时间", "周五晚上八点发布第一期。", "CloudMem UI")
    add("Aurora", "第一期上线时间", "调整至周六晚八点，预告提前一天发布。", "DeepSeek Harness", previous=old)
    add("Aurora", "第一期上线时间", "剪辑需要多一天，建议周日晚八点上线。", "Antigravity", previous=old)
    client.sync()


def serve(home, port, no_browser, demo, *, state=None):
    with TemporaryDirectory() if demo else nullcontext(home) as folder:
        client = setup_local(Path(folder))
        if demo:
            seed(client)
        with make_server(client, port, demo) as server:
            url = f"http://{server.authority}/#{server.key}"
            try:
                if state:
                    from .service import publish_state
                    server.background = True
                    server.assets = {
                        route: ((WEB / name).read_bytes(), mime + "; charset=utf-8")
                        for route, (name, mime) in ASSETS.items()
                    }
                    publish_state(state, server)
                else:
                    print("CloudMem · Ctrl+C to stop · Private URL", url, flush=True)
                    if not no_browser:
                        webbrowser.open(url)
                server.serve_forever(poll_interval=.15)
            except KeyboardInterrupt:
                pass
        return server.restart
