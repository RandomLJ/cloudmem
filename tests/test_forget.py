import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cloudmem.cli import initialize
from cloudmem.core import CloudMem
from cloudmem.storage import load_drive


class NoRemoveDrive:
    def __init__(self, inner):
        self.inner = inner

    def publish(self, key, path):
        self.inner.publish(key, path)

    def changes(self):
        return self.inner.changes()

    def fetch(self, key, target):
        self.inner.fetch(key, target)


class ForgetTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.shared = self.root / "remote"
        self.first_home, self.second_home = self.root / "first", self.root / "second"
        config = {"directory": str(self.shared)}
        for home in (self.first_home, self.second_home):
            initialize(home, config)
        self.first, self.second = CloudMem(self.first_home), CloudMem(self.second_home)

    def decision(self, client, summary, **details):
        return client.queue({
            "topic": "网关职责", "title": "网关职责",
            "summary": summary, "state": "confirmed", "source": "测试",
            **details,
        })

    def test_forget_hides_record_everywhere_and_cleans_shared_files(self):
        diagram = self.root / "网关.svg"
        diagram.write_text("<svg/>", encoding="utf-8")
        record = self.decision(self.first, "网关只负责鉴权。", files=[str(diagram)])["id"]
        self.first.sync()
        self.second.sync()
        shared_note = json.loads((self.shared / "_changes" / f"{record}.json").read_text(encoding="utf-8"))
        target_keys = [shared_note["wiki"], *(item["key"] for item in shared_note["files"])]
        self.assertEqual(self.second.recall("网关职责")[0]["id"], record)

        forgotten = self.first.forget(record, "测试")
        self.assertEqual(forgotten["status"], "queued")
        self.assertEqual(self.first.recall("网关职责"), [])
        self.assertEqual(self.first.status()["records"], 0)
        self.assertEqual(self.first.status()["tombstones"], 1)
        self.assertEqual(self.first.status()["pending"], 1)

        self.first.sync()
        tombstone = self.shared / "_changes" / f"{forgotten['id']}.json"
        self.assertTrue(tombstone.is_file())
        self.assertFalse((self.shared / "_changes" / f"{record}.json").exists())
        for key in target_keys:
            self.assertFalse((self.shared / key).exists(), key)
        self.assertEqual(self.first.status()["pending"], 0)

        self.assertEqual(self.second.sync()["pulled"], 1)
        self.assertEqual(self.second.recall("网关职责"), [])
        self.assertEqual(self.second.status()["records"], 0)
        self.assertEqual(self.second.status()["tombstones"], 1)
        self.assertEqual(self.second.sync()["pulled"], 0)
        self.assertEqual(self.first.inspect_shared_store()["available_to_pull"], 0)

    def test_forget_pending_record_publishes_only_tombstone(self):
        diagram = self.root / "pending.svg"
        diagram.write_text("<svg/>", encoding="utf-8")
        record = self.decision(self.first, "尚未发布的决定。", files=[str(diagram)])["id"]
        forgotten = self.first.forget(record)
        self.assertEqual(forgotten["status"], "queued")
        self.assertEqual(self.first.status()["pending"], 1)
        self.first.sync()

        changes = {path.stem for path in (self.shared / "_changes").glob("*.json")}
        self.assertEqual(changes, {forgotten["id"]})
        self.second.sync()
        self.assertEqual(self.second.recall("网关职责"), [])
        self.assertEqual(self.second.status()["tombstones"], 1)
        self.assertFalse((self.first_home / "outbox" / record).exists())

    def test_forget_rejects_unknown_records_and_identical_resave(self):
        with self.assertRaisesRegex(ValueError, "没有找到"):
            self.first.forget("0" * 24)
        candidate = {"topic": "部署", "title": "部署", "summary": "蓝绿切换。", "state": "confirmed"}
        record = self.first.queue(candidate)["id"]
        self.first.forget(record)
        self.first.sync()
        with self.assertRaisesRegex(ValueError, "已被删除"):
            self.first.queue(candidate)

    def test_forget_current_version_reveals_its_previous_version(self):
        old = self.decision(self.first, "网关只负责鉴权。")["id"]
        new = self.decision(self.first, "网关不再负责业务授权。", previous=old)["id"]
        self.first.forget(new)
        self.first.sync()
        self.assertEqual(self.first.recall("网关职责")[0]["id"], old)

    def test_forget_falls_back_to_hiding_when_adapter_cannot_remove(self):
        shared = load_drive({"directory": str(self.shared)})
        left = CloudMem(self.first_home, NoRemoveDrive(shared))
        right = CloudMem(self.second_home, NoRemoveDrive(load_drive({"directory": str(self.shared)})))
        record = self.decision(left, "网关只负责鉴权。")["id"]
        left.sync()
        right.sync()
        forgotten = left.forget(record)
        self.assertTrue(left.sync()["cleanup"]["unsupported"])
        self.assertTrue((self.shared / "_changes" / f"{record}.json").exists())
        self.assertTrue((self.shared / "_changes" / f"{forgotten['id']}.json").exists())
        third_home = self.root / "third"
        initialize(third_home, {"directory": str(self.shared)})
        third = CloudMem(third_home)
        third.sync()
        self.assertEqual(third.recall("网关职责"), [])
        self.assertFalse((self.shared / "_changes" / f"{record}.json").exists())
        right.sync()
        self.assertEqual(right.recall("网关职责"), [])
        self.assertEqual(left.recall("网关职责"), [])


if __name__ == "__main__":
    unittest.main()
