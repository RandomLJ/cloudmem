"""Update the pure Python application only. Runtime and integrations stay in place."""

import csv
from hashlib import sha256
import json
import sqlite3
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

from . import __version__
from .files import exclusive_lock, read_json
from .index import backup

REPO = "RandomLJ/cloudmem"
ROOT = Path(__file__).resolve().parent.parent
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def _fetch(url, limit):
    with urlopen(url, timeout=15) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("更新必须使用 HTTPS")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("更新文件过大")
    return data


def installation():
    # Only a wheel inside this interpreter's own virtual environment can self-update.
    prefix = Path(sys.prefix).resolve()
    if ROOT.name != "site-packages" or not (ROOT / f"cloudmem-{__version__}.dist-info/RECORD").is_file():
        return "source"
    if sys.prefix == sys.base_prefix or not ROOT.is_relative_to(prefix):
        return "system"
    if (prefix / "pipx_metadata.json").is_file():
        return "pipx"
    if (prefix / "uv-receipt.toml").is_file():
        return "uv"
    return "virtualenv"


def supported():
    return installation() == "virtualenv"


def installation_id():
    return sha256(f"{ROOT}:{sys.executable}".encode()).hexdigest()[:24]


def _release():
    data = json.loads(_fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 1024 * 1024))
    tag = data.get("tag_name", "") if isinstance(data, dict) else ""
    if not isinstance(tag, str) or not tag.startswith("v") or not VERSION.fullmatch(tag[1:]) or (
            data.get("draft") or data.get("prerelease")):
        raise ValueError("未找到有效的正式版本")
    version = tag[1:]
    filename = f"cloudmem-{version}-py3-none-any.whl"
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise ValueError("缺少发布文件列表")
    digest = next((a.get("digest") for a in assets if isinstance(a, dict) and a.get("name") == filename), None)
    if not isinstance(digest, str) or not re.fullmatch("sha256:[0-9a-f]{64}", digest):
        raise ValueError("正式安装包缺少 SHA-256 校验值")
    current = __version__.partition(".dev")[0]
    newer = tuple(map(int, version.split("."))) > tuple(map(int, current.split(".")))
    result = {"current": __version__, "latest": version, "supported": supported(),
              "status": "available" if newer or (version == current and ".dev" in __version__) else "current",
              "notes": (data.get("body") or "")[:3000],
              "link": f"https://github.com/{REPO}/releases/tag/{tag}"}
    url = f"https://github.com/{REPO}/releases/download/{tag}/{filename}"
    result.update(installation=installation(), sha256=digest[7:])
    return result, url, digest[7:]


def _probe(root, version, scratch):
    # Test the code and assets with a disposable library. Never sync or edit the user's data.
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import cloudmem
from cloudmem.cli import setup_local
from cloudmem.dashboard import WEB, ASSETS, make_server, snapshot
if cloudmem.__version__ != sys.argv[2] or Path(cloudmem.__file__).resolve().parents[1] != Path(sys.argv[1]):
    sys.exit(1)
if not all((WEB / name).is_file() for name, _ in ASSETS.values()):
    sys.exit(1)
scratch = Path(sys.argv[3])
(scratch / "config.json").write_text('{"directory":"test-drive"}', encoding="utf-8")
with make_server(setup_local(scratch)) as server:
    snapshot(server.client)
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script, root, version, scratch], check=True,
                   timeout=30, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _stage(stage, version, payload, digest):
    if sha256(payload).hexdigest() != digest:
        raise ValueError("安装包校验失败")
    wheel = stage / "download.whl"
    wheel.write_bytes(payload)
    metadata = f"cloudmem-{version}.dist-info"
    try:
        with ZipFile(wheel) as archive:
            if sum(i.file_size for i in archive.infolist()) > 32 * 1024 * 1024:
                raise ValueError("安装包展开后过大")
            seen = set()
            for entry in archive.infolist():
                name = entry.filename
                if entry.orig_filename != name or name.casefold() in seen:
                    raise ValueError("安装包路径无效或重复")
                seen.add(name.casefold())
                parts = name.split("/")
                if parts[0] not in ("cloudmem", metadata) or any(
                        p in ("", ".", "..") or p.endswith(".") or not re.fullmatch(r"[\w.-]+", p)
                        for p in parts):
                    raise ValueError("安装包路径无效")
                archive.extract(name, stage)
    except BadZipFile as exc:
        raise ValueError("安装包已损坏") from exc
    if not (stage / metadata / "RECORD").is_file() or not (stage / "cloudmem" / "__init__.py").is_file():
        raise ValueError("安装包不完整")
    return metadata


def _install(home, version, payload, digest):
    old = f"cloudmem-{__version__}.dist-info"
    with exclusive_lock(ROOT / ".cloudmem-update.lock") as locked, TemporaryDirectory(dir=ROOT) as tmp:
        if not locked or not supported():
            raise ValueError("安装环境已变化或正在更新，请重新启动后再试")
        stage = Path(tmp)
        new = _stage(stage, version, payload, digest)
        # Keep ownership of the existing console launcher when pip later uninstalls this package.
        with (ROOT / old / "RECORD").open(encoding="utf-8", newline="") as source, (
                stage / new / "RECORD").open("a", encoding="utf-8", newline="") as target:
            csv.writer(target).writerows(row for row in csv.reader(source) if row and row[0].startswith("../"))
        saved = backup(home) if (home / "index.db").is_file() else None
        test = stage / "test"
        test.mkdir()
        if saved:
            shutil.copyfile(saved / "index.db", test / "index.db")
        _probe(stage, version, test)
        moves = []
        try:
            for src, dst in ((ROOT / old, stage / "previous-info"), (ROOT / "cloudmem", stage / "previous"),
                             (stage / new, ROOT / new), (stage / "cloudmem", ROOT / "cloudmem")):
                src.rename(dst)
                moves.append((dst, src))
            _probe(ROOT, version, test)
        except BaseException:
            try:
                for src, dst in reversed(moves):
                    src.rename(dst)
            except OSError as exc:
                recovery = stage.rename(ROOT / ("recovery-" + stage.name))
                raise ValueError(f"无法还原程序，已保留恢复文件 {recovery}") from exc
            raise
        return str(saved) if saved else None


def upgrade(home, *, check=False, expected=None, from_ui=False):
    if expected is not None and not VERSION.fullmatch(expected):
        raise ValueError("目标版本应为 X.Y.Z")
    info, url, digest = _release()
    if expected is not None and info["latest"] != expected:
        raise ValueError("可用版本已变更，请重新检查")
    if info["status"] == "current":
        return info
    version = info["latest"]
    if check:
        commands = {
            "virtualenv": [sys.executable, "-m", "cloudmem", "--home", str(home), "update", "--to", version],
            "pipx": ["pipx", "upgrade", "cloudmem"],
            "uv": ["uv", "tool", "upgrade", "cloudmem"],
            "system": [sys.executable, "-m", "pip", "install", "--upgrade", url + "#sha256=" + digest],
        }
        info["next_argv"] = commands.get(info["installation"])
        if info["installation"] == "source":
            info["source_root"] = str(ROOT)
        return info
    if not info["supported"]:
        raise ValueError("仅独立虚拟环境支持原地更新。请运行 cloudmem update --check 查看安装方式，源码请在仓库内更新")
    if not from_ui:
        from .service import contact, runtime

        path = runtime(home)
        running = contact(path)
        if running:
            if running.get("installation_id") != installation_id():
                raise ValueError("后台服务来自其他安装，请先运行 cloudmem ui --stop 再更新")
            result = contact(path, "install-update", timeout=120, version=version)
            if result is None:
                raise ValueError("后台更新未完成，请检查版本，必要时先停止服务再重试")
            return result
    payload = _fetch(url, 8 * 1024 * 1024)
    saved = _install(home, info["latest"], payload, digest)
    return {**info, "status": "updated", "backup": saved}


def automatic(home):
    from .service import runtime

    prefs = runtime(home).with_suffix(".prefs")
    if prefs.exists() and supported():
        try:
            if read_json(prefs) is True:
                upgrade(home)
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
            # A failed update must not prevent offline use.
            pass
