import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cloudmem import memory
from cloudmem.cli import setup_local
from examples.measure_context import FOCUS, seed_handoff, seed_tasks


class HandoffQualityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = setup_local(self.root / "home")

    def current(self, **filters):
        return [n for n in self.client.indexed_notes().values()
                if n["current"] and all(n.get(k) == v for k, v in filters.items())]

    def test_named_task_beats_more_recent_work_within_the_same_budget(self):
        seed_tasks(self.client)
        self.client.queue(dict(topic="Other", title="计费", summary="跨项目干扰", state="confirmed"))
        for prompt, name in ((FOCUS, "计费"), ("继续处理计费问题", "计费"),
                             ("Resume Delta export. Reply in English.", "Export"), ("继续工作，处理通知问题", "通知")):
            with self.subTest(prompt=prompt):
                ctx = memory.turn(self.client, prompt, "DSH", "Delta")["context"]
                payload = ctx[ctx.index("[{"):]
                self.assertLessEqual(len(payload), memory.AUTO_RECORD_CHARS)
                rows = json.loads(payload)
                self.assertCountEqual([n["title"] for n in rows], [f"{name} {i}" for i in range(4)])
                self.assertEqual(sum(n["state"] == "draft" for n in rows), 2)

    def test_task_in_body_keeps_conflicting_sibling_but_not_substring_matches(self):
        for title, text in (("Retry", "CASE17: 20s"), ("Retry", "alternate: 30s"), ("Other", "CASE170")):
            self.client.queue(dict(topic="Delta", title=title, summary=text, state="confirmed"))
        ctx = memory.turn(self.client, "Resume CASE17", "Codex", "Delta")["context"]
        self.assertIn("20s", ctx)
        self.assertIn("30s", ctx)
        self.assertIn("Unresolved conflict", ctx)
        self.assertNotIn("CASE170", ctx)

    def test_brief_keeps_old_decisions_and_open_work_across_clients(self):
        seed_handoff(self.client)
        before = self.client.rows()
        for source in ("Codex", "Claude Code", "Antigravity", "DSH"):
            ctx = memory.turn(self.client, "继续工作", source, "Aurora")["context"]
            for phrase in ("17 秒", "重复计费", "本地队列", "核对账单", "补超时测试", "检查断网恢复"):
                self.assertIn(phrase, ctx)
            self.assertEqual(ctx.count("本地回归已完成"), 1)
            self.assertNotIn("99 秒", ctx)
            self.assertIn('"state": "draft"', ctx)
        self.assertEqual(self.client.rows(), before)

    def test_age_only_fades_ordinary_drafts_and_explicit_recall_still_works(self):
        for title, text in (("临时", "旧沙箱已关闭。"), ("计划", "TODO: check billing.")):
            self.client.queue(dict(topic="Aurora", title=title, kind="progress", summary=text))
        def resume(days):
            with patch("cloudmem.memory.time.time", return_value=now + days * 86400):
                return memory.turn(self.client, "继续工作", "Codex", "Aurora")["context"]
        now = memory.time.time()
        self.assertIn("旧沙箱", resume(29))
        self.assertNotIn("旧沙箱", resume(31))
        self.assertIn("check billing", resume(90))
        with patch("cloudmem.memory.time.time", return_value=now + 90 * 86400):
            ctx = memory.turn(self.client, "之前旧沙箱怎么处理的？", "Codex", "Aurora")["context"]
            self.assertIn("旧沙箱", ctx)
        self.assertIn("旧沙箱", self.client.recall("旧沙箱")[0]["summary"])

    def test_trivial_turns_skip_sync_and_index_but_not_real_requests(self):
        seed_handoff(self.client)
        with patch.object(memory, "_autosync_pull") as pull, patch.object(self.client, "indexed_notes") as index:
            for prompt in ("谢谢！", "好的", "Hi", "2 + 3 = ?", "OK."):
                self.assertEqual(memory.turn(self.client, prompt, "DSH", "Aurora")["context"], "")
            pull.assert_not_called()
            index.assert_not_called()
        ctx = memory.turn(self.client, "好的，帮我写一份技术文档", "Codex", "Aurora")["context"]
        self.assertIn("使用中文", ctx)
        self.assertNotIn("补超时测试", ctx)

    def test_long_progress_keeps_late_decision_and_task_list(self):
        text = ("Checked " + "integration " * 36 +
                ". Decision: keep offline mode. TODO:\n- verify retries\n- check invoices")
        self.client.queue(dict(topic="Aurora", title="Status", kind="progress", summary=text))
        ctx = memory.turn(self.client, "Resume work", "Codex", "Aurora")["context"]
        for term in ("keep offline mode", "verify retries", "check invoices"):
            self.assertIn(term, ctx)

    def test_hook_budget_includes_preferences_and_preserves_late_todo(self):
        for i in range(3):
            self.client.queue(dict(topic="个人偏好", title=str(i), kind="preference",
                                   summary=str(i) + "偏好" * 180, state="confirmed"))
        for i in range(12):
            self.client.queue(dict(topic="Aurora", title=str(i), kind="decision",
                                   summary=str(i) + '内容"\\' * 140, state="confirmed"))
        text = "已完成索引。" * 100 + "待办：复查断网重连。"
        key = self.client.queue(dict(topic="Aurora", title="进度", kind="progress",
                                     summary=text, state="draft"))["id"]
        ctx = memory.turn(self.client, "继续工作", "Codex", "Aurora")["context"]
        payload = ctx[ctx.index("[{"):]
        self.assertLessEqual(len(payload), memory.AUTO_RECORD_CHARS)
        self.assertIn("复查断网重连", json.loads(payload)[0]["summary"])
        self.assertEqual(self.client.indexed_notes()[key]["summary"], text)

    def test_cross_agent_revision_and_history(self):
        first = "我们决定把重试间隔定为 30 秒，降低队列拥堵。下一步验证批量提交。"
        change = "我们决定把重试间隔改为 45 秒，压测发现服务限流。下一步验证弱网恢复。"
        memory.turn(self.client, first, "Antigravity", "BirchCove")
        old = self.current()[0]
        event = dict(hook_event_name="UserPromptSubmit", cwd="BirchCove", prompt=change)
        for _ in range(2):
            memory.prompt_hook(self.client.home, json.dumps(event).encode(), "Codex")
        memory.turn(self.client, first, "DSH", "BirchCove")
        self.assertEqual(self.client.status()["records"], 2)
        current, = self.current()
        self.assertEqual(current["previous"], old["id"])
        self.assertEqual(current["source"], "Codex")
        for source in ("DSH", "Codex", "Antigravity"):
            ctx = memory.turn(self.client, "继续工作", source, "BirchCove")["context"]
            self.assertIn("45 秒", ctx)
            self.assertNotIn("30 秒", ctx)
            self.assertNotIn("批量提交", ctx)
            hist = memory.turn(self.client, "继续工作。上一版是多少？", source, "BirchCove")["context"]
            self.assertIn("30 秒", hist)
            self.assertIn('"current": false', hist)
        self.assertEqual(memory.prompt_hook(self.client.home, json.dumps(dict(event, agent_id="child")), "Codex"), {})
        self.assertEqual(memory.prompt_hook(self.client.home, b'{}', "Codex"), {})

    def test_no_replacement_of_distinct_ambiguous_or_manual_decisions(self):
        for project in ("Aster", "Birch"):
            memory.turn(self.client, "我们决定把重试间隔定为 30 秒。", "DSH", project)
        memory.turn(self.client, "我们决定把超时时间改为 60 秒。", "Codex", "Birch")
        memory.turn(self.client, "我们决定把重试间隔改为 45 秒，仅供讨论。", "DSH", "Birch")
        self.assertEqual(len(self.current(topic="Birch")), 2)
        self.client.queue(dict(topic="Birch", title="重试间隔的决定", kind="decision",
                               summary="把重试间隔改为 39 秒。", source="CloudMem UI", state="confirmed"),
                          replace_current=True)
        for value in (44, 55):
            memory.turn(self.client, f"我们决定把重试间隔改为 {value} 秒。", "Codex", "Birch")
        conflicts = self.current(topic="Birch", title="重试间隔的决定")
        self.assertEqual(len(conflicts), 3)
        self.assertTrue(all(n["conflicts"] for n in conflicts))
        self.assertEqual(len(self.current(topic="Aster")), 1)
        self.assertEqual(len(self.current(title="超时时间的决定")), 1)

    def test_natural_decisions_follow_project_across_agents(self):
        cwd = str(self.root / "LumenPier")
        for text in ("我们决定把重试间隔改为 23 秒，避免重复扣款。下一步验证断网重连。",
                     "采用本地队列，就按这个定。", "就这么定了，周四上线。",
                     "关于 LumenPier，最终决定使用灰度发布。",
                     "关于 Other，最终决定使用独立集群。"):
            memory.turn(self.client, text, "DSH", cwd)
        self.assertEqual(len(self.current(topic="LumenPier")), 4)
        event = dict(hookEventName="PreInvocation", lastUserInput="继续工作", cwd=cwd)
        reply = memory.antigravity_hook(self.client.home, json.dumps(event))
        context = reply["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("skip further memory searches", context)
        for phrase in ("23 秒", "重复扣款", "断网重连", "本地队列", "周四", "灰度发布"):
            self.assertIn(phrase, context)
        self.assertNotIn("独立集群", context)
        self.assertNotIn("23 秒", memory.turn(self.client, "继续工作", "DSH", "Other")["context"])

    def test_tentative_private_and_routine_phrases_do_not_create_decisions(self):
        for text in ("我们决定先试试 15 秒，后面再定。", "我们决定了吗，还是继续讨论？",
                     "草案，最终决定用 30 秒。", "我们决定用 20 秒，这只是个例子。",
                     "我们决定用 17 秒，先别记。", "今天午饭吃什么",
                     "我们决定用 18 秒，还没通过评审。", "我们决定用 19 秒，仅供讨论。"):
            with self.subTest(text=text):
                result = memory.turn(self.client, text, "DSH", "LumenPier")
                if "先别记" in text:
                    self.assertEqual(result["context"], "")
                self.assertEqual(self.client.status()["records"], 0)
                self.assertEqual(memory.candidates(self.client), [])

    def test_acknowledgement_request_is_not_part_of_the_handoff(self):
        text = "我们决定把退避时间改为 43 秒，避免过载。下一步验证批量导入。"
        memory.turn(self.client, text + "只回复收到，无需操作文件。", "DSH", "PineHaven")
        memory.turn(self.client, text, "Antigravity", "PineHaven")
        notes = self.current(topic="PineHaven")
        self.assertEqual([n["summary"] for n in notes], [text.removeprefix("我们决定")])
        memory.turn(self.client, "就这么定了，帮我写个说明。", "DSH", "PineHaven")
        self.assertEqual(self.client.status()["records"], 1)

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
