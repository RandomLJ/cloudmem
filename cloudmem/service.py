"""One detached dashboard per user and home. No PID-based process termination."""

from contextlib import closing
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import webbrowser

from .files import atomic_write, exclusive_lock, json_bytes, read_json


def runtime(home):
    root = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" else Path.home() / ".cache"
    folder = root / "CloudMem" / "run"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = hashlib.sha256(os.path.normcase(str(home.resolve())).encode()).hexdigest()[:24]
    return folder / (name + ".json")


def contact(path, action="ping", timeout=2, **data):
    try:
        state = read_json(path)
        host = "127.0.0.1:" + str(int(state["port"]))
        with closing(HTTPConnection(host, timeout=timeout)) as conn:
            conn.request("POST", "/api", json.dumps({"action": action, **data}), {
                "Origin": "http://" + host, "Content-Type": "application/json", "X-CloudMem": state["key"]})
            response = conn.getresponse()
            if response.status == 200:
                result = json.loads(response.read())
                if action == "ping":
                    result["url"] = f"http://{host}/#{state['key']}"
                return result
    except (OSError, HTTPException, ValueError, TypeError, KeyError):
        pass
    return None


def launch(home, *args):
    kwargs = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt"
              else {"start_new_session": True})
    return subprocess.Popen(
        [sys.executable, "-B", "-m", "cloudmem", "--home", str(home.resolve()), "ui", *args],
        cwd=Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)


def wait_ready(path, child):
    for _ in range(200):
        ready = contact(path)
        if ready:
            return ready
        if child.poll() is not None and child.returncode:
            break
        time.sleep(.05)
    raise ValueError("后台启动失败，请运行 cloudmem ui --foreground 查看原因")


def _stop_worker(path):
    if not contact(path, "stop") and contact(path):
        raise ValueError("服务未响应退出请求")
    for _ in range(100):
        if not path.exists():
            with exclusive_lock(path.with_suffix(".lock")) as released:
                if released:
                    return True
        time.sleep(.05)
    return False


def manage(home, args):
    from . import __version__
    from .dashboard import serve
    from .updates import automatic, installation_id

    if not 0 <= args.port <= 65535:
        raise ValueError("端口应在 0–65535 之间")
    if args.foreground or args.demo:
        serve(home, args.port, args.no_browser, args.demo)
        return
    path = runtime(home)
    if args.worker:
        with exclusive_lock(path.with_suffix(".lock")) as acquired:
            if not acquired:
                return
            publish_state(path)
            try:
                restart = serve(home, args.port, True, False, state=path)
            finally:
                publish_state(path)
        if restart:
            launch(home, "--port", str(args.port), *(["--no-browser"] if args.no_browser else []))
        return
    info = contact(path)
    if args.stop or args.status:
        if not info:
            return {"status": "stopped"}
        if args.stop:
            return {"status": "stopped" if _stop_worker(path) else "stopping"}
        info.pop("url")
        return info
    if info and (info.get("version") != __version__ or info.get("installation_id") != installation_id()):
        if not _stop_worker(path):
            raise ValueError("旧版后台服务正在退出，请稍后重试")
        info = None
    if not info:
        automatic(home)
        flags = ["--worker", "--port", str(args.port)]
        if args.no_browser:
            flags.append("--no-browser")
        info = wait_ready(path, launch(home, *flags))
    if args.port and args.port != info["port"]:
        raise ValueError("资料库已在其他端口运行，如需切换请先运行 cloudmem ui --stop")
    if not args.no_browser and webbrowser.open(info["url"]):
        info.pop("url")
    return info


def publish_state(path, server=None):
    # Windows can deny replacement or unlink while another launcher is reading stale state.
    for attempt in range(10):
        try:
            if server is None:
                path.unlink(missing_ok=True)
            else:
                atomic_write(path, json_bytes({"port": server.server_port, "key": server.key}))
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(.025)
