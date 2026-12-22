"""Run from the CloudMem repository with Python 3.10+. No network or personal data."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

sys.path.insert(0, str(Path.cwd()))
from cloudmem.cli import initialize
from cloudmem.core import CloudMem


def save(client, decision, source, **extra):
    return client.queue(dict(topic="播客", title="上线时间", summary=decision,
                             source=source, state="confirmed", **extra))["id"]


def show(client, heading):
    print("\n" + heading)
    rows = client.recall("上线时间")
    for row in rows:
        flag = "有冲突" if row.get("conflict") else "当前" if row["current"] else "历史"
        print(f'  [{flag}] {row["summary"]}  ·  {row["source"]}')
    return rows


# Windows pipes can inherit a code page without Chinese characters.
if not sys.stdout.isatty():
    sys.stdout.reconfigure(encoding="utf-8")

with TemporaryDirectory() as folder:
    root = Path(folder)
    for name in ("A", "B"):
        initialize(root / name, {"directory": str(root / "shared")})
    a, b = (CloudMem(root / name) for name in ("A", "B"))
    first = save(a, "周五晚八点上线", "A · 初版排期")
    a.sync()
    b.sync()
    initial = show(b, "01   B 同步后，节目什么时候上线？")
    assert initial[0]["id"] == first
    x = save(a, "改到周六晚八点", "A · 策划会", previous=first)
    y = save(b, "改到周日晚八点", "B · 剪辑会", previous=first)
    a.sync()
    b.sync()
    a.sync()
    conflicts = show(a, "02   两边各改了一次，同步后有几个答案？")
    assert {r["id"] for r in conflicts} == {x, y} and all(r["conflict"] for r in conflicts)
    final = save(a, "周日晚九点上线，给剪辑多留一小时", "A · 人工确认", supersedes=[x, y])
    a.sync()
    b.sync()
    rows = show(b, "03   A 确认最终排期，B 再同步")
    assert len(rows) == 1 and rows[0]["id"] == final and not rows[0].get("conflict")
