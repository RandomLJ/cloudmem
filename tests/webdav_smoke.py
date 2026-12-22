"""Run an anonymous WebDAV service on loopback against a temporary library."""
from pathlib import Path
import sys
import tempfile
from threading import Thread

from cheroot.wsgi import Server
from wsgidav.wsgidav_app import WsgiDAVApp

sys.path.insert(0, str(Path.cwd()))
from cloudmem.cli import initialize
from cloudmem.core import CloudMem
from cloudmem.transfer import copy_library


def check(root, url):
    config = {"provider": "webdav", "options": {"url": url}}
    for home in ("a", "b"):
        initialize(root / home, config)
    a, b = (CloudMem(root / x) for x in ("a", "b"))
    doc = root / "brief 测试.md"
    doc.write_bytes(b"demo attachment")
    note = dict(topic="Aurora", title="交接", summary="CM-826", state="confirmed")
    key = a.queue({**note, "files": [str(doc)]})["id"]
    a.sync()
    b.sync()
    assert b.recall("Aurora")[0]["summary"] == "CM-826"
    b.open(key, doc.name, root / "copy.md")
    assert doc.read_bytes() == (root / "copy.md").read_bytes()
    initialize(root / "local", {"directory": str(root / "mirror")})
    local = CloudMem(root / "local")
    assert copy_library(a, local, apply=True)["attachments"] == 1
    local.open(key, doc.name, root / "migrated.md")
    assert doc.read_bytes() == (root / "migrated.md").read_bytes()
    (root / "dav" / "other").mkdir()
    initialize(root / "other", {"provider": "webdav", "options": {"url": url + "other/"}})
    other = CloudMem(root / "other")
    assert copy_library(local, other, apply=True)["status"] == "verified"
    assert copy_library(local, other, apply=True)["already_present"] == 1
    other.open(key, doc.name, root / "roundtrip.md")
    assert doc.read_bytes() == (root / "roundtrip.md").read_bytes()
    ids = [c.queue({**note, "summary": s, "previous": key})["id"]
           for c, s in ((a, "Friday"), (b, "Sunday"))]
    a.sync()
    b.sync()
    a.sync()
    assert a.recall("Aurora", compact=True)[0]["conflict_count"] == 2
    final = a.queue({**note, "summary": "Monday", "supersedes": ids})["id"]
    a.sync()
    b.sync()
    assert b.recall("Aurora")[0]["id"] == final
    b.forget(key)
    b.sync()
    a.sync()
    assert key not in {r["id"] for r, _ in a.rows()}
    assert not list((root / "dav" / "主题").rglob("*brief*"))
    print("WebDAV handoff, attachment, conflict, resolution and withdrawal passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "dav").mkdir()
        app = WsgiDAVApp({"provider_mapping": {"/": str(root / "dav")},
                          "simple_dc": {"user_mapping": {"*": True}}, "verbose": 1})
        server = Server(("127.0.0.1", 0), app)
        server.prepare()
        worker = Thread(target=server.serve, daemon=True)
        worker.start()
        try:
            check(root, f"http://127.0.0.1:{server.bind_addr[1]}/")
        finally:
            server.stop()
            worker.join(5)
