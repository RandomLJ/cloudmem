"""Optional browser acceptance test. Run from the checkout as documented in CONTRIBUTING.md."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path.cwd()))
from cloudmem.cli import setup_local
from cloudmem.dashboard import make_server, seed


def exercise(page, url, client):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    get = page.locator
    get("#settings").click()
    expect(get("#installed")).to_contain_text("CloudMem")
    expect(get("#check")).to_be_disabled()
    expect(get("#stop")).to_be_hidden()
    get("#dismiss").click()
    get("#nav button").nth(1).click()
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
    expect(get(".version")).to_have_count(4)
    get("#pull").click()
    expect(get("#notice")).to_contain_text("未发布本地变更")
    expect(get("#last")).to_contain_text("待发布 1")
    get("#sync").click()
    expect(get("#notice")).to_contain_text("发布 1")
    get("#nav button").nth(2).click()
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
    get(".actions button").first.click()
    get("#summary").fill("Edited")
    get("#form .primary").click()
    expect(get(".copy")).to_have_text("Edited")
    get(".actions button").nth(1).click()
    expect(get("#reader pre")).to_contain_text("Edited")
    get("#close").click()
    page.on("dialog", lambda d: d.accept())
    get(".danger").click()
    expect(get("#notice")).to_contain_text("移除")
    get("#nav button").nth(3).click()
    expect(get("#queue")).to_contain_text("1 个删除标记")
    expect(get("#nav button").nth(3).locator("b")).to_have_text("2")
    get("#nav button").first.click()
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


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        client = setup_local(Path(tmp))
        seed(client)
        with make_server(client, demo=True) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                browser = pw.chromium.launch(channel="chrome" if "--chrome" in sys.argv else None)
                exercise(browser.new_page(viewport={"width": 1370, "height": 828}),
                         f"http://{server.authority}/#{server.key}", client)
                browser.close()
                print("Browser smoke passed")
            finally:
                server.shutdown()
