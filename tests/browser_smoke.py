"""Optional browser acceptance test. Run from the checkout as documented in CONTRIBUTING.md."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path.cwd()))
from cloudmem.cli import setup_local
from cloudmem.dashboard import make_server, seed


def exercise(page, url):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    get = page.locator
    get("#nav button").nth(1).click()
    expect(get(".card")).to_have_count(2)
    get(".card").filter(has_text="Antigravity").click()
    if "--capture" in sys.argv:
        page.screenshot(path="docs/dashboard.png")
    get(".panel button").click()
    get("#summary").fill("周日 21:00")
    get("#form .primary").click()
    expect(get(".copy")).to_have_text("周日 21:00")
    expect(get(".version")).to_have_count(4)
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
    get("#query").fill("sample")
    expect(get(".card")).to_have_count(1)
    get(".actions button").first.click()
    get("#summary").fill("Edited")
    get("#form .primary").click()
    expect(get(".copy")).to_have_text("Edited")
    get(".actions button").nth(1).click()
    expect(get("pre")).to_contain_text("Edited")
    get("#close").click()
    page.on("dialog", lambda d: d.accept())
    get(".danger").click()
    expect(get("#notice")).to_contain_text("移除")
    get("#query").fill("Sample")
    expect(get(".copy")).to_have_text("<b>Not HTML</b>")
    page.reload()
    expect(get(".card").first).to_be_visible()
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
                         f"http://{server.authority}/#{server.key}")
                browser.close()
                print("Browser smoke passed")
            finally:
                server.shutdown()
