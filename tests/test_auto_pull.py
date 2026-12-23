import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cloudmem import memory
from cloudmem.cli import setup_local


class AutoPull(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.shared = self.root / "shared"
        self.shared.mkdir()
        self.writer = setup_local(self.root / "writer", self.shared)
        self.reader = setup_local(self.root / "reader", self.shared)

    def authorize(self, client, directory=None):
        (client.home / "autosync.json").write_text(
            json.dumps({"directory": str(directory or self.shared)}), encoding="utf-8")

    def publish_remote(self):
        self.authorize(self.writer)
        memory.turn(self.writer, "关于 Aurora，最终决定将索引放到松果库。", "DSH")
        self.assertEqual(self.writer.status()["pending"], 0)
        return self.writer.rows()[0][0]["id"]

    def test_new_receiver_pulls_before_local_recall(self):
        remote = self.publish_remote()
        self.authorize(self.reader)
        self.assertIsNone(memory._meta_get(self.reader, memory.AUTOSYNC_DIR))
        self.assertEqual(self.reader.status()["records"], 0)
        context = memory.turn(self.reader, "之前 Aurora 怎么定的？", "DSH")["context"]
        self.assertIn("松果库", context)
        self.assertEqual(self.reader.status()["records"], 1)
        self.assertEqual(self.reader.status()["pending"], 0)
        self.assertEqual(memory._meta_get(self.reader, memory.AUTOSYNC_DIR), str(self.shared.resolve()))
        self.assertIn(remote, {note["id"] for note, _ in self.reader.rows()})

    def test_only_valid_autosync_config_triggers_pull(self):
        self.publish_remote()
        cases = [
            {'directory': str(self.shared), 'extra': True},
            {'directory': 'relative/path'},
            {'other': str(self.shared)},
            {'directory': str(self.root / "other")},
        ]
        for index, data in enumerate(cases):
            client = setup_local(self.root / ("invalid" + str(index)), self.shared)
            (client.home / "autosync.json").write_text(json.dumps(data), encoding="utf-8")
            context = memory.turn(client, "之前 Aurora 怎么定的？", "DSH")["context"]
            self.assertNotIn("松果库", context)
            self.assertEqual(client.status()["records"], 0)
            self.assertIsNone(memory._meta_get(client, memory.AUTOSYNC_DIR))
        client = setup_local(self.root / "invalid-json", self.shared)
        (client.home / "autosync.json").write_text("{", encoding="utf-8")
        self.assertNotIn("松果库", memory.turn(client, "之前 Aurora 怎么定的？", "DSH")["context"])
        self.assertEqual(client.status()["records"], 0)
        client = setup_local(self.root / "no-config", self.shared)
        self.assertNotIn("松果库", memory.turn(client, "之前 Aurora 怎么定的？", "DSH")["context"])
        self.assertEqual(client.status()["records"], 0)
        self.assertIsNone(memory._meta_get(client, memory.AUTOSYNC_DIR))

    def test_new_receiver_does_not_auto_publish_existing_old_records(self):
        self.authorize(self.writer)
        self.publish_remote()
        old = self.reader.queue({"topic": "旧库", "title": "旧记录", "summary": "旧内容",
                                  "state": "confirmed"})
        self.authorize(self.reader)
        context = memory.turn(self.reader, "之前 旧库 怎么定的？", "DSH")["context"]
        self.assertIn("旧内容", context)
        self.assertEqual(self.reader.status()["pending"], 1)
        self.assertIsNone(memory._meta_get(self.reader, memory.AUTOSYNC_DIR))
        self.assertFalse((self.shared / "_changes" / (old["id"] + ".json")).exists())
        self.assertEqual(self.reader.status()["records"], 1)

    def test_pull_never_uploads_existing_local_pending_record(self):
        self.authorize(self.writer)
        self.publish_remote()
        self.authorize(self.reader)
        memory.turn(self.reader, "之前 Aurora 怎么定的？", "DSH")
        old = self.reader.queue({"topic": "本机", "title": "旧记录", "summary": "旧内容",
                                  "state": "confirmed"})
        remote2 = self.writer.queue({"topic": "新主题", "title": "远端", "summary": "远端内容",
                                      "state": "confirmed"})
        self.writer.sync(0, publish_ids={remote2["id"]})
        context = memory.turn(self.reader, "之前 新主题 怎么定的？", "DSH")["context"]
        self.assertNotIn("远端内容", context)
        self.assertEqual(self.reader.status()["pending"], 1)
        self.assertFalse((self.shared / "_changes" / (old["id"] + ".json")).exists())
        self.reader.sync()
        context = memory.turn(self.reader, "之前 新主题 怎么定的？", "DSH")["context"]
        self.assertIn("远端内容", context)

    def test_pull_failure_keeps_local_recall_working_and_retries(self):
        self.authorize(self.reader)
        memory.turn(self.reader, "之前 Aurora 怎么定的？", "DSH")
        self.reader.queue({"topic": "本机", "title": "本地决定", "summary": "本地离线内容",
                            "state": "confirmed"}, pending=False, local_only=True)
        self.authorize(self.writer)
        memory.turn(self.writer, "关于 Aurora，最终决定将索引放到松果库。", "DSH")
        with patch.object(self.reader.drive, "changes", side_effect=OSError("offline")):
            context = memory.turn(self.reader, "之前 本地决定 怎么定的？", "DSH")["context"]
        self.assertIn("本地离线内容", context)
        self.assertNotIn("松果库", context)
        context = memory.turn(self.reader, "之前 Aurora 怎么定的？", "DSH")["context"]
        self.assertIn("松果库", context)

    def test_paused_and_sensitive_turns_do_not_pull_or_authorize(self):
        self.publish_remote()
        self.authorize(self.reader)
        memory.set_policy(self.reader.home, "manual", True, list(memory.KINDS))
        self.assertEqual(memory.turn(self.reader, "之前 Aurora 怎么定的？", "DSH")["context"], "")
        self.assertEqual(self.reader.status()["records"], 0)
        self.assertIsNone(memory._meta_get(self.reader, memory.AUTOSYNC_DIR))
        for index, text in enumerate(("不要记住这些内容", "最终决定：API_KEY=abcdef")):
            client = setup_local(self.root / ("private" + str(index)), self.shared)
            self.authorize(client)
            self.assertEqual(memory.turn(client, text, "DSH")["context"], "")
            self.assertEqual(client.status()["records"], 0)
            self.assertIsNone(memory._meta_get(client, memory.AUTOSYNC_DIR))
        client = setup_local(self.root / "no-recall", self.shared)
        self.authorize(client)
        memory.set_policy(client.home, "smart", False, list(memory.KINDS))
        memory.turn(client, "之前 Aurora 怎么定的？", "DSH")
        self.assertEqual(client.status()["records"], 0)
        self.assertIsNone(memory._meta_get(client, memory.AUTOSYNC_DIR))

    def test_uploaded_ids_do_not_grow_without_bound(self):
        self.authorize(self.writer)
        for index in range(5):
            result = memory.suggest(self.writer, "decision", "项目" + str(index),
                                    "标题" + str(index), "内容" + str(index), source="DSH")
            self.assertEqual(result["status"], "queued")
            self.assertEqual(result["autosync"]["status"], "synced")
        self.assertEqual(self.writer.status()["pending"], 0)
        self.assertEqual(set(memory._meta_get(self.writer, memory.AUTOSYNC_IDS) and
                             json.loads(memory._meta_get(self.writer, memory.AUTOSYNC_IDS)) or []), set())
        self.assertEqual(len(list((self.shared / "_changes").glob("*.json"))), 5)

    def test_failed_upload_id_is_pruned_after_later_success(self):
        self.authorize(self.writer)
        with patch.object(self.writer, "sync", side_effect=OSError("offline")):
            failed = memory.suggest(self.writer, "summary", "失败项目", "进度", "离线保存", source="DSH")
        self.assertEqual(failed["autosync"]["status"], "failed")
        stored = json.loads(memory._meta_get(self.writer, memory.AUTOSYNC_IDS))
        self.assertEqual(stored, [failed["id"]])
        self.writer.sync()
        memory.suggest(self.writer, "summary", "后续项目", "进度", "恢复上传", source="DSH")
        stored = json.loads(memory._meta_get(self.writer, memory.AUTOSYNC_IDS))
        self.assertNotIn(failed["id"], stored)

    def test_legacy_explicit_auto_keeps_review_and_untouched_memory_json(self):
        self.authorize(self.writer)
        path = self.writer.home / "memory.json"
        path.write_text(json.dumps({"mode": "auto", "recall": True, "kinds": list(memory.KINDS)}),
                        encoding="utf-8")
        before = path.read_bytes()
        mode = path.stat().st_mode & 0o777
        result = memory.suggest(self.writer, "summary", "旧项目", "阶段", "旧摘要", source="DSH")
        self.assertEqual(result["status"], "suggested")
        self.assertEqual(len(memory.candidates(self.writer)), 1)
        self.assertEqual(self.writer.status()["records"], 0)
        memory.turn(self.writer, "最终决定：Aurora 使用旧队列。", "DSH")
        self.assertEqual(self.writer.status()["pending"], 1)
        self.assertEqual(self.writer.status()["last_sync"], None)
        self.assertFalse(list((self.shared / "_changes").glob("*.json")))
        self.assertEqual(path.read_bytes(), before)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, mode)

    def test_new_default_has_no_memory_json_and_all_kinds(self):
        client = setup_local(self.root / "fresh", self.shared)
        self.assertFalse((client.home / "memory.json").exists())
        settings = memory.policy(client.home)
        self.assertEqual(settings, {"mode": "auto", "recall": True, "kinds": list(memory.KINDS)})
        for kind in memory.KINDS:
            result = memory.suggest(client, kind, "主题" + kind, "标题", "摘要" + kind, source="DSH")
            self.assertEqual(result["status"], "queued")
            self.assertTrue(result["local_only"])
            self.assertFalse((client.home / "memory.json").exists())
        self.assertEqual(memory.candidates(client), [])
        self.assertEqual(client.status()["records"], len(memory.KINDS))
        self.assertEqual(client.sync()["published"], 0)


if __name__ == "__main__":
    unittest.main()
