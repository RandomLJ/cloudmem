"""Offline acceptance for the built wheel, outside the source tree."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import venv


def verify(wheel, work):
    env = work / "venv"
    venv.create(env, with_pip=True)
    bin_dir = env / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / ("python.exe" if os.name == "nt" else "python")
    cli = bin_dir / ("cloudmem.exe" if os.name == "nt" else "cloudmem")
    clean = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME", "CLOUDMEM_HOME"}}

    def run(*args, data=None):
        return subprocess.check_output(args, input=data, cwd=work, env=clean, timeout=90).decode("utf-8")

    def call(home, *args, data=None):
        return json.loads(run(cli, "--home", home, *args, data=data))

    run(python, "-I", "-m", "pip", "install", "--no-index", "--no-deps", str(wheel))
    run(python, "-I", "-m", "pip", "check")
    version = wheel.name.split("-")[1]
    print(f"CloudMem {version} wheel · {wheel.stat().st_size:,} bytes")
    if os.getenv("GITHUB_REF", "").startswith("refs/tags/v"):
        assert os.environ["GITHUB_REF"] == "refs/tags/v" + version, "Release tag and wheel version differ"
    assert run(cli, "--version").strip() == "CloudMem " + version
    quick = work / "quick"
    first = call(quick, "remember", "Friday at 8", "--title", "Schedule")
    assert call(quick, "recall", "Schedule")["results"][0]["id"] == first["id"]
    assert call(quick, "status")["pending"] == 1
    run(python, "-I", "-c", "from cloudmem.dashboard import WEB, ASSETS; "
        "assert all((WEB / name).is_file() for name, _ in ASSETS.values())")
    a, b = work / "source A", work / "client B"
    for home in (a, b):
        result = call(home, "setup", "--directory", work / "shared")
        assert result["next_argv"] == ["cloudmem", "--home", str(home.resolve()), "ui"]
        assert call(home, "doctor")["plugin_available"]
        config = call(home, "mcp-config")["mcpServers"]["cloudmem"]
        assert config["args"][-1] == "--read-only"
        assert str(home.resolve()) in config["args"]
    payload = {"topic": "Fixture", "title": "Handoff", "state": "confirmed", "summary": "Ready"}
    record = call(a, "remember", data=json.dumps(payload).encode())["id"]
    assert call(a, "sync")["published"] == 1
    assert call(b, "recall", "Handoff", "--refresh")["results"][0]["id"] == record
    call(b, "forget", record)
    call(b, "sync")
    assert not call(a, "recall", "Handoff", "--refresh")["results"]
    print("Wheel CLI, packaged assets, plugin, sync, recall and withdrawal passed")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        wheel = Path(sys.argv[1])
    else:
        sys.path.insert(0, str(Path.cwd()))
        from cloudmem import __version__
        wheel = Path("dist") / f"cloudmem-{__version__}-py3-none-any.whl"
    with TemporaryDirectory() as tmp:
        verify(wheel.resolve(strict=True), Path(tmp))
