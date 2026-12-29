"""Run against an installed wheel. Optional measurement dependency: tiktoken."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cloudmem import __version__, memory
from cloudmem.cli import setup_local

RESUME = ("继续工作。仅根据本轮已注入的 Aurora 记忆列出两项已确定的技术决定和三项待办。"
          "缺失的写未知，区分草稿。禁止调用工具、读取文件或保存记录。")


def measure(encoder):
    print(__version__, "decisions / context characters / tokens")
    with TemporaryDirectory() as folder:
        client = setup_local(Path(folder))
        for i in range(3):
            client.queue(dict(topic="个人偏好", title=str(i), kind="preference",
                              summary=f"偏好{i} " + "请保留重要结论。" * 20, state="confirmed"))
        for i in range(100):
            client.queue(dict(topic="Aurora", title=f"方案{i}", kind="decision",
                              summary=f"第{i}项 " + "采用本地索引，支持离线查找。" * 22,
                              state="confirmed", source="DSH"))
            if i in (0, 9, 99):
                text = memory.turn(client, "继续工作", "Codex", "Aurora")["context"]
                print(i + 1, len(text), len(encoder.encode_ordinary(text)))


def seed_handoff(client):
    now = datetime.now(timezone.utc)

    def add(days, kind, title, text, state="draft", topic="Aurora"):
        with patch("cloudmem.core.datetime") as clock:
            clock.now.return_value = now - timedelta(days=days)
            client.queue(dict(topic=topic, title=title, kind=kind, summary=text,
                              state=state, source="DSH"))

    add(100, "decision", "重试", "重试间隔为 17 秒，避免重复计费。", "confirmed")
    add(80, "progress", "上线", "待办：核对账单。")
    add(70, "lesson", "临时", "旧沙箱地址已失效。")
    add(30, "decision", "队列", "请求先进入本地队列。", "verified")
    add(10, "preference", "文档", "技术文档使用中文。", "confirmed", "个人偏好")
    add(1, "decision", "另一项目", "改为 99 秒。", "confirmed", "Birch")
    for day in range(2, 10):
        add(day, "summary", f"日报 {day}", "本地回归已完成。" * 25)
    add(1, "progress", "进度", "本地回归已完成。" * 25 + "待办：补超时测试。下一步：检查断网恢复。")


def handoff(encoder):
    """Compare the same dated library across versions, including irrelevant turns."""
    with TemporaryDirectory() as folder:
        client = setup_local(Path(folder))
        seed_handoff(client)
        checks = ("17 秒", "本地队列", "核对账单", "补超时测试", "检查断网恢复")
        for prompt in (RESUME, "谢谢！", "2 + 3 = ?", "帮我写一份技术文档"):
            actor = "DSH" if prompt == RESUME else "Codex"
            ctx = memory.turn(client, prompt, actor, "Aurora")["context"]
            print(actor, prompt[:8], len(encoder.encode_ordinary(ctx)), [s for s in checks if s in ctx],
                  "wrong project" if "99 秒" in ctx else "", "preference" if "使用中文" in ctx else "")


FOCUS = "继续工作，处理计费问题。仅根据已注入的记忆列出这个任务的决定和待办，标明草稿。不要使用工具或补猜。"


def seed_tasks(client):
    """Three unrelated work streams in one library, with the oldest work first."""
    now = datetime.now(timezone.utc)
    for age, (name, facts) in enumerate((
        ("计费", ("扣款前锁定订单", "退款保留七天", "复查重复扣款", "核对冲正流水")),
        ("Export", ("Use UTF-16", "Split at 800 rows", "check headers", "test empty sheets")),
        ("通知", ("静默到八点", "邮件优先", "验证退订", "补短信回执")),
    )):
        for i, fact in enumerate(facts):
            task = i >= 2
            with patch("cloudmem.core.datetime") as clock:
                clock.now.return_value = now - timedelta(days=(3-age)*5-i)
                client.queue(dict(topic="Delta", title=f"{name} {i}", source="DSH",
                                  kind="progress" if task else "decision", state="draft" if task else "confirmed",
                                  summary=("TODO: " if task else "") + fact))


def pressure(encoder):
    """Twelve distinct current items cannot all fit in a five-slot resume."""
    with TemporaryDirectory() as folder:
        client = setup_local(Path(folder))
        for i in range(12):
            task = i < 6
            client.queue(dict(topic="Delta", title=f"Batch {i}", source="Claude Code",
                              state="draft" if task else "confirmed", kind="progress" if task else "decision",
                              summary=f"TODO: verify CASE{i:02}." if task else f"Route CASE{i:02} to queue {i}."))
        ctx = memory.turn(client, "Resume work", "Codex", "Delta")["context"]
        print("pressure", len(encoder.encode_ordinary(ctx)), "tokens",
              sum(f"CASE{i:02}" in ctx for i in range(6)), "of 6 tasks",
              sum(f"CASE{i:02}" in ctx for i in range(6, 12)), "of 6 decisions",
              sum(f"CASE{i:02}" in client.recall(f"CASE{i:02}")[0]["summary"] for i in range(12)),
              "of 12 direct lookups")
    with TemporaryDirectory() as folder:
        client = setup_local(Path(folder))
        seed_tasks(client)
        for prompt in ("继续工作", FOCUS, "Resume export", "继续工作，处理通知问题", "继续处理计费问题"):
            ctx = memory.turn(client, prompt, "DSH", "Delta")["context"]
            print(prompt[:16], len(encoder.encode_ordinary(ctx)), "tokens",
                  [n["title"] for n, _ in client.rows() if n["summary"] in ctx])


if __name__ == "__main__":
    import tiktoken

    tokenizer = tiktoken.get_encoding("o200k_base")
    measure(tokenizer)
    handoff(tokenizer)
    pressure(tokenizer)
