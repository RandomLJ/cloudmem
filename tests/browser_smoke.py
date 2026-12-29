"""Optional browser acceptance test. Run from the checkout as documented in CONTRIBUTING.md."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path.cwd()))
from cloudmem.cli import setup_local
from cloudmem.dashboard import make_server, seed
from cloudmem.memory import candidates, policy, set_policy, suggest


def exercise_empty(page, root):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    home = root / "fresh"
    client = setup_local(home)
    sync_dir = root / "AuthorizedSync"
    sync_dir.mkdir()
    with make_server(client, demo=False) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://{server.authority}/#{server.key}"
            page.goto(url)
            get = page.locator
            expect(get("#view")).to_have_text("最近工作")
            expect(get("#review")).to_be_hidden()
            expect(get(".onboarding")).to_be_visible()
            get("#lang-toggle").click()
            expect(get("#assistants")).to_have_text("AI assistants")
            get("#lang-toggle").click()
            expect(get("#copy-connect")).to_be_hidden()
            expect(get(".onboarding .primary")).to_have_count(1)
            get(".onboarding summary").click()
            expect(get("#copy-connect")).to_be_visible()
            expect(get("#connect-cmd")).to_have_text("cloudmem connect")
            expect(get(".onboarding")).to_contain_text("换 AI")
            expect(get("#provider")).to_have_text("仅保存在本机")
            expect(get("#storage-detail")).to_contain_text("未授权自动同步目录")
            page.evaluate("navigator.clipboard.writeText = async text => { window.copied = text; }")
            get("#copy-connect").click()
            expect(get("#notice")).to_contain_text("cloudmem connect")
            assert page.evaluate("window.copied") == "cloudmem connect"

            (home / "autosync.json").write_text(json.dumps({"directory": str(sync_dir.resolve())}), encoding="utf-8")
            page.reload()
            expect(get("#provider")).to_have_text("本机 + 自动同步目录")
            expect(get("#storage-detail")).to_contain_text(sync_dir.name)
            get("#settings").click()
            expect(get("#storage-badge")).to_have_text("已授权目录")
            expect(get("#storage-path")).to_have_text(str(sync_dir.resolve()))
            expect(get("#storage-summary")).to_contain_text("不代表")
            get("#dismiss").click()

            missing = root / "RemovedSync"
            (home / "autosync.json").write_text(json.dumps({"directory": str(missing.resolve())}), encoding="utf-8")
            page.reload()
            expect(get("#provider")).to_have_text("自动同步目录不可用")
            get("#settings").click()
            expect(get("#storage-badge")).to_have_text("目录不存在")
            get("#dismiss").click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        finally:
            server.shutdown()
    assert not errors, errors


def exercise_review_and_pause(page, server):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    client = server.client
    server.demo = False
    custom = set_policy(client.home, "smart", False, ["decision", "lesson"])
    for title in ("索引", "重试"):
        suggest(client, "lesson", "Aurora", title, f"<b>{title}</b>", source="Antigravity")
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(f"http://{server.authority}/#{server.key}")
    get = page.locator
    expect(get("#review")).to_be_visible()
    expect(get("#candidate-count")).to_have_text("2")
    get("#review").click()
    expect(get(".candidate-summary").first).to_have_text("<b>重试</b>")
    get(".candidate .danger").first.click()
    expect(get(".candidate")).to_have_count(1)
    pending = client.status()["pending"]
    get(".candidate .primary").click()
    expect(get("#review")).to_be_hidden()
    assert client.status()["pending"] == pending + 1 and not candidates(client)
    get("#review-close").click()

    get("#settings").click()
    expect(get("#memory-modes")).to_have_count(0)
    expect(get("#memory-recall")).to_have_count(0)
    expect(get("#memory-kinds")).to_have_count(0)
    expect(get("#memory-state-badge")).to_have_text("运行中")
    expect(get("#memory-pause")).to_have_text("暂停自动记忆")
    get("#memory-pause").click()
    expect(get("#memory-state-badge")).to_have_text("已暂停")
    expect(get("#memory-pause")).to_have_text("恢复自动记忆")
    expect(get("#memory-status")).to_contain_text("已暂停")
    assert policy(client.home)["mode"] == "manual"
    get("#dismiss").click()
    expect(get("#paused-pill")).to_be_visible()

    get("#paused-pill").click()
    expect(get("#memory-state-badge")).to_have_text("已暂停")
    get("#memory-pause").click()
    expect(get("#memory-state-badge")).to_have_text("运行中")
    expect(get("#memory-pause")).to_have_text("暂停自动记忆")
    assert policy(client.home) == custom
    get("#dismiss").click()
    expect(get("#paused-pill")).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors


def exercise(page, url, client):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    get = page.locator
    expect(get("#view")).to_have_text("最近工作")
    expect(get("#review")).to_be_hidden()
    expect(get("#overview")).to_be_visible()
    expect(get("#overview")).to_contain_text("Aurora")
    expect(get("#overview")).to_contain_text("Antigravity")

    get("#settings").click()
    expect(get("#installed")).to_contain_text("CloudMem")
    expect(get("#check")).to_be_disabled()
    expect(get("#memory-pause")).to_be_disabled()
    expect(get("#stop")).to_be_hidden()
    get("#dismiss").click()

    get("#nav button").filter(has_text="待处理冲突").click()
    expect(get(".card")).to_have_count(2)
    get(".card").filter(has_text="Antigravity").click()
    if "--capture" in sys.argv:
        page.screenshot(path="docs/dashboard.png")
    page.evaluate("navigator.clipboard.writeText = async text => { window.copied = text; }")
    get(".actions button").filter(has_text="复制冲突版本").click()
    expect(get("#notice")).to_contain_text("已复制")
    text = page.evaluate("window.copied")
    assert "冲突" in text and "Antigravity" in text and "DeepSeek Harness" in text
    assert "周六" in text and "周日" in text and "周五" not in text

    get(".panel button").click()
    get("#choices button").filter(has_text="Antigravity").click()
    expect(get("#summary")).to_have_value("剪辑需要多一天，建议周日晚八点上线。")
    get("#summary").fill("周日 21:00")
    get("#summary").press("Control+Enter")
    expect(get(".copy")).to_have_text("周日 21:00")
    expect(get(".history .version").first).to_be_hidden()
    get(".history summary").click()
    expect(get(".version")).to_have_count(4)

    get("#pull").click()
    expect(get("#notice")).to_contain_text("未发布本地变更")
    expect(get("#last")).to_contain_text("待发布 1")
    get("#sync").click()
    expect(get("#notice")).to_contain_text("发布 1")

    get("#nav button").filter(has_text="文件").click()
    with page.expect_download() as download:
        get(".file").click()
    assert download.value.suggested_filename == "brief.md"
    assert "48 kHz" in download.value.path().read_text(encoding="utf8")

    get("#add").click()
    for k, v in dict(topic="Testing", title="Sample", summary="<b>Not HTML</b>").items():
        get("#" + k).fill(v)
    get("#form .primary").click()
    expect(get(".copy")).to_have_text("<b>Not HTML</b>")

    page.keyboard.press("/")
    expect(get("#query")).to_be_focused()
    get("#query").fill("HTML  sample")
    expect(get(".card")).to_have_count(1)
    get(".actions button").filter(has_text="修订").click()
    get("#summary").fill("Edited")
    get("#form .primary").click()
    expect(get(".copy")).to_have_text("Edited")
    get(".actions button").filter(has_text="查看原文").click()
    expect(get("#reader pre")).to_contain_text("Edited")
    get("#close").click()

    page.on("dialog", lambda d: d.accept())
    get(".actions .danger").click()
    expect(get("#notice")).to_contain_text("移除")
    get("#nav button").filter(has_text="待同步").click()
    expect(get("#queue")).to_contain_text("1 个删除标记")
    expect(get("#nav button").filter(has_text="待同步").locator("b")).to_have_text("2")

    get("#nav button").filter(has_text="最近工作").click()
    get("#query").fill("missing")
    get("#cards button").filter(has_text="清除筛选").click()
    expect(get("#query")).to_have_value("")
    get("#query").fill("Sample")
    expect(get(".copy")).to_have_text("<b>Not HTML</b>")

    for i in range(51):
        client.queue(dict(topic="Pagination", title=f"Entry {i}", summary="Batch test"))
    page.reload()
    expect(get(".card").first).to_be_visible()
    get("#query").fill("pagination")
    expect(get(".card")).to_have_count(50)
    get("#more").click()
    expect(get(".card")).to_have_count(51)
    expect(get("#more")).to_be_hidden()
    get(".card").last.click()
    expect(get(".copy")).to_have_text("Batch test")

    page.set_viewport_size({"width": 390, "height": 844})
    get("#query").fill("声音设计")
    expect(get(".file")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors


def exercise_stale_edit(page, server):
    client = server.client
    note = dict(topic="Review", title="Departure", state="confirmed")
    first = client.queue(dict(note, summary="Friday"))["id"]
    page.goto(f"http://{server.authority}/#{server.key}")
    get = page.locator
    get("#lang-toggle").click()
    get("#query").fill("Departure")
    get(".actions .primary").click()
    get("#summary").fill("Monday")
    for day in ("Saturday", "Sunday"):
        client.queue(dict(note, summary=day, previous=first))
        get("#summary").press("Control+Enter")
        expect(get("#choices")).to_contain_text(day)
        expect(get("#choices")).to_contain_text("Your draft is still here")
        assert page.evaluate("document.querySelector('#editor').scrollWidth <= innerWidth")
        expect(get("#summary")).to_have_value("Monday")
        get("#form .primary").click()
        expect(get("#editor")).to_be_visible()
        get("#choices input").check()
    expect(get("#choices p")).to_have_count(2)
    get("#form .primary").click()
    expect(get(".copy")).to_have_text("Monday")
    assert [r["summary"] for r in client.recall("Departure")] == ["Monday"]
    get(".actions .primary").click()
    get("#summary").fill("Keep this text")
    client.forget(client.recall("Departure")[0]["id"])
    get("#form .primary").click()
    expect(get("#error")).to_contain_text("Copy your draft")
    expect(get("#summary")).to_have_value("Keep this text")
    get("#cancel").click()
    get("#lang-toggle").click()


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        client = setup_local(root / "demo")
        seed(client)
        with make_server(client, demo=True) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                browser = pw.chromium.launch(channel="chrome" if "--chrome" in sys.argv else None)
                exercise(browser.new_page(viewport={"width": 1370, "height": 828}),
                         f"http://{server.authority}/#{server.key}", client)
                exercise_empty(browser.new_page(viewport={"width": 390, "height": 844}), root)
                exercise_stale_edit(browser.new_page(viewport={"width": 390, "height": 844}), server)
                exercise_review_and_pause(browser.new_page(viewport={"width": 390, "height": 844}), server)
                browser.close()
                print("Browser smoke passed")
            finally:
                server.shutdown()
