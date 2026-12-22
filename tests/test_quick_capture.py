import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from cloudmem.cli import setup_local
from cloudmem.core import CloudMem


class QuickCaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "new home"

    def remember(self, *args, fails=False):
        result = subprocess.run(
            [sys.executable, "-m", "cloudmem", "--home", self.home, "remember", *args],
            capture_output=True, timeout=15, input=b"",
        )
        if fails:
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"Traceback", result.stderr)
            return result.stderr
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_first_use_and_duplicate(self):
        text = "周五发布\n先小范围验证。"
        saved = self.remember(text)
        self.assertEqual(self.remember(text), {"id": saved["id"], "status": "duplicate"})
        client = CloudMem(self.home)
        (note, pending), = client.rows()
        self.assertTrue(pending)
        self.assertEqual((note["topic"], note["title"], note["summary"]), ("随记", "周五发布", text))
        self.assertEqual(note["state"], "confirmed")
        self.assertFalse(client.drive.changes())

    def test_files_and_correction_keep_the_existing_library(self):
        client = setup_local(self.home, self.root / "shared")
        options = ["--topic", "Aurora", "--title", "Schedule"]
        old = self.remember("Friday", *options)
        path = self.root / "会议 纪要.txt"
        path.write_bytes(b"Saturday")
        new = self.remember("Saturday", *options, "--replace-current", "--attach", path)
        self.assertEqual(client.status()["pending"], 2)
        self.assertEqual(client.sync()["published"], 2)
        reader = setup_local(self.root / "peer", self.root / "shared")
        reader.sync(pull_only=True)
        hits = reader.recall(path.name, include_history=True)
        self.assertEqual([hit["id"] for hit in hits], [new["id"], old["id"]])
        reader.open(new["id"], path.name, self.root / "copy")
        self.assertEqual((self.root / "copy").read_bytes(), path.read_bytes())

    def test_invalid_input_does_not_replace_or_publish(self):
        client = setup_local(self.home)
        payload = self.root / "record.json"
        payload.write_bytes(b'{"topic":"ABC","title":"topic","summary":"one"}')
        saved = self.remember("--file", payload)
        self.remember("--file", payload, "text", fails=True)
        self.remember("--file", payload, "--topic", "other", fails=True)
        self.remember("new text", "--replace-current", fails=True)
        self.remember("token=example123", fails=True)
        secret = self.root / ".env"
        secret.write_bytes(b"example")
        self.remember("new text", "--attach", secret, fails=True)
        (note, pending), = client.rows()
        self.assertTrue(pending)
        self.assertEqual((note["id"], note["state"]), (saved["id"], "draft"))

    def test_missing_config_does_not_rebind_an_index(self):
        setup_local(self.home, self.root / "shared")
        config = self.home / "config.json"
        config.unlink()
        self.assertIn(b"config.json", self.remember("hello", fails=True))
        self.assertFalse(config.exists())
