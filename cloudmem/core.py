"""Local memory, index and synchronization workflow."""

from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time

from .index import initialize_index
from . import projects
from .files import exclusive_lock, atomic_write, component, file_hash, json_bytes, read_json
from .storage import CHANGE_ID as ID, Drive, key_parts, load_drive


SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|私钥|private\s+key|涉密|绝密|\.env(?:\b|\.)|"
    r"\bBearer\s+[\w.\-]{12,}|"
    r"(?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|auth[_ -]?token|token|secret|password|passwd|密码|验证码|口令|密钥|令牌)"
    r"""["']?\s*(?:[:=：]|是|为)\s*\S{3,}|"""
    r"\b(?:sk-[\w\-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16})\b",
    re.I,
)
VERSION_HISTORY = re.compile(r"上一版|上个版本|前一版|旧版|历史版本|版本(?:对比|演变)|为什么改|previous version|older version|version history", re.I)
ATTACHMENT_QUERY = re.compile(r"附件|原件|架构图|图纸|源文件|报告|方案文档|设计方案|文档|清单|表格|attachment|report|document", re.I)
ISSUE_QUERY = re.compile(
    r"(?:这个|这种|类似|同样|刚才)?(?:问题|报错|错误|异常|故障|情况|坑).{0,14}(?:之前|以前|上次|是不是|有没有|遇到|碰到|踩过|解决)|"
    r"(?:之前|以前|上次).{0,12}(?:遇到|碰到|踩过|解决|处理)过",
    re.I,
)
ARTIFACT_INTENT = re.compile(
    r"(?:上次|上回|之前|刚才|最新|那份|那个|之前生成|上次生成).{0,14}(?:报告|方案|文档|文件|清单|表格|稿|附件)|"
    r"(?:报告|方案|文档|文件|清单|表格).{0,8}(?:改一下|修改|完善|更新|优化|接着写|发我|在哪)",
    re.I,
)
HISTORY = re.compile(r"上次|上回|以前|之前|当时|最新|最新版|此前|上个版本|last time|previous", re.I)
FRESH = re.compile(r"最新|另一台|同步后|latest", re.I)
PUBLIC_RELEASE = re.compile(r"(?:最新|latest).{0,80}(?:版本号|(?:版本|version).{0,12}(?:多少|发布|released)|(?:发布|release)(?:日期|时间|date))", re.I)
RECALL_REQUEST = re.compile(r"还记得|是(?:怎么|如何)定的|后来.{0,8}(?:处理|解决|定的)|(?:帮我)?找(?:一下)?.{0,30}(?:结论|决定|记录|归档|文件|文档|方案|报告)", re.I)
IGNORE = re.compile(
    r"上次|上回|以前|之前|当时|现在|刚刚|最新(?:版)?|此前|那个|那份|这份|这个|这种|"
    r"另外一台|另一台|是怎么定的|怎么(?:定|设计|做|说)的|怎么|是如何|如何|是什么|是什么样|是什么来着|来着|"
    r"后来|还记得|帮我|麻烦|请把|一下|找一下|看看|改一下|改改|记得|是不是|有没有|遇到过|碰到过|"
    r"接着|继续|往下|"
    r"please|last time|previous|latest",
    re.I,
)
GENERIC_PROJECT_TOKENS = {
    "app", "src", "dev", "web", "api", "srv", "service", "services", "backend",
    "frontend", "server", "client", "project", "projects", "repo", "main",
    "work", "workspace", "workspaces", "code", "demo", "test", "tests",
}
SUMMARY_MAX = 1000
MAX_ATTACHMENT = 100 * 1024 * 1024
CONFIRMED = {"confirmed", "verified"}
NEXT = re.compile(r"下一步|下一轮|接下来|待办|待验证|尚需|还需|尚未完成|未完成|后续计划|阻塞项|剩余工作|待处理|\b(?:next steps?|todo|remaining)\b", re.I)
CHOICE = re.compile(r"最终决定|已决定|决定采用|已确定|确定采用|决策[：:]|decision:|we decided\b", re.I)


def wants_refresh(query):
    return bool(FRESH.search(query) and not PUBLIC_RELEASE.search(query))


def wants_recall(query):
    return bool(HISTORY.search(query) or VERSION_HISTORY.search(query)
                or RECALL_REQUEST.search(query) or ISSUE_QUERY.search(query)
                or ARTIFACT_INTENT.search(query) or wants_refresh(query)) and not PUBLIC_RELEASE.search(query)


def _word_matcher(word):
    if re.fullmatch(r"[\u3400-\u9fff]+", word):
        return lambda text: word in text
    pattern = re.compile(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])")
    return lambda text: word in text and bool(pattern.search(text))


def _project_key(value):
    if not isinstance(value, str):
        value = str(value or "")
    value = value.strip().rstrip("\\/")
    if not value:
        return ""
    try:
        value = component(re.split(r"[\\/]", value)[-1], 72)
    except ValueError:
        return ""
    return value.casefold()


def _matches_project_keys(left, right):
    if not left or not right:
        return False
    if left == right:
        return True
    # Only ignore conventional repository prefixes/suffixes, never an arbitrary shared token.

    def base(key):
        return [part for part in re.split(r"[-_. ]+", key) if part and part not in GENERIC_PROJECT_TOKENS]

    parts = base(left)
    return sum(map(len, parts)) >= 3 and parts == base(right)


def _in_project(note, project):
    key = _project_key(project)
    return any(_matches_project_keys(_project_key(note.get(field)), key) for field in ("topic", "project"))


def project_in_list(project, items):
    key = _project_key(project)
    return any(_matches_project_keys(_project_key(item), key) for item in items)


def read_privacy(home):
    path = Path(home) / "privacy.json"
    rules = {"local_only_projects": [], "excluded_projects": [], "mute_until": 0.0}
    if path.is_symlink():
        raise ValueError("隐私设置不能是符号链接")
    if path.exists():
        data = read_json(path)
        if not isinstance(data, dict):
            raise ValueError("隐私设置无效")
        rules.update(data)
        for key in ("local_only_projects", "excluded_projects"):
            if not isinstance(rules[key], list) or not all(isinstance(p, str) and p.strip() for p in rules[key]):
                raise ValueError("项目隐私设置无效")
        if not isinstance(rules["mute_until"], (int, float)):
            raise ValueError("静音设置无效")
    return rules


def _matches_filename(note, query):
    for filename in note["files"]:
        name = filename.casefold()
        if query in (name, Path(name).stem):
            return True
        if "." in name and name in query and _word_matcher(name)(query):
            return True
    return False


def _task_matches(scoped, query, project):
    """Look for the named task, without scoring the project or response instructions."""
    subject = re.split(r"[。！？!?;；\n]|\.\s", query, 1)[0].casefold()
    subject = IGNORE.sub(" ", subject)
    subject = re.sub(r"处理|推进|修复|优化|完成|任务|问题|工作|项目|进展|决定|待办|下一步|今天|昨天|"
                     r"\b(?:continue|resume|pick up|the|on|with|for|and|project|work|tasks?|todo|decisions?)\b",
                     " ", subject)
    words = set(re.findall(r"[a-z0-9_-]{2,}|[\u3400-\u9fff]{2,}", subject))
    terms = [_word_matcher(w) for w in words - {project.casefold()}]
    if not terms:
        return []
    scored = []
    for note in scoped:
        text = (note["title"] + " " + note["summary"]).casefold()
        score = sum(test(text) for test in terms)
        if score:
            scored.append((score, note))
    return [n for _, n in sorted(scored, key=lambda pair: -pair[0])]


def _rank_matches(notes, query, automatic, need_attachment, *, contextual=False, project=""):
    text = IGNORE.sub(" ", VERSION_HISTORY.sub(" ", query.casefold()))
    words = re.findall(r"[a-z0-9_-]{2,}|[\u3400-\u9fff]{2,}", text)
    matchers = [_word_matcher(word) for word in words]
    grams = {word[i:i+2] for word in words if re.fullmatch(r"[\u3400-\u9fff]+", word)
             for i in range(len(word) - 1)}
    matches = []
    file_hits = set()
    routine = contextual and not wants_recall(query)
    strong = [_word_matcher(word) for word in words if word.isascii() and len(word) >= 3
              and word not in {"the", "this", "and", "that", "for", "with", "use", "fix", "from", "what", "how"}]
    triples = {word[i:i+3] for word in words if not word.isascii() for i in range(len(word) - 2)}
    requested = query.strip().casefold()
    for note in notes:
        if not note["current"]:
            continue
        head = (note["topic"] + " " + note["title"]).casefold()
        body = note["summary"].casefold()
        if routine and not (any(test(head) or test(body) for test in strong)
                            or any(term in head or term in body for term in triples)):
            continue
        score = sum(8 if match(head) else 3 if match(body) else 0 for match in matchers)
        score += sum(2 if gram in head else 1 if gram in body else 0 for gram in grams)
        # Match names as a whole so a common extension doesn't flood the results.
        if note["files"] and _matches_filename(note, requested):
            file_hits.add(note["id"])
        if score or note["id"] in file_hits:
            matches.append((score, note))
    peak = max((score for score, _ in matches), default=0)
    threshold = max(3 if automatic else 1, (peak + 1) // 2)
    plausible = [row for row in matches if row[0] >= threshold or row[1]["id"] in file_hits]

    def rank(row):
        score, note = row
        in_proj = bool(project) and _in_project(note, project)
        is_progress = note.get("kind") in {"progress", "summary"}
        return (note["id"] in file_hits, need_attachment and bool(note["files"]),
                in_proj, note["state"] in CONFIRMED or (in_proj and is_progress),
                score, note["date"], note["id"])

    return [note for _, note in sorted(plausible, key=rank, reverse=True)], file_hits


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
    def slot(note):
        if note.get("kind") in {"progress", "summary"}:
            return note["topic"], note["kind"]
        return note["topic"], note["title"]

    by_id = {n["id"]: slot(n) for n in notes}
    states = {n["id"]: n["state"] for n in notes}
    return {parent for n in notes
            for parent in [n["previous"], *n.get("supersedes", [])]
            if by_id.get(parent) == slot(n)
            and (n["state"] in CONFIRMED or states.get(parent) not in CONFIRMED)}


def _result(note):
    item = {key: note[key] for key in ("id", "title", "topic", "state", "source", "date", "current", "pending")}
    if note.get("kind"):
        item["kind"] = note["kind"]
    if note["conflicts"]:
        item.update(conflict=True, conflict_count=len(note["conflicts"]))
    return item


def check_archive_key(key, record_id):
    parts = key_parts(key)
    if len(parts) == 4 and parts[0] == "主题":
        if parts[2] == "文件" and parts[3].startswith(record_id + "-"):
            return
        if parts[2] == "说明" and re.fullmatch(r"\d{4}-\d{2}-\d{2}-" + record_id + r"-.+\.md", parts[3]):
            return
    raise ValueError("归档路径与记录不匹配")


class StaleRevision(ValueError):
    """The dashboard's selected versions are no longer current."""


class CloudMem:
    def __init__(self, home: Path, drive: Drive | None = None):
        self.home = home.resolve()
        if drive is None and not (self.home / "config.json").exists():
            raise ValueError(f"未找到 {self.home / 'config.json'}，新库请先运行 cloudmem setup 或指定 --home")
        self.home.mkdir(parents=True, exist_ok=True)
        self.drive = drive if drive is not None else load_drive(read_json(self.home / "config.json"))
        self.db = self.home / "index.db"
        initialize_index(self.home)

    def connect(self):
        return sqlite3.connect(self.db, timeout=10)

    def _rows(self, query, pending_only):
        if pending_only:
            query += " WHERE pending=1"
        with closing(self.connect()) as db:
            return [(json.loads(data), bool(pending)) for data, pending in db.execute(query)]

    def rows(self, *, pending_only=False):
        return self._rows("SELECT data, pending FROM notes", pending_only)

    def tombstone_rows(self, *, pending_only=False):
        return self._rows("SELECT data, pending FROM tombstones", pending_only)

    def indexed_notes(self):
        """Build a local read view shared by recall, list and the dashboard."""
        rows = self.rows()
        mapping = projects.names(self.home, (n["topic"] for n, _ in rows))
        replaced = replaced_ids(note for note, _ in rows)
        notes = {}
        heads = defaultdict(list)
        for note, pending in rows:
            key = note["id"]
            canonical = projects.resolve(mapping, note["topic"])
            if canonical != note["topic"]:
                note["original_topic"], note["topic"] = note["topic"], canonical
            # Each row was freshly decoded. Never write display fields back to storage.
            note.update(current=key not in replaced, pending=pending, conflicts=[],
                        files=[f["name"] for f in note["files"]])
            notes[key] = note
            if note["current"] and note["state"] in CONFIRMED:
                heads[note["topic"], note["title"]].append(key)
        for ids in heads.values():
            if len(ids) > 1:
                for key in ids:
                    notes[key]["conflicts"] = ids
        return notes

    def _known_ids(self):
        with closing(self.connect()) as db:
            return {row[0] for row in db.execute("""
                SELECT id FROM notes UNION ALL SELECT id FROM tombstones
                UNION ALL SELECT target FROM tombstones
            """)}

    def tombstoned_targets(self):
        with closing(self.connect()) as db:
            return {target for (target,) in db.execute("SELECT target FROM tombstones")}

    def project_name(self, topic, content=""):
        with closing(self.connect()) as db:
            known = [r[0] for r in db.execute("SELECT DISTINCT json_extract(data, '$.topic') FROM notes")]
        return projects.resolve(projects.names(self.home, known), topic, incoming=True, content=content)

    def queue(self, candidate, *, replace_current=False, expected_heads=None, pending=True, local_only=False):
        if not isinstance(candidate, dict):
            raise ValueError("归档需要 JSON 对象")
        title = clean(candidate.get("title", ""), 100, True)
        topic = component(clean(candidate.get("topic", ""), 72, True))
        summary = clean(candidate.get("summary", ""), SUMMARY_MAX, True)
        restricted = read_privacy(self.home)["local_only_projects"]
        local_only = local_only or project_in_list(topic, restricted)
        topic = self.project_name(topic, title + " " + summary)
        local_only = local_only or project_in_list(topic, restricted)
        source = clean(candidate.get("source", ""), 200)
        state = candidate.get("state", "draft")
        if state not in {"draft", "confirmed", "verified", "artifact"}:
            raise ValueError("无效的归档状态")
        kind = candidate.get("kind")
        if kind is not None and kind not in {"decision", "preference", "lesson", "progress", "summary"}:
            raise ValueError("无效的记忆类别")
        previous = candidate.get("previous")
        if previous is not None and (not isinstance(previous, str) or not ID.fullmatch(previous)):
            raise ValueError("无效的上一版本")
        supersedes = candidate.get("supersedes", [])
        if not isinstance(supersedes, list) or len(supersedes) > 5:
            raise ValueError("每条记录最多关联五个被替换版本")
        if any(not isinstance(item, str) or not ID.fullmatch(item) for item in supersedes):
            raise ValueError("无效的被替换版本")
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
            if path.suffix.lower() in {".md", ".txt", ".svg", ".json", ".yaml", ".yml", ".toml", ".csv", ".ini", ".log"}:
                with path.open(encoding="utf-8", errors="replace") as handle:
                    if any(SECRET.search(line) for line in handle):
                        raise ValueError("文本附件含疑似凭证")
            if any(meta["name"].casefold() == name.casefold() for _, meta in attachments):
                raise ValueError("同一条记录中的附件不能重名")
            attachments.append((path, {"name": name, "sha256": file_hash(path)}))
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            canonical = topic
            parent_topic = None
            for parent in filter(None, [previous, *supersedes]):
                row = db.execute("SELECT data FROM notes WHERE id=?", (parent,)).fetchone()
                if not row:
                    continue
                prior = json.loads(row[0])
                if self.project_name(prior["topic"]) == canonical:
                    if parent_topic and parent_topic != prior["topic"]:
                        raise ValueError("不能跨原始项目替换多个版本")
                    topic = parent_topic = prior["topic"]
                same_slot = (prior["topic"], prior["title"]) == (topic, title)
                if expected_heads and kind is None and prior.get("kind"):
                    kind = prior["kind"]
                if kind in {"progress", "summary"} and prior.get("kind") == kind:
                    same_slot = prior["topic"] == topic
                if not same_slot:
                    raise ValueError("只能替换本库中同主题、同标题的已有记录")
            # Check the UI snapshot and resolve CLI corrections under the same write lock.
            correct = replace_current and previous is None and state in CONFIRMED
            if expected_heads is not None or correct:
                notes = [json.loads(data) for (data,) in db.execute("SELECT data FROM notes")]
                replaced = replaced_ids(notes)
                current = {n["id"]: n for n in notes if n["id"] not in replaced
                           and n["topic"] == topic and n["title"] == title}
                confirmed = {key for key, n in current.items() if n["state"] in CONFIRMED}
                if expected_heads is not None and (
                        not expected_heads.issubset(current)
                        or (expected_heads & confirmed and expected_heads != confirmed)):
                    raise StaleRevision("版本已变动，请刷新后重试")
                if correct and len(confirmed) == 1:
                    previous, = confirmed
                    head = current[previous]
                    if head["summary"] == summary and not attachments and not head["files"]:
                        return {"status": "duplicate", "id": previous}
            identity = {"topic": topic, "title": title, "summary": summary, "state": state,
                        "previous": previous, "files": [meta for _, meta in attachments]}
            if kind is not None:
                identity["kind"] = kind
            supersedes = sorted(set(supersedes) - {previous})
            if supersedes:
                identity["supersedes"] = supersedes
            writer = db.execute("SELECT value FROM meta WHERE name='writer'").fetchone()[0]
            event_id = hashlib.sha256(json_bytes([writer, identity])).hexdigest()[:24]
            if db.execute("SELECT 1 FROM notes WHERE id = ?", (event_id,)).fetchone():
                return {"status": "duplicate", "id": event_id}
            if db.execute("SELECT 1 FROM tombstones WHERE target = ?", (event_id,)).fetchone():
                raise ValueError("这条内容已被删除；如需重新保存，请修改摘要或标题后再试")
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            note = {**identity, "id": event_id, "source": source, "date": now}
            if local_only:
                note["local_only"] = True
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
            db.execute("INSERT INTO notes VALUES (?, ?, ?)",
                       (event_id, json_bytes(note).decode(), 1 if pending and not local_only else 0))
        return {"status": "queued", "id": event_id}

    def forget(self, event_id, source=""):
        if not ID.fullmatch(event_id):
            raise ValueError("无效的记录 ID")
        source = clean(source or "", 200)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data, pending FROM notes WHERE id=?", (event_id,)).fetchone()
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
                if note.get("local_only"):
                    tombstone["local_only"] = True
                event_dir = self.home / "outbox" / tombstone_id
                event_dir.mkdir(parents=True, exist_ok=True)
                atomic_write(event_dir / "change.json", json_bytes(tombstone))
                db.execute("DELETE FROM notes WHERE id=?", (event_id,))
                tombstone_pending = 0 if note.get("local_only") else 1
                db.execute("INSERT INTO tombstones (id, target, data, pending) VALUES (?, ?, ?, ?)",
                           (tombstone_id, event_id, json_bytes(tombstone).decode(), tombstone_pending))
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

    def sync_lock(self):
        return exclusive_lock(self.home / "sync.lock")

    def sync(self, maximum_age=0, *, pull_only=False, publish_ids=None):
        with self.sync_lock() as acquired:
            if not acquired:
                return {"status": "already_syncing"}
            return self.sync_drive(maximum_age, pull_only=pull_only, publish_ids=publish_ids)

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

    def sync_drive(self, maximum_age, *, pull_only=False, publish_ids=None):
        selected = None if publish_ids is None else set(publish_ids)
        with closing(self.connect()) as db, db:
            previous = db.execute("SELECT value FROM meta WHERE name='last_sync'").fetchone()
            if selected is None:
                has_pending = bool(
                    db.execute("SELECT 1 FROM notes WHERE pending=1 LIMIT 1").fetchone()
                    or db.execute("SELECT 1 FROM tombstones WHERE pending=1 LIMIT 1").fetchone())
            else:
                note_ids = {row[0] for row in db.execute("SELECT id FROM notes WHERE pending=1")}
                tomb_ids = {row[0] for row in db.execute("SELECT id FROM tombstones WHERE pending=1")}
                has_pending = bool((note_ids | tomb_ids) & selected)
            has_pending = not pull_only and has_pending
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
            restricted = read_privacy(self.home)["local_only_projects"]
            for note, _ in self.rows(pending_only=True):
                if restricted and (project_in_list(note["topic"], restricted)
                                   or project_in_list(self.project_name(note["topic"]), restricted)):
                    continue
                if (selected is not None and note["id"] not in selected) or note.get("local_only"):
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
            for tombstone, _ in self.tombstone_rows(pending_only=True):
                if selected is not None and tombstone["id"] not in selected:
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
        known = self._known_ids()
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
                    or note.get("kind") not in (None, "decision", "preference", "lesson", "progress", "summary")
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

    def recall(self, query, automatic=False, maximum=None, *, include_history=False, compact=False,
               limit=1, contextual=False, project="", project_only=False, notes=None):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
            raise ValueError("limit 应在 1–10 之间")
        if maximum is None:
            maximum = 750 if limit == 1 else min(3000, limit * 520)
        include_history = include_history or bool(VERSION_HISTORY.search(query))
        if automatic and not contextual and not wants_recall(query):
            return []
        notes = self.indexed_notes() if notes is None else notes
        artifact = bool(ARTIFACT_INTENT.search(query))
        need_attachment = artifact or bool(ATTACHMENT_QUERY.search(query))
        issue = bool(ISSUE_QUERY.search(query))
        scoped = [n for n in notes.values() if project and n["current"] and _in_project(n, project)]
        def recent(n):
            return n["date"], n["id"]

        if project_only:
            # Reserve slots before applying the limit so a burst of reports cannot bury a decision.
            scoped.sort(key=recent, reverse=True)
            hits = _task_matches(scoped, query, project)
            # A lone draft is too weak to displace the project's current decisions.
            if len(hits) > 1 or (hits and hits[0]["state"] in CONFIRMED):
                scoped = hits
            progress = [n for n in scoped if n.get("kind") in {"progress", "summary"}]
            decisions = [n for n in scoped if n["state"] in CONFIRMED]
            decisions.sort(key=lambda n: n.get("kind") != "decision")
            tasks = [n for n in scoped if NEXT.search(n["title"] + " " + n["summary"])]
            conflicts = [n for n in decisions if n["conflicts"]]
            files = [n for n in scoped if n["files"] or n["state"] == "artifact"]
            file_hits = {n["id"] for n in files}
            ranked = (hits[:1] + progress[:1] + decisions[:1] + tasks[:2] + conflicts[:1] + files[:1]
                      + decisions + tasks + scoped)
        else:
            ranked, file_hits = _rank_matches(notes.values(), query, automatic, need_attachment,
                                              contextual=contextual, project=project)
            if contextual and scoped and (artifact or issue):
                if artifact:
                    preferred = [n for n in scoped if n["files"] or n["state"] == "artifact"
                                 or ATTACHMENT_QUERY.search(n["title"] + " " + n["summary"])]
                    preferred.sort(key=lambda n: (n["id"] in file_hits, bool(n["files"]), recent(n)), reverse=True)
                    file_hits.update(n["id"] for n in preferred)
                else:
                    preferred = [n for n in scoped if n.get("kind") == "lesson"]
                    preferred.sort(key=recent, reverse=True)
                ranked = preferred + ranked
            elif contextual and ranked and ranked[0]["topic"] not in {"个人偏好", "随记"}:
                if not scoped:
                    scoped = [n for n in notes.values() if n["current"] and n["topic"] == ranked[0]["topic"]]
                progress = max((n for n in scoped if n.get("kind") in {"progress", "summary"}),
                               key=recent, default=None)
                if progress:
                    ranked.insert(1, progress)
        ranked = [notes[key] for key in dict.fromkeys(n["id"] for n in ranked)]
        if not ranked:
            return []

        selected = []
        covered = set()
        remaining = limit
        for note in ranked:
            key = (note["topic"], note["title"])
            if key in covered:
                continue
            selected.append(note)
            if note["state"] in CONFIRMED:
                covered.add(key)
                others = (notes[k] for k in note["conflicts"] if k != note["id"])
                selected.extend(sorted(others, key=lambda n: (n["date"], n["id"]), reverse=True))
            remaining -= 1
            if not remaining:
                break
        best = selected[0]
        previous = notes.get(best["previous"])
        if (include_history and previous and not best["conflicts"] and not previous["current"]
                and previous["state"] in CONFIRMED and previous["topic"] == best["topic"]
                and previous["title"] == best["title"]):
            selected.insert(1, previous)

        results = []
        cap = 360 if len(selected) == 1 else 160 if limit == 1 else 260
        for note in selected:
            if maximum < 90:
                break
            item = _result(note)
            if not compact:
                item["wiki"] = note["wiki"]
            if not compact or need_attachment or note["id"] in file_hits:
                item["files"] = note["files"]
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
            item["summary"] = note["summary"][:min(cap, maximum - overhead - 20)]
            maximum -= len(json.dumps(item, ensure_ascii=False))
            results.append(item)
        return results

    def list_records(self, *, topic=None, include_history=False, limit=20):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit 应在 1–100 之间")
        notes = self.indexed_notes().values()
        topics = Counter(n["topic"] for n in notes if n["current"])
        wanted = self.project_name(topic).strip().casefold() if isinstance(topic, str) else ""
        matched = [n for n in notes if (include_history or n["current"])
                   and (not wanted or n["topic"].casefold() == wanted)]
        matched.sort(key=lambda n: (n["date"], n["id"]), reverse=True)
        results = []
        for note in matched[:limit]:
            item = _result(note)
            item["summary"] = note["summary"][:200]
            if note["files"]:
                item["files"] = note["files"]
            results.append(item)
        return {"total": len(matched), "topics": dict(sorted(topics.items())), "results": results}

    def open(self, event_id, attachment=None, target=None):
        with closing(self.connect()) as db:
            row = db.execute("SELECT data, pending FROM notes WHERE id=?", (event_id,)).fetchone()
        if row is None:
            raise ValueError("没有找到归档记录")
        note, pending = json.loads(row[0]), row[1]
        if attachment is None:
            return self.markdown(note)
        item = next((file for file in note["files"] if file["name"] == attachment), None)
        if item is None or target is None:
            raise ValueError("请选择记录中的附件并指定目标文件")
        if pending or note.get("local_only"):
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
        known = self._known_ids()
        return {"status": "readable" if shared else "empty_or_missing",
                "published_records": len(shared), "available_to_pull": len(shared - known)}

    def status(self):
        with closing(self.connect()) as db:
            total, pending = db.execute("SELECT count(*), coalesce(sum(pending), 0) FROM notes").fetchone()
            tombstones, pending_tombstones = db.execute(
                "SELECT count(*), coalesce(sum(pending), 0) FROM tombstones").fetchone()
            last_sync = db.execute("SELECT value FROM meta WHERE name='last_sync'").fetchone()
        return {"records": total, "pending": pending + pending_tombstones, "tombstones": tombstones,
                "pending_deletions": pending_tombstones,
                "last_sync": datetime.fromtimestamp(float(last_sync[0]), timezone.utc).isoformat() if last_sync else None}
