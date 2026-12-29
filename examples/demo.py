"""Run from a checkout with Python 3.10+. No network or personal data."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloudmem.cli import initialize
from cloudmem.core import CloudMem, StaleRevision
from cloudmem.dashboard import update


def demo(root, lang):
    def tr(en, zh):
        return zh if lang == "zh" else en

    slot = dict(topic=tr("Podcast", "播客"), title=tr("Release time", "上线时间"))

    def save(client, decision, source, **extra):
        return client.queue(dict(**slot, summary=decision, source=source,
                                 state="confirmed", **extra))["id"]

    def show(client, heading):
        print("\n" + heading)
        rows = client.recall(slot["title"])
        for row in rows:
            flag = tr("conflict", "有冲突") if row.get("conflict") else tr("current", "当前")
            print(f'  [{flag}] {row["summary"]}  ·  {row["source"]}')
        return rows

    for name in ("A", "B"):
        initialize(root / name, {"directory": str(root / "shared")})
    a, b = (CloudMem(root / name) for name in ("A", "B"))
    first = save(a, tr("Friday, 8 pm", "周五晚八点上线"), "A")
    a.sync()
    b.sync()
    initial = show(b, tr("01  Both stores share one schedule.", "01  两边同步了同一份排期。"))
    assert initial[0]["id"] == first

    x = save(a, tr("Saturday, 8 pm", "改到周六晚八点"), "A", previous=first)
    y = save(b, tr("Sunday, 8 pm", "改到周日晚八点"), "B", previous=first)
    a.sync()
    b.sync()
    a.sync()
    conflicts = show(a, tr("02  A and B edited independently. Both answers survive sync.",
                           "02  两边各改了一次，同步后两个答案都在。"))
    assert {r["id"] for r in conflicts} == {x, y} and all(r["conflict"] for r in conflicts)

    # Both reviewers opened the same two versions before A confirmed the schedule.
    form = dict(**slot, action="save", parents=[x, y])
    final = update(a, dict(**form, summary=tr("Sunday, 9 pm. One more hour for editing.",
                                             "周日晚九点上线，给剪辑多留一小时。")))
    a.sync()
    b.sync()
    try:
        update(b, dict(**form, summary=tr("Monday, 8 pm", "周一晚八点上线")))
    except StaleRevision:
        print(tr("03  B synced A's decision. B's outdated form was rejected.",
                 "03  B 已同步 A 的决定，旧表单被拒绝。"))
    else:
        raise AssertionError("Stale save succeeded")
    rows = show(b, tr("04  What does B recall now?", "04  B 现在查到的排期是什么？"))
    assert len(rows) == 1 and rows[0]["id"] == final["id"] and not rows[0].get("conflict")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=("en", "zh"), default="zh")
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    with TemporaryDirectory() as folder:
        demo(Path(folder), parser.parse_args().lang)
