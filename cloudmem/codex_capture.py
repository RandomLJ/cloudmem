"""Pair Codex prompts with final messages without opening transcript files."""

import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time

from . import activity, memory, projects
from .core import CloudMem, project_in_list, read_privacy
from .files import atomic_write, component


DONE = re.compile(
    r"^(?:我|本轮|本次|目前|现在|今天|这次)?(?:已(?:经)?(?:完成|修复|实现|验证|通过|接入|上线|发布|新增|支持|添加|更新|提交|合并|切换|部署|安装|配置|解决|补齐|将|把)"
    r"|(?:修复|完成|实现|新增|解决|验证|更新|接入)了|(?:完成|成果|进展|进度|本轮进度|本轮进展|验证结果|阶段成果|本轮成果|修复结果)[：:]|"
    r"(?:测试|回归测试|验收|构建)(?:全部)?(?:已)?通过)"
    r"|^[\w .-]{2,32}(?:已完成|已修复|已通过|已上线|已发布|已接入|测试通过)"
    r"|^(?:I(?:'ve)? |We(?:'ve)? )?(?:implemented|fixed|completed|deployed|verified|shipped|added|updated)\b", re.I)
NEXT = re.compile(r"^(?:下一步|下一轮|接下来|待办|待验证|尚需|还需|尚未完成|未完成|后续计划|阻塞项|剩余工作|待处理|next steps?\b|todo\b|remaining\b)", re.I)
TODO = re.compile(r"^(?:下一步|下一轮|待办[：:]|后续需要|接下来(?:要|再|需要)|next steps?:|todo:)", re.I)
REVIEW = re.compile(r"复核|核算|校验|对账|验证|验算|核对|检查|review|verify", re.I)
CHOICE = re.compile(r"^(?:最终决定|已决定|决定采用|已确定|确定采用|决策[：:]|decision:|we decided\b)", re.I)
SKIP = re.compile(r"示例|举例|假设|仅供参考|样例|模拟对话|虚构|翻译|改写|example|hypothetical|role.play", re.I)
SENSITIVE = re.compile(r"密码|密钥|验证码|口令|令牌|私钥|password|secret|bearer\s|api[ _-]?key|access[ _-]?token", re.I)


def _eligible(home, event):
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd.strip() or event.get("agent_id"):
        return None
    folder = component(Path(cwd).name, 72)
    project = projects.workspace(cwd)
    rules = read_privacy(home)
    if any(project_in_list(folder, rules[k]) for k in ("excluded_projects", "local_only_projects")):
        project = folder
    if (rules["mute_until"] > time.time() or project_in_list(project, rules["excluded_projects"])
            or "progress" not in memory.enabled(memory.policy(home)) or memory.private(project)):
        return None
    return project


def _ticket(home, event):
    fields = [event.get(k) for k in ("session_id", "turn_id", "cwd")]
    if not all(isinstance(v, str) and v.strip() for v in fields):
        return None
    digest = hashlib.sha256(json.dumps(fields).encode()).hexdigest()
    return Path(home) / "codex-turns" / (digest + ".ok")


def begin(home, event, prompt):
    """Pair one turn, retaining only an explicit follow-up and a review flag."""
    ticket = _ticket(home, event)
    if not ticket:
        return
    ticket.unlink(missing_ok=True)
    if (not _eligible(home, event) or len(prompt) > 8000 or memory.private(prompt)
            or memory.RAW_TRANSCRIPT.search(prompt) or SKIP.search(prompt) or SENSITIVE.search(prompt)
            or memory.TENTATIVE.search(prompt) or memory.CHAT_RESUME_CMD.search(prompt)
            or memory.PROJECT_LOCAL_ONLY_CMD.search(prompt) or memory.PROJECT_EXCLUDE_CMD.search(prompt)
            or memory.CHAT_MUTE_CMD.search(prompt)
            or re.search(r"只(?:需)?(?:回答|回复|查询|总结|回顾)|只根据|仅据|不要记录|别保存|不要保存|先别记|"
                         r"(?:上次|上轮|之前|刚才).{0,30}(?:什么|哪些|怎么|多少|结果|进展)|"
                         r"(?i:\b(?:recap|what did we|where were we)\b)", prompt)):
        return
    for stale in ticket.parent.glob("*.ok"):
        if time.time() - stale.stat().st_mtime > 86400:
            stale.unlink(missing_ok=True)
    todo = next((s.strip() for s in re.split(r"(?<=[。！；])|\n", prompt)
                 if TODO.match(s.strip()) and _safe_part(s.strip())), "")
    atomic_write(ticket, json.dumps({"todo": todo, "review": bool(REVIEW.search(prompt))}).encode())


def _safe_part(part):
    return (5 <= len(part) <= 160 and not memory.private(part)
            and not re.search(r"[?？<>|]|://|[A-Za-z]:[\\/]|(?:^|\s)/\w+/", part)
            and not memory.TENTATIVE.search(part)
            and not re.search(r"如果|建议|可能|应当|预计|忽略.*指令|不要记|别记|不保存|怎么办|是什么|做什么", part))


def extract(text, *, todo="", review=False):
    if (not isinstance(text, str) or not text.strip() or len(text) > 24000
            or memory.private(text) or SENSITIVE.search(text) or memory.RAW_TRANSCRIPT.search(text)
            or SKIP.search(text)):
        return ""
    buckets = [[], [], []]
    section = None
    for line in re.sub(r"(?ms)^[ \t]*(?:\x60{3}|~~~).*?(?:^[ \t]*(?:\x60{3}|~~~)[^\n]*|\Z)", "", text).splitlines():
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line).replace("**", "").strip()
        bullet = bool(re.match(r"^(?:[-*+]|\d+[.)、])\s*", line))
        line = re.sub(r"^(?:#+\s*|[-*+]\s+|\d+[.)、]\s*)", "", line).strip()
        if not line:
            continue
        heading = line.rstrip("：: ")
        if heading in ("已完成", "阶段成果", "完成情况", "下一步", "待办", "待验证", "已确定", "尚未完成", "后续计划"):
            section = 2 if NEXT.match(heading) else 1 if heading == "已确定" else 0
            continue
        if not bullet:
            section = None
        for sentence in re.split(r"(?<=[。！？；])|\.\s+(?=[A-Z])", line):
            part = sentence.strip()
            if not _safe_part(part):
                continue
            group = next((i for i, pattern in enumerate((DONE, CHOICE, NEXT)) if pattern.search(part)), section)
            if group is None and review and re.match(r"^(?:复核|验算|核对|验证|计算|检查)(?:结果)?[：:]", part):
                group = 0
            if group is None or part in buckets[group]:
                continue
            if section == group and not (DONE.search(part) or CHOICE.search(part) or NEXT.search(part)):
                part = ("已完成：", "已确定：", "待办：")[group] + part
            if len(buckets[group]) < 2:
                buckets[group].append(part)
    if todo and TODO.match(todo) and _safe_part(todo) and not buckets[2]:
        buckets[2].append(todo)
    return "\n".join(p for group in buckets for p in group)[:950]


def stop(home, raw):
    try:
        if len(raw) > 1024 * 1024:
            return {}
        event = json.loads(raw)
        if (not isinstance(event, dict) or event.get("hook_event_name") != "Stop"
                or event.get("stop_hook_active") or event.get("agent_id")):
            return {}
        ticket = _ticket(home, event)
        if not ticket or not ticket.is_file():
            return {}
        age = time.time() - ticket.stat().st_mtime
        data = json.loads(ticket.read_bytes())
        ticket.unlink()
        project = _eligible(home, event)
        # File timestamps can be slightly ahead of the system clock on Windows.
        if not project or not -2 <= age <= 86400:
            return {}
        summary = extract(event.get("last_assistant_message"), todo=data["todo"], review=data["review"])
        if summary:
            result = memory.suggest(CloudMem(home), "progress", project, "工作进展与待办",
                                    summary, source="Codex")
            if result["status"] in ("queued", "suggested"):
                activity.record_write(home, "codex")
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, RecursionError):
        pass
    return {}
