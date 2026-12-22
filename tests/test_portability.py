import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cloudmem.agent_plugin import CLIENT_CONFIGS, configure_agent
from cloudmem.cli import setup_local
from cloudmem.transfer import copy_library


class Portability(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = setup_local(self.root / "A")
        self.b = setup_local(self.root / "B")
        self.note = dict(topic="Juniper", title="Dispatch", summary="ship", state="confirmed")

    def test_config_roundtrip(self):
        for rel in CLIENT_CONFIGS.values():
            path = self.root / rel
            configure_agent(path, self.a.home, preview=True)
            self.assertFalse(path.exists())
            path.parent.mkdir(parents=True, exist_ok=True)
            other = {"mcpServers": {"example": {}}, "theme": "保留"}
            path.write_text(json.dumps(other))
            configure_agent(path, self.a.home)
            before = path.read_bytes()
            self.assertIn("--read-only", json.loads(before)["mcpServers"]["cloudmem"]["args"])
            self.assertEqual(configure_agent(path, self.a.home)["status"], "unchanged")
            with self.assertRaises(ValueError):
                configure_agent(path, self.a.home, writable=True)
            with self.assertRaises(ValueError):
                configure_agent(path, self.b.home, remove=True)
            self.assertEqual(before, path.read_bytes())
            configure_agent(path, self.a.home, remove=True)
            self.assertEqual(json.loads(path.read_bytes()), other)

    def test_invalid_config_untouched(self):
        path = self.root / "test.json"
        for raw in (b"[", b"[]", b'{"mcpServers":null}', b'{"k":1,"k":2}'):
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                configure_agent(path, self.a.home)
            self.assertEqual(path.read_bytes(), raw)
        path.write_bytes(b"")
        configure_agent(path, self.a.home, writable=True)
        self.assertNotIn("--read-only", json.loads(path.read_bytes())["mcpServers"]["cloudmem"]["args"])

    def test_history_withdrawals_and_retry(self):
        old = self.a.queue(self.note)["id"]
        self.a.queue({**self.note, "summary": "later", "previous": old})
        deleted = self.a.queue({**self.note, "summary": "withdraw"})["id"]
        self.a.forget(deleted)
        with self.assertRaises(ValueError):
            copy_library(self.a, self.b, apply=True)
        self.a.sync()
        self.assertEqual(copy_library(self.a, self.b)["versions"], 2)
        self.assertFalse(self.b.drive.changes())
        self.assertEqual(copy_library(self.a, self.b, apply=True)["withdrawals"], 1)
        self.assertEqual(copy_library(self.a, self.b, apply=True)["already_present"], 3)
        self.assertEqual(self.b.tombstoned_targets(), {deleted})
        self.assertEqual(self.b.open(old), self.a.open(old))
        self.b.queue({**self.note, "summary": "foreign"})
        self.b.sync()
        with self.assertRaises(ValueError):
            copy_library(self.a, self.b, apply=True)

    def test_damaged_attachment_has_no_visible_change(self):
        f = self.root / "demo.txt"
        f.write_bytes(b"original")
        self.a.queue({**self.note, "files": [str(f)]})
        self.a.sync()
        self.a.drive.path(self.a.rows()[0][0]["files"][0]["key"]).write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            copy_library(self.a, self.b, apply=True)
        self.assertFalse(self.b.drive.changes())
