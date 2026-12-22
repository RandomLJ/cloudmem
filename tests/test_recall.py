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
