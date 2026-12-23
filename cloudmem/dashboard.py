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
from urllib.parse import quote
import webbrowser

from . import __version__
from .cli import setup_local
from .core import ID
from .files import atomic_write, json_bytes, read_json
from .storage import normalize_config

WEB = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}


def snapshot(client, demo=False):
    records = reversed(client.indexed_notes().values())
    config = normalize_config(read_json(client.home / "config.json"))
    return {"version": __version__, "items": sorted(records, key=lambda n: n["date"], reverse=True),
            "status": client.status(), "provider": config["provider"],
            "library": client.home.name, "demo": demo}


def update(client, data):
    action = data.get("action")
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
    from .service import runtime
    from .tray import startup
    from .updates import supported, upgrade

    home = server.client.home
    action = data["action"]
    if server.demo and action != "settings":
        raise ValueError("演示模式不能修改本机设置")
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
        result = upgrade(home, expected=data["version"])
        if result["status"] == "updated":
            server.restart = True
            server.shutdown()
        return result
    prefs = runtime(home).with_suffix(".prefs") if not server.demo else None
    if action == "preferences":
        value = data.get("enabled")
        if not isinstance(value, bool):
            raise ValueError("设置值无效")
        if data.get("name") == "autostart" and server.tray:
            startup(home, value)
        elif data.get("name") == "automatic" and supported() and server.background:
            atomic_write(prefs, json_bytes(value))
        else:
            raise ValueError("此安装不支持该设置")
    return {"version": __version__, "background": server.background, "tray": bool(server.tray),
            "autostart": startup(home) if server.tray else None,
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
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get("Host") != self.server.authority or self.path not in ASSETS:
            return self.send(b"", status=404)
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
                result = {"status": "running", "port": self.server.server_port, "version": __version__,
                          "pid": os.getpid(), "tray": bool(self.server.tray)}
            elif action in ("settings", "preferences", "stop", "check-update", "install-update"):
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
    server.tray = None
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
                    from .tray import attach
                    server.background = True
                    server.tray = attach(server, url)
                    publish_state(state, server)
                else:
                    print("CloudMem · Ctrl+C to stop · Private URL", url, flush=True)
                    if not no_browser:
                        webbrowser.open(url)
                server.serve_forever(poll_interval=.15)
            except KeyboardInterrupt:
                pass
            finally:
                if server.tray:
                    server.tray.stop()
        return server.restart
