import importlib.util
import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from cloudmem.cli import setup_local
from cloudmem.dashboard import make_server, seed, snapshot, update
from cloudmem.mcp_server import create_server


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = self.root / "shared"
        self.a, self.b = (setup_local(self.root / n, self.library) for n in ("a", "b"))
        self.note = dict(topic="Aurora", title="Window", state="confirmed", summary="Friday")

    def test_setup_preserves_binding_and_isolates_spaces(self):
        self.a.queue(self.note)
        setup_local(self.a.home).sync()
        self.b.sync()
        self.assertEqual(len(self.b.rows()), 1)
        private = setup_local(self.root / "private")
        private.sync()
        self.assertFalse(private.rows())
        with self.assertRaises(ValueError):
            setup_local(self.a.home, private.home)

    def test_conflict_resolution_then_correction(self):
        ids = [self.a.queue({**self.note, "summary": s})["id"] for s in ("Friday", "Sunday")]
        self.a.queue({**self.note, "summary": "Monday", "supersedes": ids})
        self.a.queue({**self.note, "summary": "Tuesday"}, replace_current=True)
        hits = self.a.recall("Window")
        self.assertEqual([r["summary"] for r in hits], ["Tuesday"])
        self.assertFalse(self.a.recall("Friday"))
        self.assertEqual(len(self.a.recall("Window", include_history=True)), 2)

    def test_stale_dashboard_resolution_and_file_injection(self):
        seed(self.a)
        rows = snapshot(self.a)["items"]
        row = next(n for n in rows if n["conflicts"])
        data = {**row, "summary": "Final", "action": "save", "parents": row["conflicts"],
                "files": [str(self.a.db)]}
        result = update(self.a, data)
        with self.assertRaises(ValueError):
            update(self.a, {**data, "summary": "Stale"})
        self.assertFalse(next(n["files"] for n, _ in self.a.rows() if n["id"] == result["id"]))

    def test_concurrent_conflict_arrival_requires_review(self):
        ids = [self.a.queue({**self.note, "summary": s})["id"] for s in ("Friday", "Sunday")]
        self.b.queue({**self.note, "summary": "Saturday"})
        self.b.sync()
        self.a.sync(pull_only=True)
        with self.assertRaisesRegex(ValueError, "刷新"):
            update(self.a, {**self.note, "action": "save", "summary": "Monday", "parents": ids})
        self.assertEqual(len(self.a.rows()), 3)
        heads = snapshot(self.a)["items"][0]["conflicts"]
        update(self.a, {**self.note, "action": "save", "summary": "Monday", "parents": heads})
        self.assertEqual([r["summary"] for r in self.a.recall("Window")], ["Monday"])

    def test_reject_environment_variants(self):
        for name in (".env.local", ".env-production", ".ENV.dev"):
            path = self.root / name
            path.write_bytes(b"example")
            with self.assertRaisesRegex(ValueError, "凭证"):
                self.a.queue({**self.note, "files": [str(path)]})

    def test_read_only_refresh_never_calls_remove(self):
        key = self.a.queue(self.note)["id"]
        self.a.sync()
        self.b.sync()
        self.a.forget(key)
        self.a.sync()
        with patch.object(self.b.drive, "remove") as remove:
            self.b.sync(pull_only=True)
            remove.assert_not_called()
        self.assertFalse(self.b.recall("Aurora"))

    def test_malformed_remote_paths_rejected(self):
        key = self.a.queue(self.note)["id"]
        self.a.sync()
        path = self.library / "_changes" / (key + ".json")
        record = json.loads(path.read_bytes())
        path.write_text(json.dumps({**record, "wiki": "other/file"}))
        with self.assertRaises(ValueError):
            self.b.sync()
        self.a.forget(key)
        tomb = self.a.tombstone_rows()[0][0]
        with self.assertRaises(ValueError):
            self.b.validate_tombstone({**tomb, "keys": ["other/file"]}, tomb["id"])

    def test_out_of_order_reference_cannot_hide_unrelated_topic(self):
        key = self.a.queue(self.note)["id"]
        self.a.sync()
        self.b.queue({**self.note, "topic": "Other", "previous": key})
        self.b.sync()
        self.assertEqual(sum(n["current"] for n in snapshot(self.b)["items"]), 2)
        with self.assertRaises(ValueError):
            self.b.queue({**self.note, "topic": "Other", "previous": key})

    def test_browser_origin_and_token(self):
        with make_server(self.a) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                def post(**headers):
                    conn = HTTPConnection(server.authority, timeout=5)
                    try:
                        conn.request("POST", "/api", json.dumps({"action": "list"}),
                                     {"Content-Type": "application/json", **headers})
                        response = conn.getresponse()
                        response.read()
                        return response.status
                    finally:
                        conn.close()

                headers = {"X-CloudMem": server.key, "Origin": "http://" + server.authority}
                self.assertEqual(post(), 403)
                self.assertEqual(post(**headers), 200)
                self.assertEqual(post(**{**headers, "Origin": "https://example.org"}), 403)
                self.assertEqual(post(**{**headers, "Host": "example.org"}), 403)
                self.assertEqual(post(**{**headers, "X-CloudMem": "wrong"}), 403)
            finally:
                server.shutdown()


@unittest.skipUnless(importlib.util.find_spec("mcp"), "desktop extra not installed")
class ReadOnlyMCP(unittest.IsolatedAsyncioTestCase):
    async def test_restricted_tool_list(self):
        with TemporaryDirectory() as tmp:
            client = setup_local(Path(tmp))
            server = create_server(client.home, read_only=True)
            self.assertEqual({t.name for t in await server.list_tools()}, {"recall", "read_record"})
