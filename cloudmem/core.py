"""Local memory, index and synchronization workflow."""

from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from uuid import uuid4

from .files import atomic_write, component, file_hash, json_bytes, read_json
from .storage import CHANGE_ID as ID, Drive, key_parts, load_drive


SECRET = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bBearer\s+[\w.\-]{12,}|(?:api[_ -]?key|token|密码|验证码|密钥)\s*[:=：]\s*[\w.\-]{4,}|\b(?:sk-[\w\-]{16,}|AKIA[A-Z0-9]{16})\b", re.I)
VERSION_HISTORY = re.compile(r"上一版|上个版本|前一版|旧版|历史版本|版本(?:对比|演变)|为什么改|previous version|older version|version history", re.I)
ATTACHMENT_QUERY = re.compile(r"附件|原件|架构图|图纸|源文件|attachment", re.I)
HISTORY = re.compile(r"上次|上回|以前|之前|当时|最新|最新版|此前|上个版本|last time|previous", re.I)
FRESH = re.compile(r"最新|另一台|同步后|latest", re.I)
PUBLIC_RELEASE = re.compile(r"(?:最新|latest).{0,80}(?:版本号|(?:版本|version).{0,12}(?:多少|发布|released)|(?:发布|release)(?:日期|时间|date))", re.I)
RECALL_REQUEST = re.compile(r"还记得|是(?:怎么|如何)定的|后来.{0,8}(?:处理|解决|定的)|(?:帮我)?找(?:一下)?.{0,30}(?:结论|决定|记录|归档)", re.I)
IGNORE = re.compile(r"上次|上回|以前|之前|当时|现在|刚刚|最新(?:版)?|此前|那个|这份|另外一台|另一台|是怎么定的|怎么(?:定|设计|做|说)的|怎么|是如何|如何|是什么|是什么样|是什么来着|来着|后来|还记得|帮我|一下|找一下|看看|记得|please|last time|previous|latest", re.I)
MAX_ATTACHMENT = 100 * 1024 * 1024
CONFIRMED = {"confirmed", "verified"}


def wants_refresh(query):
    return bool(FRESH.search(query) and not PUBLIC_RELEASE.search(query))


def wants_recall(query):
    return bool(HISTORY.search(query) or VERSION_HISTORY.search(query)
                or RECALL_REQUEST.search(query) or wants_refresh(query)) and not PUBLIC_RELEASE.search(query)


def _word_matcher(word):
    if re.fullmatch(r"[\u3400-\u9fff]+", word):
        return lambda text: word in text
    pattern = re.compile(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])")
    return lambda text: bool(pattern.search(text))


def clean(value, maximum, required=False):
    if not isinstance(value, str):
        raise ValueError("归档字段必须是文本")
    value = value.strip()
    if (required and not value) or len(value) > maximum or SECRET.search(value):
        raise ValueError("归档字段为空、超过预算，或包含疑似凭证")
    return value


def replaced_ids(notes):
    # A peer may publish a correction before this client sees the original.
    notes = list(notes)
    by_id = {n["id"]: (n["topic"], n["title"]) for n in notes}
    return {parent for n in notes if n["state"] in CONFIRMED
            for parent in [n["previous"], *n.get("supersedes", [])]
            if by_id.get(parent) == by_id[n["id"]]}


def check_archive_key(key, record_id):
    parts = key_parts(key)
    if len(parts) == 4 and parts[0] == "主题":
        if parts[2] == "文件" and parts[3].startswith(record_id + "-"):
            return
        if parts[2] == "说明" and re.fullmatch(r"\d{4}-\d{2}-\d{2}-" + record_id + r"-.+\.md", parts[3]):
            return
    raise ValueError("归档路径与记录不匹配")


class CloudMem:
    def __init__(self, home: Path, drive: Drive | None = None):
        self.home = home.resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.drive = drive if drive is not None else load_drive(read_json(self.home / "config.json"))
        self.db = self.home / "index.db"
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, data TEXT NOT NULL, pending INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS tombstones (
                    id TEXT PRIMARY KEY,
                    target TEXT NOT NULL,
                    data TEXT NOT NULL,
                    pending INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('writer', ?)", (uuid4().hex,))

    def connect(self):
        return sqlite3.connect(self.db, timeout=10)

    def rows(self):
        with closing(self.connect()) as db:
            return [(json.loads(data), bool(pending)) for data, pending in db.execute("SELECT data, pending FROM notes")]

    def tombstone_rows(self):
        with closing(self.connect()) as db:
            return [(json.loads(data), bool(pending))
                    for data, pending in db.execute("SELECT data, pending FROM tombstones")]

    def tombstoned_targets(self):
        with closing(self.connect()) as db:
            return {target for (target,) in db.execute("SELECT target FROM tombstones")}

    def queue(self, candidate, *, replace_current=False, expected_heads=None):
        if not isinstance(candidate, dict):
            raise ValueError("归档需要 JSON 对象")
        title = clean(candidate.get("title", ""), 100, True)
        topic = component(clean(candidate.get("topic", ""), 72, True))
        summary = clean(candidate.get("summary", ""), 440, True)
        source = clean(candidate.get("source", ""), 200)
        state = candidate.get("state", "draft")
        if state not in {"draft", "confirmed", "verified", "artifact"}:
            raise ValueError("无效的归档状态")
        previous = candidate.get("previous")
        if previous is not None and (not isinstance(previous, str) or not ID.fullmatch(previous)):
            raise ValueError("无效的上一版本")
        supersedes = candidate.get("supersedes", [])
        if not isinstance(supersedes, list) or len(supersedes) > 5:
            raise ValueError("每条记录最多关联五个被替换版本")
        if any(not isinstance(item, str) or not ID.fullmatch(item) for item in supersedes):
            raise ValueError("无效的被替换版本")
        supersedes = sorted(set(item for item in supersedes if item != previous))
        paths = candidate.get("files", [])
        if not isinstance(paths, list) or len(paths) > 5:
            raise ValueError("每条记录最多附五个文件")
        attachments = []
        for item in paths:
            path = Path(item).resolve(strict=True)
            if not path.is_file() or path.stat().st_size > MAX_ATTACHMENT:
                raise ValueError("附件必须是本地文件，大小不超过 100 MB")
            name = clean(component(path.name, 100), 100, True)
            if (name.lower() == ".env" or name.lower().startswith((".env.", ".env-"))
                    or path.suffix.lower() in {".pem", ".key", ".pfx", ".p12"}):
                raise ValueError("疑似凭证文件")
            if path.suffix.lower() in {".md", ".txt", ".svg"}:
                with path.open(encoding="utf-8", errors="replace") as handle:
                    if any(SECRET.search(line) for line in handle):
                        raise ValueError("文本附件含疑似凭证")
            if any(meta["name"].casefold() == name.casefold() for _, meta in attachments):
                raise ValueError("同一条记录中的附件不能重名")
            attachments.append((path, {"name": name, "sha256": file_hash(path)}))
        identity = {"topic": topic, "title": title, "summary": summary, "state": state,
                    "previous": previous, "files": [meta for _, meta in attachments]}
        if supersedes:
            identity["supersedes"] = supersedes
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Compare the UI snapshot and write under the same SQLite lock.
            if expected_heads is not None:
                notes = [json.loads(row[0]) for row in db.execute("SELECT data FROM notes")]
                replaced = replaced_ids(notes)
                current = {n["id"]: n["state"] for n in notes if n["id"] not in replaced
                           and n["topic"] == topic and n["title"] == title}
                confirmed = {key for key, value in current.items() if value in CONFIRMED}
                if (not expected_heads.issubset(current)
                        or (expected_heads & confirmed and expected_heads != confirmed)):
                    raise ValueError("版本已变动，请刷新后重试")
            for parent in filter(None, [previous, *supersedes]):
                row = db.execute("SELECT data FROM notes WHERE id=?", (parent,)).fetchone()
                if not row:
                    continue
                prior = json.loads(row[0])
                if (prior["topic"], prior["title"]) != (topic, title):
                    raise ValueError("只能替换本库中同主题、同标题的已有记录")
            writer = db.execute("SELECT value FROM meta WHERE name='writer'").fetchone()[0]
            if replace_current and previous is None and state in CONFIRMED:
                notes = [json.loads(data) for (data,) in db.execute("SELECT data FROM notes")]
                superseded = replaced_ids(notes)
                heads = [note for note in notes
                         if note["topic"] == topic and note["title"] == title
                         and note["state"] in CONFIRMED and note["id"] not in superseded]
                if len(heads) == 1:
                    head = heads[0]
                    if head["summary"] == summary and not attachments and not head["files"]:
                        return {"status": "duplicate", "id": head["id"]}
                    identity["previous"] = head["id"]
                    if "supersedes" in identity:
                        identity["supersedes"] = [item for item in identity["supersedes"] if item != head["id"]]
                        if not identity["supersedes"]:
                            del identity["supersedes"]
            event_id = hashlib.sha256(json_bytes([writer, identity])).hexdigest()[:24]
            if db.execute("SELECT 1 FROM notes WHERE id = ?", (event_id,)).fetchone():
                return {"status": "duplicate", "id": event_id}
            if db.execute("SELECT 1 FROM tombstones WHERE target = ?", (event_id,)).fetchone():
                raise ValueError("这条内容已被删除；如需重新保存，请修改摘要或标题后再试")
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            note = {**identity, "id": event_id, "source": source, "date": now}
            event_dir = self.home / "outbox" / event_id
            event_dir.mkdir(parents=True, exist_ok=True)
            # Preserve the first publication payload across a local crash or retry.
            existing = event_dir / "change.json"
            if existing.exists():
                note = read_json(existing)
            else:
                for index, (path, meta) in enumerate(attachments):
                    staged = event_dir / f"file-{index}"
                    atomic_write(staged, path)
                    if file_hash(staged) != meta["sha256"]:
                        raise ValueError("归档过程中附件发生变化，请重试")
                    meta["key"] = f"主题/{topic}/文件/{event_id}-{index}-{meta['name']}"
                note["wiki"] = f"主题/{topic}/说明/{now[:10]}-{event_id}-{component(title, 55)}.md"
                atomic_write(event_dir / "entry.md", self.markdown(note).encode("utf-8"))
                atomic_write(existing, json_bytes(note))
            db.execute("INSERT INTO notes VALUES (?, ?, 1)", (event_id, json_bytes(note).decode()))
        return {"status": "queued", "id": event_id}

    def forget(self, event_id, source=""):
        if not ID.fullmatch(event_id):
            raise ValueError("无效的记录 ID")
        source = clean(source or "", 200)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM notes WHERE id=?", (event_id,)).fetchone()
            existing = db.execute("SELECT id FROM tombstones WHERE target=? ORDER BY id LIMIT 1",
                                  (event_id,)).fetchone()
            if row is None:
                if existing is not None:
                    return {"status": "already_forgotten", "id": existing[0], "target": event_id}
                raise ValueError("没有找到归档记录")
            if existing is not None:
                db.execute("DELETE FROM notes WHERE id=?", (event_id,))
            else:
                note = json.loads(row[0])
                writer = db.execute("SELECT value FROM meta WHERE name='writer'").fetchone()[0]
                keys = [note["wiki"]] + [item["key"] for item in note["files"]]
                for key in keys:
                    check_archive_key(key, event_id)
                tombstone_id = hashlib.sha256(json_bytes([writer, "tombstone", event_id])).hexdigest()[:24]
                now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                tombstone = {"kind": "tombstone", "id": tombstone_id, "target": event_id,
                             "keys": keys, "date": now, "source": source}
                event_dir = self.home / "outbox" / tombstone_id
                event_dir.mkdir(parents=True, exist_ok=True)
                atomic_write(event_dir / "change.json", json_bytes(tombstone))
                db.execute("DELETE FROM notes WHERE id=?", (event_id,))
                db.execute("INSERT INTO tombstones (id, target, data, pending) VALUES (?, ?, ?, 1)",
                           (tombstone_id, event_id, json_bytes(tombstone).decode()))
        shutil.rmtree(self.home / "outbox" / event_id, ignore_errors=True)
        if existing is not None:
            return {"status": "already_forgotten", "id": existing[0], "target": event_id}
        return {"status": "queued", "id": tombstone_id, "target": event_id}

    @staticmethod
    def markdown(note):
        label = {"draft": "讨论中", "confirmed": "已确认", "verified": "已验证", "artifact": "产出物"}
        lines = [f"# {note['title']}", "", f"- 主题：{note['topic']}", f"- 状态：{label[note['state']]}",
                 f"- 更新时间：{note['date']}", f"- 来源：{note['source'] or '未登记'}",
                 f"- 上一版本：{note['previous'] or '无'}", "", note["summary"], ""]
        if note.get("supersedes"):
            lines.insert(7, f"- 同时替换：{'、'.join(note['supersedes'])}")
        lines.extend(f"- 附件：{item['name']}（云盘：{item['key']}）" for item in note["files"])
        return "\n".join(lines)

    @contextmanager
    def sync_lock(self):
        with (self.home / "sync.lock").open("a+b") as lock:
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

    def sync(self, maximum_age=0, *, pull_only=False):
        with self.sync_lock() as acquired:
            if not acquired:
                return {"status": "already_syncing"}
            return self.sync_drive(maximum_age, pull_only=pull_only)

    @staticmethod
    def validate_tombstone(tombstone, event_id):
        fields = {"kind", "id", "target", "keys", "date", "source"}
        if (not isinstance(tombstone, dict) or not fields.issubset(tombstone)
                or tombstone["kind"] != "tombstone" or tombstone["id"] != event_id
                or not isinstance(tombstone["target"], str) or not ID.fullmatch(tombstone["target"])
                or not isinstance(tombstone["keys"], list) or len(tombstone["keys"]) > 6
                or any(not isinstance(key, str) for key in tombstone["keys"])
                or not isinstance(tombstone["date"], str) or not isinstance(tombstone["source"], str)):
            raise ValueError("云盘删除记录不完整")
        for key in tombstone["keys"]:
            check_archive_key(key, tombstone["target"])

    def cleanup_tombstone(self, tombstone):
        remove = getattr(self.drive, "remove", None)
        if not callable(remove):
            return {"removed": 0, "failed": 0, "unsupported": True}
        removed = failed = 0
        keys = [f"_changes/{tombstone['target']}.json", *tombstone["keys"]]
        for key in keys:
            try:
                remove(key)
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                failed += 1
            else:
                removed += 1
        return {"removed": removed, "failed": failed, "unsupported": False}

    def sync_drive(self, maximum_age, *, pull_only=False):
        with closing(self.connect()) as db, db:
            previous = db.execute("SELECT value FROM meta WHERE name='last_sync'").fetchone()
            has_pending = not pull_only and (
                db.execute("SELECT 1 FROM notes WHERE pending=1 LIMIT 1").fetchone()
                or db.execute("SELECT 1 FROM tombstones WHERE pending=1 LIMIT 1").fetchone())
            if previous and not has_pending and maximum_age and time.time() - float(previous[0]) < maximum_age:
                return {"status": "fresh"}
        published = pulled = 0
        cleanup = {"removed": 0, "failed": 0, "unsupported": False}
        cleanup_seen = False

        def collect_cleanup(result):
            nonlocal cleanup_seen
            cleanup_seen = True
            cleanup["unsupported"] = cleanup["unsupported"] or result["unsupported"]
            cleanup["removed"] += result["removed"]
            cleanup["failed"] += result["failed"]

        if not pull_only:
            for note, pending in self.rows():
                if not pending:
                    continue
                event_dir = self.home / "outbox" / note["id"]
                for index, item in enumerate(note["files"]):
                    self.drive.publish(item["key"], event_dir / f"file-{index}")
                self.drive.publish(note["wiki"], event_dir / "entry.md")
                self.drive.publish(f"_changes/{note['id']}.json", event_dir / "change.json")
                with closing(self.connect()) as db, db:
                    db.execute("UPDATE notes SET pending=0 WHERE id=?", (note["id"],))
                shutil.rmtree(event_dir, ignore_errors=True)
                published += 1
            for tombstone, pending in self.tombstone_rows():
                if not pending:
                    continue
                event_dir = self.home / "outbox" / tombstone["id"]
                change = event_dir / "change.json"
                if not change.is_file():
                    event_dir.mkdir(parents=True, exist_ok=True)
                    atomic_write(change, json_bytes(tombstone))
                self.drive.publish(f"_changes/{tombstone['id']}.json", change)
                with closing(self.connect()) as db, db:
                    db.execute("UPDATE tombstones SET pending=0 WHERE id=?", (tombstone["id"],))
                shutil.rmtree(event_dir, ignore_errors=True)
                published += 1
                collect_cleanup(self.cleanup_tombstone(tombstone))
        known = {note["id"] for note, _ in self.rows()}
        current_tombstones = self.tombstone_rows()
        known.update(tombstone["id"] for tombstone, _ in current_tombstones)
        known.update(tombstone["target"] for tombstone, _ in current_tombstones)
        for event_id in self.drive.changes():
            if not isinstance(event_id, str) or not ID.fullmatch(event_id):
                raise ValueError("无效的变更 ID")
            if event_id in known:
                continue
            with tempfile.TemporaryDirectory(dir=self.home) as scratch:
                target = Path(scratch) / "change.json"
                self.drive.fetch(f"_changes/{event_id}.json", target)
                note = read_json(target)
            if isinstance(note, dict) and note.get("kind") == "tombstone":
                self.validate_tombstone(note, event_id)
                with closing(self.connect()) as db, db:
                    inserted = db.execute(
                        "INSERT OR IGNORE INTO tombstones (id, target, data, pending) VALUES (?, ?, ?, 0)",
                        (event_id, note["target"], json_bytes(note).decode())).rowcount
                    if inserted:
                        db.execute("DELETE FROM notes WHERE id=?", (note["target"],))
                if inserted:
                    shutil.rmtree(self.home / "outbox" / note["target"], ignore_errors=True)
                    pulled += 1
                    if not pull_only:
                        collect_cleanup(self.cleanup_tombstone(note))
                known.add(event_id)
                known.add(note["target"])
                continue
            fields = {"id", "topic", "title", "summary", "source", "date", "state", "previous", "files", "wiki"}
            if not isinstance(note, dict) or not fields.issubset(note) or note["id"] != event_id or not isinstance(note["files"], list):
                raise ValueError("云盘变更记录不完整")
            if (not all(isinstance(note[k], str) for k in fields - {"files", "previous"})
                    or note["state"] not in {"draft", "artifact", *CONFIRMED}
                    or (note["previous"] is not None and
                        (not isinstance(note["previous"], str) or not ID.fullmatch(note["previous"])))
                    or len(note["files"]) > 5):
                raise ValueError("无效的归档字段")
            check_archive_key(note["wiki"], event_id)
            for attachment in note["files"]:
                if (not isinstance(attachment, dict)
                        or not all(isinstance(attachment.get(k), str) for k in ("name", "key", "sha256"))
                        or not re.fullmatch(r"[0-9a-f]{64}", attachment["sha256"])
                        or component(attachment["name"], 100) != attachment["name"]):
                    raise ValueError("无效的附件信息")
                check_archive_key(attachment["key"], event_id)
            if "supersedes" in note and (
                    not isinstance(note["supersedes"], list) or len(note["supersedes"]) > 5
                    or any(not isinstance(item, str) or not ID.fullmatch(item) for item in note["supersedes"])):
                raise ValueError("云盘变更记录不完整")
            with closing(self.connect()) as db, db:
                pulled += db.execute("INSERT OR IGNORE INTO notes VALUES (?, ?, 0)",
                                     (event_id, json_bytes(note).decode())).rowcount
            known.add(event_id)
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('last_sync', ?)", (str(time.time()),))
        result = {"status": "synced", "published": published, "pulled": pulled}
        if cleanup_seen:
            result["cleanup"] = cleanup
        return result

    def lookup(self, query, *, automatic=False, refresh=False, include_history=False, compact=False, limit=1):
        freshness = None
        if refresh and (not automatic or wants_recall(query)):
            try:
                if self.sync(pull_only=True)["status"] == "already_syncing":
                    freshness = "sync_in_progress"
            except (OSError, ValueError, subprocess.SubprocessError):
                freshness = "offline_or_refresh_failed"
        results = self.recall(query, automatic, include_history=include_history, compact=compact, limit=limit)
        response = {"results": results, "freshness": freshness}
        if include_history or VERSION_HISTORY.search(query):
            response["history_available"] = any(not item["current"] for item in results)
        return response

    def recall(self, query, automatic=False, maximum=None, *, include_history=False, compact=False, limit=1):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
            raise ValueError("limit 应在 1–10 之间")
        if maximum is None:
            maximum = 750 if automatic or limit == 1 else min(3000, limit * 450)
        include_history = include_history or bool(VERSION_HISTORY.search(query))
        if automatic and not wants_recall(query):
            return []
        text = IGNORE.sub(" ", VERSION_HISTORY.sub(" ", query.casefold()))
        words = re.findall(r"[a-z0-9_-]{2,}|[\u3400-\u9fff]{2,}", text)
        matchers = [_word_matcher(word) for word in words]
        grams = {word[i:i+2] for word in words if re.fullmatch(r"[\u3400-\u9fff]+", word)
                 for i in range(len(word) - 1)}
        rows = self.rows()
        superseded = replaced_ids(note for note, _ in rows)
        matches = []
        for note, pending in rows:
            if note["id"] in superseded:
                continue
            head = (note["topic"] + " " + note["title"]).casefold()
            body = note["summary"].casefold()
            score = sum(8 if match(head) else 3 if match(body) else 0 for match in matchers)
            score += sum(2 if gram in head else 1 if gram in body else 0 for gram in grams)
            if score:
                matches.append((score, note["state"] in CONFIRMED, note["id"] not in superseded,
                                note["date"], note, pending))
        if not matches:
            return []
        minimum = 3 if automatic else 1
        peak = max(match[0] for match in matches)
        plausible = [match for match in matches if match[0] >= max(minimum, (peak + 1) // 2)]
        if not plausible:
            return []
        need_attachment = bool(ATTACHMENT_QUERY.search(query))
        plausible.sort(key=lambda item: (item[2], need_attachment and bool(item[4]["files"]),
                                         item[1], item[0], item[3], item[4]["id"]), reverse=True)
        best = plausible[0]
        selected = []
        selected_ids = set()
        conflict_ids = set()
        covered_confirmed = set()

        def add_candidate(candidate):
            note = candidate[4]
            key = (note["topic"], note["title"])
            if note["id"] in selected_ids or key in covered_confirmed:
                return False
            selected.append(candidate)
            selected_ids.add(note["id"])
            if candidate[2] and note["state"] in CONFIRMED:
                covered_confirmed.add(key)
                heads = [(n, p) for n, p in rows
                         if n["state"] in CONFIRMED and n["topic"] == note["topic"]
                         and n["title"] == note["title"] and n["id"] not in superseded]
                if len(heads) > 1:
                    conflict_ids.update(n["id"] for n, _ in heads)
                    for n, p in sorted(
                            ((n, p) for n, p in heads if n["id"] != note["id"]),
                            key=lambda item: (item[0]["date"], item[0]["id"]), reverse=True):
                        if n["id"] not in selected_ids:
                            selected.append((maximum, True, True, n["date"], n, p))
                            selected_ids.add(n["id"])
            return True

        groups = 0
        for candidate in plausible:
            if add_candidate(candidate):
                groups += 1
                if groups >= limit:
                    break
        if include_history and not conflict_ids and best[4].get("previous") and best[4]["previous"] not in selected_ids:
            for note, pending in rows:
                if (note["id"] == best[4]["previous"] and note["state"] in CONFIRMED
                        and note["topic"] == best[4]["topic"] and note["title"] == best[4]["title"]):
                    selected.append((minimum, True, note["id"] not in superseded, note["date"], note, pending))
                    selected_ids.add(note["id"])
                    break
        results = []
        for _, _, current, _, note, pending in selected:
            if maximum < 90:
                break
            item = {key: note[key] for key in ("id", "title", "topic", "state", "source", "date", "wiki")}
            if compact:
                item.pop("wiki")
            item.update(pending=pending, current=current)
            if note["id"] in conflict_ids:
                item["conflict"] = True
                item["conflict_count"] = len(conflict_ids)
            if not compact or need_attachment:
                item["files"] = [file["name"] for file in note["files"]]
            elif note["files"]:
                item["attachment_count"] = len(note["files"])
            overhead = len(json.dumps(item, ensure_ascii=False))
            if overhead + 30 > maximum and not results:
                item.pop("wiki", None)
                item["source"] = item["source"][:60]
                if "files" in item:
                    item["attachment_count"] = len(item.pop("files"))
                overhead = len(json.dumps(item, ensure_ascii=False))
            if overhead + 30 > maximum:
                continue
            budget = maximum - overhead - 20
            if (include_history or conflict_ids) and len(selected) > 1 and limit == 1:
                budget = min(budget, 160)
            elif limit > 1 and len(selected) > 1:
                budget = min(budget, 260)
            item["summary"] = note["summary"][:min(360, budget)]
            maximum -= len(json.dumps(item, ensure_ascii=False))
            results.append(item)
        return results

    def list_records(self, *, topic=None, include_history=False, limit=20):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit 应在 1–100 之间")
        rows = self.rows()
        superseded = replaced_ids(note for note, _ in rows)
        groups = defaultdict(list)
        topics = defaultdict(int)
        for note, _ in rows:
            if note["id"] not in superseded:
                topics[note["topic"]] += 1
                if note["state"] in CONFIRMED:
                    groups[note["topic"], note["title"]].append(note["id"])
        wanted = topic.strip().casefold() if isinstance(topic, str) and topic.strip() else None
        matched = []
        for note, pending in rows:
            current = note["id"] not in superseded
            if not include_history and not current:
                continue
            if wanted and note["topic"].casefold() != wanted:
                continue
            conflicts = groups[note["topic"], note["title"]]
            item = {"id": note["id"], "topic": note["topic"], "title": note["title"],
                    "state": note["state"], "source": note["source"], "date": note["date"],
                    "current": current, "pending": pending, "summary": note["summary"][:200]}
            if len(conflicts) > 1 and note["id"] in conflicts:
                item["conflict"] = True
                item["conflict_count"] = len(conflicts)
            if note["files"]:
                item["files"] = [file["name"] for file in note["files"]]
            matched.append(item)
        matched.sort(key=lambda item: (item["date"], item["id"]), reverse=True)
        return {"total": len(matched), "topics": dict(sorted(topics.items())), "results": matched[:limit]}

    def open(self, event_id, attachment=None, target=None):
        note, pending = next(((note, pending) for note, pending in self.rows() if note["id"] == event_id), (None, None))
        if note is None:
            raise ValueError("没有找到归档记录")
        if attachment is None:
            return self.markdown(note)
        item = next((file for file in note["files"] if file["name"] == attachment), None)
        if item is None or target is None:
            raise ValueError("请选择记录中的附件并指定目标文件")
        if pending:
            index = note["files"].index(item)
            atomic_write(target, self.home / "outbox" / note["id"] / f"file-{index}", immutable=True)
        else:
            checksum = item["sha256"]
            if not re.fullmatch(r"[0-9a-f]{64}", checksum):
                raise ValueError("无效的附件校验值")
            cached = self.home / "attachments" / checksum
            if not cached.is_file():
                with tempfile.TemporaryDirectory(dir=self.home) as scratch:
                    downloaded = Path(scratch) / "attachment"
                    self.drive.fetch(item["key"], downloaded)
                    if file_hash(downloaded) != checksum:
                        raise ValueError("下载文件校验失败")
                    atomic_write(cached, downloaded, immutable=True)
            if file_hash(cached) != checksum:
                raise ValueError("已缓存的文件校验失败")
            atomic_write(target, cached, immutable=True)
        return {"downloaded": str(target.resolve())}

    def inspect_shared_store(self):
        try:
            shared = {key for key in self.drive.changes() if ID.fullmatch(key)}
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            return {"status": "unavailable", "error_type": type(error).__name__}
        with closing(self.connect()) as db:
            known = {row[0] for row in db.execute("SELECT id FROM notes")}
            known.update(row[0] for row in db.execute("SELECT id FROM tombstones"))
            known.update(row[0] for row in db.execute("SELECT target FROM tombstones"))
        return {"status": "readable" if shared else "empty_or_missing",
                "published_records": len(shared), "available_to_pull": len(shared - known)}

    def status(self):
        with closing(self.connect()) as db:
            total, pending = db.execute("SELECT count(*), coalesce(sum(pending), 0) FROM notes").fetchone()
            tombstones, pending_tombstones = db.execute(
                "SELECT count(*), coalesce(sum(pending), 0) FROM tombstones").fetchone()
            last_sync = db.execute("SELECT value FROM meta WHERE name='last_sync'").fetchone()
        return {"records": total, "pending": pending + pending_tombstones, "tombstones": tombstones,
                "last_sync": datetime.fromtimestamp(float(last_sync[0]), timezone.utc).isoformat() if last_sync else None}
