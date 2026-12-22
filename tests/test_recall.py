import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cloudmem.cli import initialize
from cloudmem.core import CloudMem


class RecallTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.shared = self.root / "wiki"
        for name in ("first", "second"):
            initialize(self.root / name, {"directory": str(self.shared)})
        self.first = CloudMem(self.root / "first")
        self.second = CloudMem(self.root / "second")

    def decision(self, client, summary, **details):
        return client.queue({
            "topic": "网关职责", "title": "网关职责",
            "summary": summary, "state": "confirmed", "source": "架构评审",
            **details,
        })

    def test_current_decision_history_and_attachment_views(self):
        old = self.decision(self.first, "网关承担业务授权。")
        diagram = self.root / "design.svg"
        diagram.write_text("<svg/>", encoding="utf-8")
        new = self.decision(self.first, "网关负责鉴权与路由，业务授权归下游。",
                            previous=old["id"], files=[str(diagram)])
        self.decision(self.first, "建议把业务授权移回网关。", state="draft")

        current = self.first.recall("上次网关职责怎么定的", automatic=True, compact=True)
        self.assertEqual([item["id"] for item in current], [new["id"]])
        self.assertTrue(current[0]["current"])
        self.assertEqual(current[0]["source"], "架构评审")
        self.assertEqual(current[0]["attachment_count"], 1)
        self.assertNotIn("files", current[0])
        self.assertNotIn("wiki", current[0])

        history = self.first.recall("上一版网关职责为什么改", automatic=True, compact=True)
        self.assertEqual([item["id"] for item in history], [new["id"], old["id"]])
        self.assertFalse(history[1]["current"])
        self.assertLessEqual(len(json.dumps(history, ensure_ascii=False)), 750)

        attachments = self.first.recall("上次网关职责的附件", automatic=True, compact=True)
        self.assertEqual(attachments[0]["files"], ["design.svg"])

    def test_exact_filename_or_stem_prioritizes_the_attachment(self):
        path = self.root / "Brief-v10.md"
        path.write_bytes(b"contents are not indexed")
        saved = self.decision(self.first, "见文档", files=[str(path)])
        self.decision(self.first, "Brief-v10", title="Brief-v10")
        for query in ("BRIEF-v10", "brief-v10.md", "上次的 Brief-v10.md 在哪里"):
            result = self.first.recall(query, compact=True)[0]
            self.assertEqual(result["id"], saved["id"])
            self.assertEqual(result["files"], [path.name])
        for query in ("brief-v1", "mybrief-v10.md", "md", "contents"):
            self.assertEqual(self.first.recall(query), [])
        self.decision(self.first, "新版本无附件", previous=saved["id"])
        self.assertFalse(any(hit["id"] == saved["id"] for hit in self.first.recall(path.name)))

    def test_conflict_counts_belong_to_each_decision(self):
        for title, count in (("入口", 2), ("出口", 3)):
            for index in range(count):
                self.decision(self.first, str(index), title=title)
        hits = self.first.recall("网关职责", compact=True, limit=5)
        self.assertEqual(len(hits), 5)
        for hit in hits:
            self.assertEqual(hit["conflict_count"], 2 if hit["title"] == "入口" else 3)

    def test_correction_with_explicit_parent_keeps_one_link(self):
        old = self.decision(self.first, "初版")["id"]
        change = dict(topic="网关职责", title="网关职责", state="confirmed", summary="修订")
        saved = self.first.queue({**change, "supersedes": [old]}, replace_current=True)
        retry = self.first.queue({**change, "previous": old})
        self.assertEqual(retry, {"status": "duplicate", "id": saved["id"]})
        self.assertNotIn("supersedes", self.first.indexed_notes()[saved["id"]])

    def test_open_and_idle_sync_skip_full_record_decoding(self):
        saved = self.decision(self.first, "按 ID 打开")
        self.first.sync()
        with patch("cloudmem.core.json.loads", wraps=json.loads) as decode:
            self.assertIn("按 ID 打开", self.first.open(saved["id"]))
            self.assertEqual(decode.call_count, 1)
            decode.reset_mock()
            self.assertEqual(self.first.sync()["published"], 0)
            decode.assert_not_called()

    def test_history_uses_explicit_relationship_and_update_is_idempotent(self):
        old = self.decision(self.first, "网关承担业务授权。")
        self.decision(self.first, "业务授权先放在网关试试。", state="draft")
        history = self.first.lookup("上一版网关职责", automatic=True)
        self.assertEqual([item["id"] for item in history["results"]], [old["id"]])
        self.assertFalse(history["history_available"])

        correction = {"topic": "网关职责", "title": "网关职责", "summary": "业务授权归下游。",
                      "state": "confirmed"}
        new = self.first.queue(correction, replace_current=True)
        self.assertEqual(self.first.queue(correction, replace_current=True),
                         {"status": "duplicate", "id": new["id"]})
        history = self.first.lookup("上一版网关职责", automatic=True)
        self.assertEqual([item["id"] for item in history["results"]], [new["id"], old["id"]])
        self.assertTrue(history["history_available"])

        self.decision(self.first, "网关只负责入口限流。")
        ambiguous = self.first.queue({**correction, "summary": "动态限流归服务网格。"}, replace_current=True)
        self.assertIsNone(next(note["previous"] for note, _ in self.first.rows() if note["id"] == ambiguous["id"]))

    def test_refresh_pulls_peer_decision_and_keeps_own_outbox(self):
        local = self.first.queue({"topic": "存储", "title": "存储", "summary": "本地待提交"})
        remote = self.decision(self.second, "网关只负责鉴权与路由。")
        self.second.sync()
        local_change = self.shared / "_changes" / f"{local['id']}.json"

        found = self.first.lookup("最新的网关职责", refresh=True, automatic=True, compact=True)
        self.assertEqual([item["id"] for item in found["results"]], [remote["id"]])
        self.assertIsNone(found["freshness"])
        self.assertFalse(local_change.exists())
        self.assertEqual(self.first.status()["pending"], 1)

        with patch.object(self.first.drive, "changes", side_effect=OSError("offline")):
            cached = self.first.lookup("最新网关职责", refresh=True, automatic=True, compact=True)
        self.assertEqual(cached["results"], found["results"])
        self.assertEqual(cached["freshness"], "offline_or_refresh_failed")

        self.first.sync()
        self.assertTrue(local_change.exists())

    def test_conflicts_are_visible_and_resolved_by_explicit_supersedes(self):
        first = self.decision(self.first, "网关只负责鉴权。")["id"]
        second = self.decision(self.first, "网关只负责路由。")["id"]
        results = self.first.lookup("网关职责", compact=True)["results"]
        self.assertEqual({item["id"] for item in results}, {first, second})
        self.assertTrue(all(item["current"] and item["conflict"] for item in results))
        self.assertTrue(all(item["conflict_count"] == 2 for item in results))

        resolution = self.decision(self.first, "网关同时负责鉴权和转发。",
                                   supersedes=[first, second])
        results = self.first.lookup("网关职责", compact=True)["results"]
        self.assertEqual([item["id"] for item in results], [resolution["id"]])
        self.assertNotIn("conflict", results[0])

        self.first.sync()
        self.second.sync()
        remote = self.second.lookup("网关职责", compact=True)["results"]
        self.assertEqual([item["id"] for item in remote], [resolution["id"]])
