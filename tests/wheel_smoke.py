"""Offline acceptance for the built wheel, outside the source tree."""

import hashlib
import json
from urllib.request import urlopen
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import venv


def legacy(wheel, work, run, call, python):
    version = "0.6.0"
    old = work / f"cloudmem-{version}-py3-none-any.whl"
    local = wheel.parent / old.name
    if local.is_file():
        payload = local.read_bytes()
    else:
        url = f"https://github.com/RandomLJ/cloudmem/releases/download/v{version}/{old.name}"
        with urlopen(url, timeout=30) as response:
            payload = response.read(2**20)
    assert hashlib.sha256(payload).hexdigest() == "7bca4bafa53952a68c44f6a5a004fca8967a065c17c878c794d5b90c56c5b573"
    old.write_bytes(payload)
    install = (python, "-I", "-m", "pip", "install", "--no-index", "--no-deps")
    run(*install, old)
    a, b = work / "legacy", work / "peer"
    for home in (a, b):
        call(home, "setup", "--directory", work / "legacy-store")
    doc = work / "plan.txt"

    def save(title, summary, **more):
        data = dict(topic="Test", title=title, summary=summary, state="confirmed", **more)
        return call(a, "remember", data=json.dumps(data).encode())["id"]

    doc.write_bytes(b"first")
    first = save("Schedule", "Friday", files=[str(doc)])
    removed = save("Withdraw", "Stale")
    call(a, "sync")
    call(b, "sync", "--pull-only")
    doc.write_bytes(b"second")
    second = save("Schedule", "Saturday", previous=first, files=[str(doc)])
    doc.unlink()
    call(a, "forget", removed)
    before = call(a, "status")
    config = call(a, "mcp-config")
    run(*install, wheel)
    after = call(a, "status")
    assert before.items() <= after.items() and after["pending"] == 2 and after["pending_deletions"] == 1
    assert config == call(a, "mcp-config")
    assert [r["id"] for r in call(a, "recall", "Schedule", "--history")["results"]] == [second, first]
    backup, = (a / "backups").iterdir()
    assert (backup / "config.json").read_bytes() == (a / "config.json").read_bytes()
    assert (backup / "outbox" / second / "file-0").read_bytes() == b"second"
    for key, expected in ((first, b"first"), (second, b"second")):
        call(a, "open", key, "--attachment", doc.name, "--out", work / key)
        assert (work / key).read_bytes() == expected
    assert call(a, "sync")["published"] == 2
    third = call(a, "remember", "Sunday", "--topic", "Test", "--title", "Schedule", "--replace-current")["id"]
    call(a, "sync")
    run(*install, old)
    assert call(b, "sync", "--pull-only")["pulled"] == 3
    for home in (a, b):
        assert not call(home, "recall", "Withdraw")["results"]
        assert [r["id"] for r in call(home, "recall", "Schedule", "--history")["results"]] == [third, second]
    call(b, "open", second, "--attachment", doc.name, "--out", doc)
    assert doc.read_bytes() == b"second"
    print("0.6.0 upgrade, backup, pending queue, downgrade and mixed-version sync passed")


def verify(wheel, work):
    env = work / "venv"
    venv.create(env, with_pip=True)
    bin_dir = env / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / ("python.exe" if os.name == "nt" else "python")
    cli = bin_dir / ("cloudmem.exe" if os.name == "nt" else "cloudmem")
    clean = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME", "CLOUDMEM_HOME"}}
    clean.update(HOME=str(work), USERPROFILE=str(work))

    def run(*args, data=None):
        return subprocess.check_output(args, input=data, cwd=work, env=clean, timeout=90).decode("utf-8")

    def call(home, *args, data=None):
        return json.loads(run(cli, "--home", home, *args, data=data))

    if "--previous" in sys.argv:
        legacy(wheel, work, run, call, python)
    run(python, "-I", "-m", "pip", "install", "--no-index", "--no-deps", str(wheel))
    run(python, "-I", "-m", "pip", "check")
    version = wheel.name.split("-")[1]
    print(f"CloudMem {version} wheel · {wheel.stat().st_size:,} bytes")
    if os.getenv("GITHUB_REF", "").startswith("refs/tags/v"):
        assert os.environ["GITHUB_REF"] == "refs/tags/v" + version, "Release tag and wheel version differ"
    assert run(cli, "--version").strip() == "CloudMem " + version
    quick = work / "quick"
    diagnosis = call(quick, "doctor")
    assert diagnosis["status"] == "uninitialized" and diagnosis["installation"] == "virtualenv"
    preview = call(quick, "agent-install", "cursor", "gemini", "--dry-run")
    assert not preview["mcp_available"] and preview["next_argv"][1:4] == ["-m", "pip", "install"]
    assert not quick.exists()
    skill = call(quick, "agent-plugin", "--cli-only", "--out", work / "skill")
    assert Path(skill["skill"]).is_file() and not (work / "skill/mcp_config.json").exists()
    first = call(quick, "remember", "Friday at 8", "--title", "Schedule")
    assert call(quick, "recall", "Schedule")["results"][0]["id"] == first["id"]
    assert call(quick, "status")["pending"] == 1
    run(python, "-I", "-c", "from cloudmem.dashboard import WEB, ASSETS; "
        "assert all((WEB / name).is_file() for name, _ in ASSETS.values())")
    a, b = work / "source A", work / "client B"
    for home in (a, b):
        result = call(home, "setup", "--directory", work / "shared")
        assert result["next_argv"] == ["cloudmem", "--home", str(home.resolve()), "doctor"]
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
    if len(sys.argv) > 1 and sys.argv[1] != "--previous":
        wheel = Path(sys.argv[1])
    else:
        sys.path.insert(0, str(Path.cwd()))
        from cloudmem import __version__
        wheel = Path("dist") / f"cloudmem-{__version__}-py3-none-any.whl"
    with TemporaryDirectory() as tmp:
        verify(wheel.resolve(strict=True), Path(tmp))
