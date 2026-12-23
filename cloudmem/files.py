from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")


def read_json(path):
    return json.loads(path.read_bytes())


def atomic_write(path, content, immutable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        if isinstance(content, Path):
            shutil.copyfile(content, staged)
        else:
            staged.write_bytes(content)
        if immutable:
            try:
                os.link(staged, path)
            except FileExistsError:
                if file_hash(staged) != file_hash(path):
                    raise ValueError("同一云端路径已存在不同内容")
        else:
            os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def file_hash(path):
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def component(value, maximum=72):
    name = unicodedata.normalize("NFKC", str(value)).strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).rstrip(" .")[:maximum].rstrip(" .")
    if not name or name in (".", "..") or re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", name):
        raise ValueError("无效的目录或文件名")
    return name


@contextmanager
def exclusive_lock(path):
    with path.open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                yield False
                return
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
        yield True
