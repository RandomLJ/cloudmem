"""Transactional local index migrations. Shared change files keep their own format."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3
import tempfile
from uuid import uuid4

from .files import exclusive_lock


def _initial(db):
    # 0.6.0 and earlier created these tables without a user_version.
    db.execute("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, data TEXT NOT NULL, pending INTEGER NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS tombstones (
        id TEXT PRIMARY KEY, target TEXT NOT NULL, data TEXT NOT NULL, pending INTEGER NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute("INSERT OR IGNORE INTO meta VALUES ('writer', ?)", (uuid4().hex,))
    db.execute("CREATE INDEX IF NOT EXISTS withdrawals ON tombstones(target)")
    for table in ("notes", "tombstones"):
        db.execute(f"CREATE INDEX IF NOT EXISTS {table}_pending ON {table}(pending) WHERE pending=1")


MIGRATIONS = (_initial,)


@contextmanager
def _maintenance(home):
    with exclusive_lock(home / "sync.lock") as locked:
        if not locked:
            raise ValueError("正在同步或维护资料库，请稍后重试")
        with closing(sqlite3.connect(home / "index.db", timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db


def _backup(home):
    parent = home / "backups"
    parent.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp)
        with closing(sqlite3.connect(home / "index.db")) as src, closing(sqlite3.connect(stage / "index.db")) as dest:
            src.backup(dest)
            if dest.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("资料库完整性检查失败，已取消更新")
        if (home / "config.json").is_file():
            shutil.copyfile(home / "config.json", stage / "config.json")
        if (home / "outbox").is_dir():
            shutil.copytree(home / "outbox", stage / "outbox")
        return stage.rename(parent / (stamp + stage.name))


def backup(home):
    with _maintenance(home):
        return _backup(home)


def initialize_index(home):
    path = home / "index.db"
    with closing(sqlite3.connect(path, timeout=10)) as reader:
        if reader.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS):
            return
    with _maintenance(home) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if not 0 <= version <= len(MIGRATIONS):
            raise ValueError("索引版本不受支持，请升级 CloudMem 后再打开")
        if version == len(MIGRATIONS):
            return
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            _backup(home)
        for step in MIGRATIONS[version:]:
            step(db)
        db.execute(f"PRAGMA user_version={len(MIGRATIONS)}")
