"""Pair Codex prompts with final messages without opening transcript files."""

import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from . import activity, memory, projects
from .core import CHOICE, NEXT, CloudMem, project_in_list, read_privacy
from .files import atomic_write, component


DONE = re.compile(
    r"^(?:我|我们|本轮|本次|目前|现在|今天|这次|现)?(?:"
    r"已(?:经)?(?:正式|成功|顺利|全部|重新|同步|自动|彻底|基本|初步)?(?:完成|修复|实现|验证|通过|接入|上线|发布|新增|支持|添加|更新|提交|合并|合入|切换|部署|安装|配置|解决|补齐|补全|优化|重构|调整|降低|提升|清理|移除|删除|创建|生成|编写|撰写|整理|推送|打通|收录|完善|改进|落地|归档|导出|迁移|改造|精简|压缩|升级|将|把)"
    r"|(?:完成|修复|实现|新增|解决|验证|更新|接入|发布|优化|重构|调整|降低|提升|提交|合并|合入|推送|补齐|补全|完善|清理|编写|整理|推进|打通|收录|落地|改进|迁移|升级)了"
    r"|(?:(?<=本轮)|(?<=本次)|(?<=今天)|(?<=这次))(?:完成|修复|实现|新增|解决|验证|更新|接入|发布|优化|重构|调整|降低|提升|提交|合并|合入|推送|补齐|补全|完善|清理|编写|整理|推进|打通|收录|落地|改进|迁移|升级)"
    r"|(?:完成|成果|进展|进度|本轮进度|本轮进展|验证结果|测试结果|验收结果|阶段成果|本轮成果|修复结果|核心改动|主要改动|本次改动|改动总结|修改内容|变更内容|总结|结论|发布结果)[：:]"
    r"|(?:测试|回归测试|单元测试|验收|构建|检查)(?:全部)?(?:均)?(?:已)?通过)"
    r"|^[\w .\-/\u3400-\u9fff]{2,36}?(?:已(?:经)?(?:正式|成功|顺利|全部|被.{1,30}?)?(?:完成|修复|通过|上线|发布|接入|收录|合并|合入|提交|推送|更新|优化|落地|就绪|生效)|测试(?:全部)?通过|回归通过|验收通过)"
    r"|^(?:I(?:'ve)? |We(?:'ve)? )?(?:implemented|fixed|completed|deployed|verified|shipped|released|published|added|updated|merged|pushed|refactored|optimized|improved|resolved|created|built|configured|enabled|migrated|documented|tested)\b"
    r"|\b(?:all )?\d+\s+tests?\s+passed\b",
    re.I,
)
DONE_BULLET = re.compile(
    r"^(?:(?:完成|修复|实现|新增|支持|添加|更新|提交|合并|合入|发布|上线|接入|优化|重构|调整|降低|提升|解决|补齐|补全|完善|清理|移除|编写|整理|推送|验证|通过|推进|打通|收录|落地|改进|迁移|升级|精简|压缩)"
    r"|(?:add(?:ed)?|fix(?:ed)?|update(?:d)?|implement(?:ed)?|release(?:d)?|publish(?:ed)?|ship(?:ped)?|merge(?:d)?|improv(?:e|ed)|optimiz(?:e|ed)|refactor(?:ed)?|verif(?:y|ied)|clean(?:ed)?|remov(?:e|ed)|support(?:ed)?)\b)",
    re.I,
)
TODO = re.compile(r"^(?:下一步|下一轮|待办[：:]|后续需要|接下来(?:要|再|需要)|next steps?:|todo:)", re.I)
REVIEW = re.compile(r"复核|核算|校验|对账|验证|验算|核对|检查|review|verify", re.I)

PROMPT_OPT_OUT = re.compile(r"不要记录|别保存|不要保存|先别记|仅本次", re.I)
PROMPT_RECAP = re.compile(
    r"只(?:需)?(?:回答|回复|查询|总结|回顾)|只根据|仅据|"
    r"(?:上次|上轮|之前|刚才).{0,30}(?:什么|哪些|怎么|多少|结果|进展)|"
    r"\b(?:recap|what did we|where were we)\b",
    re.I,
)
PROMPT_EXAMPLE_ONLY = re.compile(
    r"^(?:请|帮我|麻烦)?(?:举个?例子|举例(?:说明)?|给(?:我)?个?示例|模拟对话|角色扮演|"
    r"假设(?:一下|你是)|假定(?:你是)|role[- ]?play\b|hypothetical\b|for example\b)",
    re.I,
)
REPLY_HARD_OPT_OUT = re.compile(
    r"请(?:勿|不要|别)(?:再|自动)?(?:记住|保存|记录|归档|同步|上传)"
    r"|(?:这(?:次|条|段|轮)|本(?:次|条|段|轮))(?:内容|消息|决定|结果)?[，, ]*(?:不要|别|请勿)(?:记住|保存|记录|归档)"
    r"|仅本次|不记忆"
    r"|\b(?:do not|don't|don’t)\s+(?:save|remember|record|store)\s+(?:this|these|it|anything)\b",
    re.I,
)
SEGMENT_EXAMPLE = re.compile(
    r"^(?:示例|举例|样例|假设|假定|仅供参考|模拟对话|虚构(?:示例|场景|案例)?|译文|翻译结果|改写结果|改写后|"
    r"example|for example|e\.g\.|sample|hypothetical|role[- ]?play)\s*[：:，,]"
    r"|仅供参考|模拟对话|只是(?:一)?个例子|举个例子|假设(?:情况|场景)|仅用于演示"
    r"|\b(?:for example|hypothetical|role[- ]?play|placeholder)\b",
    re.I,
)
PLACEHOLDER_URL = re.compile(r"(?:https?://)?(?:www\.)?example\.(?:org|com|net)\b", re.I)
WORK_SIGNAL = re.compile(
    r"\bv?\d+\.\d+\.\d+\b"
    r"|\b(?:PR\s*#\d+|commit\s+[0-9a-f]{6,}|release|tag\s+v?\d)\b"
    r"|(?:测试|用例|回归|构建|验收).{0,8}(?:全部)?(?:通过|全绿|PASS|OK)"
    r"|\b\d+\s+(?:tests?|checks?|specs?)\s+(?:passed|passing|ok)\b"
    r"|(?:[\w\-./]+\.(?:py|js|mjs|ts|tsx|md|json|ya?ml|toml|css|html|sh|ps1|go|rs|java))\b"
    r"|(?:推送到|推到|合入|合并到|发布到|收录到|上线到|部署到|提交到)\s*[\w\-./#]+",
    re.I,
)
PROSE_WORK_VERB = re.compile(
    r"完成|修复|实现|发布|上线|优化|重构|调整|更新|提交|合并|推送|推到|验证|通过|全绿|接入|收录|补齐|补全|完善|改进|改动|修改|落地|解决|降低|提升|"
    r"\b(?:implemented|fixed|completed|released|published|shipped|merged|pushed|updated|verified|optimized|refactored|resolved|modified|changed)\b",
    re.I,
)
HEADING_DONE = {
    "已完成", "阶段成果", "完成情况", "本轮成果", "本轮进展", "进展", "本次改动", "主要改动",
    "核心改动", "修改内容", "变更内容", "改动总结", "总结", "结论", "验证结果", "测试结果",
    "验收结果", "发布情况", "done", "completed", "summary", "changes", "what changed",
    "verification", "results",
}
HEADING_CHOICE = {"已确定", "已决定", "关键决策", "设计决策", "decisions", "decision"}
HEADING_NEXT = {
    "下一步", "待办", "待验证", "尚未完成", "后续计划", "后续建议", "剩余工作", "遗留问题",
    "next steps", "next step", "todo", "remaining", "follow-up",
}
HEADING_SKIP = {"示例", "举例", "样例", "模拟对话", "参考示例", "example", "examples", "sample", "mock"}
TABLE_HEADERS = {
    "检查项", "实际结果", "时间", "实际完成的工作", "触发过滤的内容", "改进方向", "具体做法",
    "助手答复", "提取结果", "项目", "说明", "状态", "结果", "item", "status", "result", "metric", "field",
}

FENCED_CODE = re.compile(r"(?ms)^[ \t]*(?:\x60{3}|~~~).*?(?:^[ \t]*(?:\x60{3}|~~~)[^\n]*|\Z)")
INLINE_CODE = re.compile(r"\x60[^\x60\n]+\x60")
MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
BARE_URL = re.compile(r"(?:[（(]\s*(?:详见|见|链接[：:]?)?\s*)?https?://[^\s)）】\]>]+(?:\s*[）)])?")
ABS_WIN_PATH = re.compile(r"[A-Za-z]:[\\/][^\s，。；！？、（）()\"'\x60]+")
ABS_UNIX_PATH = re.compile(r"(?<![\w.])/(?:Users|home|var|tmp|opt|etc|root|mnt|srv)/[^\s，。；！？、（）()\"'\x60]+")
HEADING_PREFIX = re.compile(r"^(?:[一二三四五六七八九十]+[、.．]\s*|\d+[.)、]\s*)")




def _norm_cwd(cwd):
    raw = cwd.strip()
    try:
        return os.path.normcase(str(Path(raw).resolve()))
    except OSError:
        return os.path.normcase(os.path.normpath(raw))


def _check_eligible(home, event):
    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd.strip() or event.get("agent_id"):
        return None, "ineligible"
    folder = component(Path(cwd).name, 72)
    project = projects.workspace(cwd)
    rules = read_privacy(home)
    if any(project_in_list(folder, rules[k]) for k in ("excluded_projects", "local_only_projects")):
        project = folder
    if rules["mute_until"] > time.time():
        return None, "muted"
    if project_in_list(project, rules["excluded_projects"]):
        return None, "excluded_project"
    if "progress" not in memory.enabled(memory.policy(home)):
        return None, "policy_disabled"
    if memory.private(project):
        return None, "prompt_opt_out"
    return project, None


def _eligible(home, event):
    return _check_eligible(home, event)[0]


def _ticket_base(home, event, *, normalize=True):
    fields = [event.get(k) for k in ("session_id", "turn_id", "cwd")]
    if not all(isinstance(v, str) and v.strip() for v in fields):
        return None
    if normalize:
        fields = [fields[0].strip(), fields[1].strip(), _norm_cwd(fields[2])]
    digest = hashlib.sha256(json.dumps(fields).encode()).hexdigest()
    return Path(home) / "codex-turns" / digest


def _ticket(home, event):
    base = _ticket_base(home, event, normalize=True)
    return base.with_suffix(".ok") if base else None


def _cleanup_tickets(folder):
    if not folder.is_dir():
        return
    now = time.time()
    for pattern in ("*.ok", "*.skip"):
        for stale in folder.glob(pattern):
            try:
                if now - stale.stat().st_mtime > 86400:
                    stale.unlink(missing_ok=True)
            except OSError:
                continue


def mark_agent_write(home, turn_key, project, kind):
    """Only an exact live ticket can suppress this turn's Stop fallback."""
    if kind not in ("progress", "summary") or not re.fullmatch("[a-f0-9]{64}", turn_key or ""):
        return
    path = Path(home) / "codex-turns" / (turn_key + ".ok")
    try:
        data = json.loads(path.read_bytes())
        if isinstance(data, dict) and project_in_list(project, [data.get("project", "")]):
            data["agent_saved"] = True
            atomic_write(path, json.dumps(data).encode())
    except (OSError, ValueError, TypeError):
        pass


def _prompt_skip_reason(home, event, prompt):
    if not isinstance(prompt, str) or not prompt.strip():
        return None, "prompt_quiet"
    if len(prompt) > 16000:
        return None, "prompt_too_long"
    stripped = prompt.strip()
    if memory.QUIET.fullmatch(stripped):
        return None, "prompt_quiet"
    project, reason = _check_eligible(home, event)
    if not project:
        return None, reason
    if (memory.CHAT_RESUME_CMD.search(prompt) or memory.PROJECT_LOCAL_ONLY_CMD.search(prompt)
            or memory.PROJECT_EXCLUDE_CMD.search(prompt) or memory.CHAT_MUTE_CMD.search(prompt)):
        return None, "privacy_cmd"
    if memory.has_secret(prompt):
        return None, "prompt_secret"
    if memory.OPT_OUT.search(prompt) or PROMPT_OPT_OUT.search(prompt):
        return None, "prompt_opt_out"
    if memory.RAW_TRANSCRIPT.search(prompt):
        return None, "prompt_transcript"
    if PROMPT_RECAP.search(prompt):
        return None, "prompt_recap"
    if PROMPT_EXAMPLE_ONLY.search(stripped):
        return None, "prompt_example"
    return project, None


def begin(home, event, prompt):
    """Pair one turn with its project, optional follow-up and review flag."""
    base = _ticket_base(home, event, normalize=True)
    if not base:
        return
    ticket = base.with_suffix(".ok")
    skip_marker = base.with_suffix(".skip")
    ticket.unlink(missing_ok=True)
    skip_marker.unlink(missing_ok=True)
    _cleanup_tickets(ticket.parent)
    project, skip_reason = _prompt_skip_reason(home, event, prompt)
    if skip_reason:
        if skip_reason != "ineligible" and Path(home).is_dir():
            try:
                atomic_write(skip_marker, json.dumps({"reason": skip_reason}).encode())
            except OSError:
                pass
        return
    todo = next((s.strip() for s in re.split(r"(?<=[。！；])|\n", prompt)
                 if TODO.match(s.strip()) and _safe_part(_clean_part(s.strip()), allow_suggest=True)), "")
    atomic_write(ticket, json.dumps({
        "todo": _clean_part(todo) if todo else "",
        "review": bool(REVIEW.search(prompt)),
        "project": project,
    }).encode())


def _shorten_path(match):
    value = match.group(0).rstrip(".,;:!?")
    name = re.split(r"[\\/]", value)[-1]
    return name if name else ""


def _clean_part(part):
    part = re.sub(r"^(?:好消息|好消息来了)[，,！!：:]\s*", "", part)
    part = MARKDOWN_LINK.sub(r"\1", part)
    part = BARE_URL.sub("", part)
    part = ABS_WIN_PATH.sub(_shorten_path, part)
    part = ABS_UNIX_PATH.sub(_shorten_path, part)
    part = part.replace("**", "").replace("__", "").replace("\x60", "")
    part = re.sub(r"[，,]\s*(?:详见|见|查看|参考|链接[：:]?)\s*[。！!]?$", "。", part)
    part = re.sub(r"\s+", " ", part).strip(" -*•\t")
    part = re.sub(r"[（(]\s*[）)]", "", part).strip()
    if len(part) > 220:
        clipped = part[:220]
        cut = max(clipped.rfind("。"), clipped.rfind("；"), clipped.rfind("，"), clipped.rfind(";"), clipped.rfind(","))
        part = (clipped[:cut + 1] if cut >= 80 else clipped[:219] + "…").strip()
    return part


def _safe_part(part, *, allow_suggest=False):
    if not (5 <= len(part) <= 220):
        return False
    if re.fullmatch(r"(?:下一步|接下来|后续|下一轮)(?:我的|的)?(?:建议|计划|工作|方向)?[：:]?", part):
        return False
    if memory.has_secret(part) or memory.OPT_OUT.search(part):
        return False
    if re.search(r"[?？]|<(?:script|system|/?instruction)", part, re.I):
        return False
    if memory.TENTATIVE.search(part):
        return False
    blocked = (r"如果|假如|倘若|可能|应当|预计|忽略.*指令|不要记|别记|不保存|怎么办|是什么|做什么"
               if allow_suggest else
               r"如果|假如|倘若|建议|可能|应当|预计|忽略.*指令|不要记|别记|不保存|怎么办|是什么|做什么")
    return not re.search(blocked, part)


def _parse_table_line(raw_line):
    stripped = raw_line.strip()
    if not (stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2):
        return None
    if re.match(r"^\|[\s:-]+(?:\|[\s:-]+)+\|$", stripped):
        return ""
    cells = [re.sub(r"^[✅✔☑]\s*", "", c.strip()) for c in stripped.strip("|").split("|")]
    cells = [c for c in cells if c]
    if not cells or any("❌" in c for c in cells):
        return ""
    if all(c.casefold() in TABLE_HEADERS for c in cells):
        return ""
    if len(cells) >= 2 and re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?|\d+", cells[0]):
        cells = cells[1:]
    if len(cells) == 2:
        return f"{cells[0]}：{cells[1]}"
    return "，".join(cells)


def _heading_section(raw_line):
    stripped = raw_line.strip()
    is_md_heading = bool(re.match(r"^#{1,6}\s+", stripped))
    is_bold_heading = bool(re.fullmatch(r"\*\*[^*\n]{1,40}\*\*[：:]?", stripped))
    clean_heading = re.sub(r"^#+\s*", "", stripped).replace("**", "").strip()
    clean_heading = HEADING_PREFIX.sub("", clean_heading).rstrip("：: ")
    key = clean_heading.casefold()
    heading_like = is_md_heading or is_bold_heading or stripped.endswith(("：", ":"))
    if key in HEADING_SKIP or (heading_like and re.match(
            r"^(?:示例|举例|样例|虚构|假设|模拟对话|examples?\b|samples?\b)", key)):
        return "skip", True
    if key in HEADING_NEXT:
        return 2, True
    if key in HEADING_CHOICE:
        return 1, True
    if key in HEADING_DONE:
        return 0, True
    if is_md_heading:
        return None, True
    if is_bold_heading:
        return None, False
    return "plain", False


def _classify_sentence(part, *, bullet, from_table, review, section):
    if from_table and not WORK_SIGNAL.search(part):
        return None
    if re.search(r"(?:命中数|命中率|耗时|消耗|准确率|通过率).{0,24}从\s*\d.{0,24}(?:提高|降低|减少|提升|缩短|增加)到?了?\s*\d", part):
        return 0
    for i, pattern in enumerate((DONE, CHOICE, NEXT)):
        if pattern.match(part):
            return i
    if re.match(r"^(?:这轮|本轮|本次|这次).{1,100}已(?:经)?完成", part):
        return 0
    if DONE.search(part):
        return 0
    if bullet and DONE_BULLET.match(part):
        return 0
    if review and re.match(r"^(?:复核|验算|核对|验证|计算|检查)(?:结果)?[：:]", part):
        return 0
    return section if section in (0, 1, 2) else None


def extract_detail(text, *, todo="", review=False):
    """Extract a structured progress draft or safe work-outcome fallback, returning (summary, reason)."""
    if not isinstance(text, str) or not text.strip():
        return "", "no_work_signal"
    # A refusal anywhere in the original reply vetoes the entire draft.
    if memory.OPT_OUT.search(text) or REPLY_HARD_OPT_OUT.search(text):
        return "", "reply_opt_out"
    if memory.has_secret(text):
        return "", "reply_secret"
    if memory.RAW_TRANSCRIPT.search(text):
        return "", "reply_transcript"
    # Never splice a tail out of its code fence or example section.
    working = text if len(text) <= 24000 else text[:24000].rpartition("\n")[0]
    prose = FENCED_CODE.sub("", working)
    if not prose.strip():
        return "", "no_work_signal"

    buckets = [[], [], []]
    limits = (3, 2, 2)
    fallback_candidates = []
    work_signals = 0
    section = None
    skip_depth = 0
    lines = prose.splitlines()
    for index, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(">"):
            continue
        heading = re.match(r"^(#{1,6})\s", stripped)
        if section == "skip":
            if heading:
                if skip_depth and len(heading[1]) > skip_depth:
                    continue
            elif skip_depth or stripped.strip("*：: ").casefold() not in HEADING_DONE | HEADING_NEXT | HEADING_CHOICE:
                continue
        table_line = _parse_table_line(raw_line)
        from_table = table_line is not None
        if from_table:
            if not table_line or (index + 1 < len(lines) and
                    re.fullmatch(r"\s*\|?[\s:-]+(?:\|[\s:-]+)+\|?\s*", lines[index + 1])):
                continue
            line_for_parse = table_line
            bullet = False
        else:
            heading_kind, consumed = _heading_section(raw_line)
            if consumed:
                section = heading_kind
                skip_depth = len(heading[1]) if heading_kind == "skip" and heading else 0
                continue
            if heading_kind is None:
                section = None
            line_for_parse = raw_line.strip()
            bullet = bool(re.match(r"^(?:[-*+]|\d+[.)、])\s*", line_for_parse))
            line_for_parse = re.sub(r"^(?:#+\s*|[-*+]\s+|\d+[.)、]\s*)", "", line_for_parse).strip()
            if not bullet and section in (0, 1, 2):
                section = None
        if not line_for_parse:
            continue

        sentences = re.split(
            r"(?<=[。！？；])|\.\s+(?=[A-Z\u3400-\u9fff])|(?<=，)(?=下一步|下一轮|待办[：:]|待验证[：:]|后续计划|后续需要)",
            line_for_parse,
        )
        for raw_sentence in sentences:
            raw_sentence = raw_sentence.strip()
            if not raw_sentence:
                continue
            if PLACEHOLDER_URL.search(raw_sentence):
                continue
            if SEGMENT_EXAMPLE.search(INLINE_CODE.sub("", MARKDOWN_LINK.sub(r"\1", raw_sentence))):
                continue
            part = _clean_part(raw_sentence)
            if not part:
                continue
            allow_suggest = bool(NEXT.search(part) or section == 2)
            if not _safe_part(part, allow_suggest=allow_suggest):
                continue
            if WORK_SIGNAL.search(raw_sentence) or WORK_SIGNAL.search(part):
                work_signals += 1
            group = _classify_sentence(part, bullet=bullet, from_table=from_table, review=review, section=section)
            if group is None:
                if len(part) >= 8 and part not in fallback_candidates and len(fallback_candidates) < 3:
                    fallback_candidates.append(part)
                continue
            if part in buckets[group]:
                continue
            if section == group and not (DONE.search(part) or CHOICE.search(part) or NEXT.search(part)):
                part = ("已完成：", "已确定：", "待办：")[group] + part
            if len(buckets[group]) < limits[group]:
                buckets[group].append(part)

    cleaned_todo = _clean_part(todo) if todo else ""
    if cleaned_todo and TODO.match(cleaned_todo) and _safe_part(cleaned_todo, allow_suggest=True) and not buckets[2]:
        buckets[2].append(cleaned_todo)

    summary = "\n".join(p for group in buckets for p in group)[:950].strip()
    if summary:
        if memory.private(summary):
            return "", "reply_opt_out"
        return summary, "saved"

    if fallback_candidates:
        joined = "\n".join(fallback_candidates[:2])[:500].strip()
        has_work = (work_signals >= 1 and bool(PROSE_WORK_VERB.search(joined))) or (
            review and bool(PROSE_WORK_VERB.search(joined))
        )
        if has_work and not memory.private(joined):
            return joined, "saved_fallback"

    return "", "no_work_signal"


def extract(text, *, todo="", review=False):
    return extract_detail(text, todo=todo, review=review)[0]


def stop(home, raw):
    event = None
    try:
        if len(raw) > 1024 * 1024:
            return {}
        event = json.loads(raw)
        if (not isinstance(event, dict) or event.get("hook_event_name") != "Stop"
                or event.get("stop_hook_active") or event.get("agent_id")):
            return {}
        base = _ticket_base(home, event, normalize=True)
        legacy_base = _ticket_base(home, event, normalize=False)
        if base:
            _cleanup_tickets(base.parent)
        ticket = None
        for candidate_base in (base, legacy_base):
            if candidate_base and candidate_base.with_suffix(".ok").is_file():
                ticket = candidate_base.with_suffix(".ok")
                break
        if not ticket:
            skip_marker = None
            for candidate_base in (base, legacy_base):
                if candidate_base and candidate_base.with_suffix(".skip").is_file():
                    skip_marker = candidate_base.with_suffix(".skip")
                    break
            if skip_marker:
                reason = "prompt_opt_out"
                try:
                    loaded = json.loads(skip_marker.read_bytes()).get("reason")
                    if loaded in activity.CAPTURE_REASONS:
                        reason = loaded
                except (OSError, ValueError, TypeError):
                    pass
                skip_marker.unlink(missing_ok=True)
                activity.record_capture(home, "codex", "skipped", reason, mark_stop=True)
                return {}
            _, ineligible_reason = _check_eligible(home, event)
            reason = ineligible_reason if ineligible_reason in ("muted", "excluded_project", "policy_disabled") else "no_ticket"
            activity.record_capture(home, "codex", "skipped", reason, mark_stop=True)
            return {}

        age = time.time() - ticket.stat().st_mtime
        data = json.loads(ticket.read_bytes())
        ticket.unlink(missing_ok=True)
        project, ineligible_reason = _check_eligible(home, event)
        if not project:
            activity.record_capture(home, "codex", "skipped", ineligible_reason, mark_stop=True)
            return {}
        # File timestamps can be slightly ahead of the system clock on Windows.
        if not -2 <= age <= 86400:
            activity.record_capture(home, "codex", "skipped", "expired_ticket", mark_stop=True)
            return {}
        if data.get("agent_saved") is True:
            activity.record(home, "codex", "stop")
            return {}

        summary, reason = extract_detail(
            event.get("last_assistant_message"),
            todo=data.get("todo", ""),
            review=bool(data.get("review")),
        )
        if summary:
            result = memory.suggest(CloudMem(home), "progress", project, "工作进展与待办",
                                    summary, source="Codex")
            status = result.get("status")
            if status in ("queued", "suggested"):
                activity.record_capture(home, "codex", "saved", reason, mark_stop=True, mark_write=True)
            elif status == "duplicate":
                activity.record_capture(home, "codex", "duplicate", "duplicate", mark_stop=True)
            elif status == "muted":
                activity.record_capture(home, "codex", "skipped", "muted", mark_stop=True)
            elif status == "skipped_excluded_project":
                activity.record_capture(home, "codex", "skipped", "excluded_project", mark_stop=True)
            else:
                activity.record_capture(home, "codex", "skipped", "error", mark_stop=True)
        else:
            activity.record_capture(home, "codex", "skipped", reason, mark_stop=True)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, RecursionError):
        if isinstance(event, dict) and event.get("hook_event_name") == "Stop":
            activity.record_capture(home, "codex", "skipped", "error", mark_stop=True)
    return {}
