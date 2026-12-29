"""Start the local Codex review UI and verify its report without editing trust."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Thread

from .agent_plugin import codex_hooks_path, configure_codex_hooks


def executable():
    # Avoid picking up a program in the current project on Windows.
    for folder in os.get_exec_path():
        if not Path(folder).is_absolute():
            continue
        for name in (("codex.exe", "codex.cmd") if os.name == "nt" else ("codex",)):
            path = Path(folder) / name
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        root = Path(os.environ["LOCALAPPDATA"]) / "OpenAI/Codex/bin"
        found = [p for p in root.glob("*/codex.exe") if p.is_file()]
        if found:
            return str(max(found, key=lambda p: p.stat().st_mtime))
    return None


def open_review():
    exe = executable()
    if not exe:
        return False
    args = [exe]
    options = {"cwd": str(Path.home())}
    if sys.platform == "win32":
        if "openai/codex/bin/" in Path(exe).as_posix().lower():
            args.append("--no-daemon")
        options["creationflags"] = subprocess.CREATE_NEW_CONSOLE
    elif sys.platform == "darwin":
        args = ["/usr/bin/open", "-a", "Terminal", exe]
    else:
        terminal = shutil.which("x-terminal-emulator")
        if not terminal:
            return False
        args = [terminal, "-e", exe]
    try:
        subprocess.Popen(args, **options)
        return True
    except OSError:
        return False


def _review_state(result, path, plan):
    expected = {"userPromptSubmit": plan["command"], "stop": plan["stop_command"]}
    matched = {h["eventName"]: h for entry in result["data"] for h in entry["hooks"]
               if h.get("handlerType") == "command" and h.get("eventName") in expected
               and h.get("command") == expected[h["eventName"]] and Path(h["sourcePath"]) == path}
    if matched.keys() != expected.keys():
        return "unknown"
    if not all(h["enabled"] for h in matched.values()):
        return "disabled"
    if all(h["trustStatus"] in ("trusted", "managed") for h in matched.values()):
        return "trusted"
    return "review"


def review_state(home):
    """Ask Codex for the two exact registrations. Do not infer trust from files."""
    exe = executable()
    if not exe:
        return "unavailable"
    path = codex_hooks_path(Path.home())
    try:
        plan = configure_codex_hooks(path, home, preview=True)
        if plan["status"] != "unchanged":
            return "missing"
        messages = [
            {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "cloudmem", "version": "1"}}},
            {"method": "initialized"},
            {"id": 2, "method": "hooks/list", "params": {"cwds": [str(Path.home())]}},
        ]
        with subprocess.Popen([exe, "app-server"], cwd=Path.home(), stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            answer = []

            def receive():
                try:
                    for line in proc.stdout:
                        data = json.loads(line)
                        if data.get("id") == 2:
                            answer.append(_review_state(data["result"], path, plan))
                            return
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    return

            try:
                proc.stdin.write(b"".join(json.dumps(m).encode() + b"\n" for m in messages))
                proc.stdin.flush()
                reader = Thread(target=receive, daemon=True)
                reader.start()
                reader.join(18)
            finally:
                proc.kill()
            return answer[0] if answer else "unknown"
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return "unknown"
