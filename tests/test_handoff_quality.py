import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cloudmem import memory
from cloudmem.cli import setup_local


class HandoffQualityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = setup_local(self.root / "home")

    def current(self, **filters):
        return [n for n in self.client.indexed_notes().values()
                if n["current"] and all(n.get(k) == v for k, v in filters.items())]

    def test_repeat_automatic_capture_is_deduplicated_across_sources_and_kinds(self):
        first = memory.suggest(
            self.client, "progress", "Aurora", "Phase 1",
            "Milestone ready for QA.", source="Claude Code")
        self.assertEqual(first["status"], "queued")
        for kind, title, summary, source in (
            ("progress", "另一标题", "  milestone   READY for qa. ", "DSH"),
            ("decision", "QA", "Milestone ready for QA.", "Antigravity"),
            ("lesson", "QA", "Milestone ready for QA.", "MCP"),
        ):
            repeat = memory.suggest(
                self.client, kind, "Aurora", title, summary, source=source)
            self.assertEqual(repeat["status"], "duplicate")
            self.assertEqual(repeat["id"], first["id"])
        self.assertEqual(self.client.status()["records"], 1)

    def test_manual_correction_stays_current_when_old_automatic_text_repeats(self):
        text = "关于 Aurora，最终决定采用本地索引。"
        memory.turn(self.client, text, "DSH")
        stored = self.current(topic="Aurora", kind="decision")
        self.assertEqual(len(stored), 1)
        old_id = stored[0]["id"]
        correction = self.client.queue({
            "topic": "Aurora", "title": "Aurora的决定",
            "summary": "采用共享索引。", "state": "confirmed",
            "source": "CloudMem UI",
        }, replace_current=True)
        self.assertNotEqual(correction["id"], old_id)

        repeated = memory.turn(self.client, text, "Claude Code")
        self.assertIn("duplicate", repeated["context"])
        current = self.current(topic="Aurora")
        self.assertEqual([n["id"] for n in current], [correction["id"]])
        self.assertEqual(current[0]["summary"], "采用共享索引。")
        self.assertNotIn("采用本地索引", json.dumps(current, ensure_ascii=False))
        self.assertEqual(self.client.status()["records"], 2)

    def test_continuation_prefers_current_progress_and_surfaces_conflicting_confirmed_decisions(self):
        alpha = self.root / "Alpha"
        beta = self.root / "Beta"
        alpha.mkdir()
        beta.mkdir()
        memory.suggest(
            self.client, "progress", "Alpha", "进展",
            "第一阶段完成，下一步补测试。", source="Claude Code")
        current_progress = memory.suggest(
            self.client, "progress", "Alpha", "进展",
            "第二阶段完成，下一步发布。", source="DSH")
        self.assertEqual(current_progress["status"], "queued")
        memory.suggest(
            self.client, "progress", "Beta", "进展",
            "Beta 的无关进展。", source="Claude Code")
        for summary, source in (("周五发布。", "DSH"), ("周六发布。", "Claude Code")):
            self.client.queue({
                "topic": "Alpha", "title": "发布窗口",
                "summary": summary, "state": "confirmed", "source": source,
            })

        context = memory.turn(self.client, "接着上次的工作继续", "DSH", str(alpha))["context"]
        self.assertIn("第二阶段完成", context)
        self.assertIn("周五发布", context)
        self.assertIn("周六发布", context)
        self.assertIn('"conflict": true', context)
        self.assertNotIn("第一阶段完成", context)
        self.assertNotIn("Beta 的无关进展", context)

    def test_independent_decisions_are_not_overwritten_by_generated_title(self):
        memory.turn(self.client, "关于 Aurora，最终决定周五发布。", "DSH")
        memory.turn(self.client, "关于 Aurora，最终决定采用本地索引。", "Claude Code")
        self.assertEqual(len(self.current(topic="Aurora", kind="decision")), 2)

    def test_ambiguous_continuation_does_not_cross_projects(self):
        alpha = self.root / "Alpha"
        beta = self.root / "Beta"
        alpha.mkdir()
        beta.mkdir()
        memory.suggest(
            self.client, "progress", "Alpha", "进展",
            "Alpha 当前进展。", source="DSH")
        memory.suggest(
            self.client, "progress", "Beta", "进展",
            "Beta 当前进展。", source="DSH")
        memory.suggest(
            self.client, "lesson", "Alpha", "接口",
            "统一方案约定。", source="DSH")
        memory.suggest(
            self.client, "lesson", "Beta", "接口",
            "统一方案约定。", source="Claude Code")

        ambiguous = memory.turn(self.client, "继续统一方案约定", "DSH", "")["context"]
        self.assertNotIn("Alpha 当前进展", ambiguous)
        self.assertNotIn("Beta 当前进展", ambiguous)
        self.assertNotIn("统一方案约定", ambiguous)

        scoped = memory.turn(self.client, "继续统一方案约定", "DSH", str(alpha))["context"]
        self.assertIn("Alpha 当前进展", scoped)
        self.assertNotIn("Beta 当前进展", scoped)

    def test_smart_review_preserves_kind_and_dedupes_bilingual_variants(self):
        memory.set_policy(self.client.home, "smart", True, list(memory.KINDS))
        candidate = memory.suggest(
            self.client, "lesson", "Aurora", "阶段",
            "Stage one complete.", source="DSH")
        self.assertEqual(candidate["status"], "suggested")
        self.assertEqual(memory.suggest(
            self.client, "lesson", "Aurora", "Different title",
            " stage   ONE complete. ", source="Claude Code")["status"], "duplicate")
        reviewed = memory.review(self.client, candidate["id"], True)
        note = self.client.indexed_notes()[reviewed["id"]]
        self.assertEqual((note["kind"], note["state"]), ("lesson", "confirmed"))
        self.assertEqual(memory.suggest(
            self.client, "lesson", "Aurora", "重复",
            "Stage one complete.", source="MCP")["status"], "duplicate")

        auto = setup_local(self.root / "auto")
        for source in ("DSH", "Claude Code"):
            memory.turn(auto, "以后我的技术文档都用中文。", source)
            memory.turn(auto, "I prefer concise English answers.", source)
        prefs = [n for n in auto.indexed_notes().values()
                 if n["current"] and n.get("kind") == "preference"]
        self.assertEqual(len(prefs), 2)
        self.assertEqual(
            {n["summary"] for n in prefs},
            {"以后我的技术文档都用中文。", "I prefer concise English answers."})


if __name__ == "__main__":
    unittest.main()
