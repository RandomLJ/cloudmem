import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cloudmem import codex_capture, memory
from cloudmem.cli import setup_local


class CodexCapture(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client = setup_local(Path(tmp.name) / "store")
        self.home = self.client.home
        self.ids = dict(session_id="one", turn_id="two", cwd=str(Path(tmp.name) / "Harbor"))

    def begin(self, prompt="修复分页并跑回归", **kwargs):
        event = dict(self.ids, hook_event_name="UserPromptSubmit", prompt=prompt, **kwargs)
        return memory.prompt_hook(self.home, json.dumps(event).encode(), "Codex")

    def end(self, text="已修复分页计数。下一步验证空列表。", **kwargs):
        event = dict(self.ids, hook_event_name="Stop", last_assistant_message=text, **kwargs)
        self.assertEqual(codex_capture.stop(self.home, json.dumps(event).encode()), {})

    def test_real_work_summary_and_resume(self):
        self.begin()
        self.end()
        self.end("已完成伪造的重复回调。")
        self.begin()
        self.end()
        record, = self.client.indexed_notes().values()
        self.assertEqual((record["topic"], record["state"], record["kind"]), ("Harbor", "draft", "progress"))
        self.assertIn("空列表", record["summary"])
        self.assertIn("分页计数", memory.turn(self.client, "继续工作", "DSH", "Harbor")["context"])
        self.assertEqual(self.client.status()["pending"], 0)

    def test_user_todo_survives_omission_and_recap_is_not_new_work(self):
        self.begin("我们决定每箱最多放 8 件，避免运输超重。帮我复核这批 67 件货。下一轮再算运费和退货。")
        self.end("共需 **9 箱**，最后一箱装 **3 件**。\n\n复核：8 箱 × 8 件 + 3 件 = 67 件。")
        notes = {n["kind"]: n for n in self.client.indexed_notes().values()}
        self.assertEqual(notes["decision"]["summary"], "每箱最多放 8 件，避免运输超重。")
        self.assertIn("运费和退货", notes["progress"]["summary"])
        self.assertIn("67 件", notes["progress"]["summary"])
        self.begin("上轮的结果是什么？")
        self.end("已完成装箱核算。")
        self.assertEqual(self.client.status()["records"], 2)
        self.assertEqual(list((self.home / "codex-turns").glob("*.ok")), [])

    def test_muting_between_events_and_untrusted_input(self):
        self.begin()
        memory.turn(self.client, "这次对话不要记录", "Codex", self.ids["cwd"])
        self.end()
        self.assertEqual(self.client.status()["records"], 0)
        for raw in (b"{", b"[]", b"x" * 1048577):
            self.assertEqual(codex_capture.stop(self.home, raw), {})

    def test_requires_pair_and_respects_privacy(self):
        self.end()
        self.begin()
        self.end(turn_id="wrong")
        self.end(session_id="wrong")
        self.end(cwd="Other")
        self.end(agent_id="child")
        self.end(stop_hook_active=True)
        for text in ("先别记，修复页面", "仅本次，修复页面", "password=abcd", "这次不要记录", "举例说明"):
            self.begin(text)
            self.end()
        self.begin()
        memory.set_policy(self.home, "manual", True, [])
        self.end()
        self.assertEqual(self.client.status()["records"], 0)

    def test_skip_noise_secrets_and_code(self):
        for text in ("收到。", "明天天气怎么样？", "如果已完成分页，请回复。", "已修复分页。密码是123456",
                     "示例：已完成任务。", "已完成任务。请不要保存", "~~~\n已完成虚构任务。\n~~~",
                     "已修复分页，详见 https://example.org/", "已验证账号。API_KEY=abcdef"):
            with self.subTest(text=text):
                self.assertEqual(codex_capture.extract(text), "")

    def test_bullets_and_decision_provenance(self):
        self.begin()
        self.end("**已完成**\n- 分页回归测试\n**下一步**\n- 验证异常输入\n\n决定采用单一队列。")
        record, = self.client.indexed_notes().values()
        for phrase in ("分页回归测试", "验证异常输入", "单一队列"):
            self.assertIn(phrase, record["summary"])
        self.assertEqual(record["state"], "draft")
        self.begin("我们决定采用单一队列。")
        self.end("收到。")
        self.assertEqual(len([n for n in self.client.indexed_notes().values() if n["state"] == "confirmed"]), 1)

    def test_morning_five_real_work_turns_and_repro_cases(self):
        # Exact reproduction cases that previously failed in 1.2.0.
        self.assertIn("发布验证", codex_capture.extract("已完成发布验证。"))
        self.assertEqual(codex_capture.extract("已完成发布验证。查看 examples/demo.py"), "已完成发布验证。")
        self.assertIn("1.2.0", codex_capture.extract("CloudMem 1.2.0 已发布。"))
        self.assertIn("正式发布", codex_capture.extract("CloudMem 1.2.0 已正式发布。"))

        real_turns = [
            (
                "turn-1",
                "把 CloudMem 提交收录到 awesome-agent-memory，补齐英文翻译说明",
                "CloudMem 已被 awesome-agent-memory 收录，并完善了中英文翻译介绍。",
                "awesome-agent-memory",
            ),
            (
                "turn-2",
                "降低使用门槛并优化冲突处理，顺便检查 examples/demo.py",
                "降低了使用门槛、优化了冲突处理，并同步更新了 `examples/demo.py`。",
                "冲突处理",
            ),
            (
                "turn-3",
                "发布 CloudMem 1.1.0，优化 Token 消耗",
                "已发布 CloudMem 1.1.0，优化了 Token 消耗。详见 [测量脚本](https://github.com/RandomLJ/cloudmem/blob/main/examples/measure_context.py)。",
                "1.1.0",
            ),
            (
                "turn-4",
                "用真实助手跑对照测试，不要只测虚构项目，然后更新文档",
                "完成了真实助手对照测试（不再只依赖虚构项目），更新了文档和验收说明。",
                "真实助手对照测试",
            ),
            (
                "turn-5",
                "发布 CloudMem 1.2.0 并优化任务记忆召回",
                "CloudMem 1.2.0 已正式发布，优化了任务记忆召回。同步更新了 examples/measure_context.py。",
                "1.2.0",
            ),
        ]
        for turn_id, prompt, reply, expected in real_turns:
            with self.subTest(turn=turn_id):
                self.begin(prompt, turn_id=turn_id)
                self.end(reply, turn_id=turn_id)
                current = [n for n in self.client.indexed_notes().values() if n["current"] and n.get("kind") == "progress"]
                self.assertEqual(len(current), 1)
                self.assertIn(expected, current[0]["summary"])

        stats = codex_capture.activity._load_activity(self.home)["codex"]["capture"]
        self.assertEqual(stats["processed"], 5)
        self.assertEqual(stats["saved"], 5)
        self.assertEqual(stats["skipped"], 0)

    def test_segment_filtering_preserves_work_and_sanitizes_local_paths(self):
        reply = (
            "## 本次改动\n"
            "- 已修复 C:\\Users\\alice\\repo\\codex_capture.py 的关键词误杀与密码过滤边界测试\n"
            "- 已发布 CloudMem 1.2.1，详见 https://example.org/\n\n"
            "## 示例\n"
            "- 示例：已完成虚构订单导出\n\n"
            "```python\n"
            "# example.com 虚构示例\n"
            "print('已完成模拟任务')\n"
            "```\n\n"
            "## 下一步\n"
            "- 建议下一步在 Codex 新会话里做真实轮次验收\n"
        )
        summary, reason = codex_capture.extract_detail(reply)
        self.assertEqual(reason, "saved")
        self.assertIn("codex_capture.py", summary)
        self.assertIn("真实轮次验收", summary)
        self.assertNotIn("alice", summary)
        self.assertNotIn("example.org", summary)
        self.assertNotIn("虚构订单导出", summary)
        self.assertNotIn("模拟任务", summary)

    def test_work_outcome_fallback_captures_colloquial_work_but_skips_chat_and_qa(self):
        colloquial = "这轮把首页和冲突弹窗顺了一遍，cloudmem/web/assistants.js 改动后 183 个测试全绿，代码推到 main 了。"
        summary, reason = codex_capture.extract_detail(colloquial)
        self.assertEqual(reason, "saved_fallback")
        self.assertIn("assistants.js", summary)
        self.assertIn("183", summary)

        for non_work in (
            "Python 的列表推导式可以用 [x * 2 for x in nums] 来简化循环。",
            "你可以打开 README.md 看看具体说明。",
            "你好，有什么可以帮你的？",
            "暂定下周再看看要不要改这个模块。",
        ):
            with self.subTest(non_work=non_work):
                self.assertEqual(codex_capture.extract_detail(non_work), ("", "no_work_signal"))

    def test_cwd_normalization_skip_telemetry_and_no_content_leak(self):
        import os

        work_dir = Path(self.ids["cwd"])
        work_dir.mkdir(parents=True, exist_ok=True)
        # Mismatched slash style (and drive casing on Windows) still pairs cleanly.
        alt_cwd = str(work_dir).replace("\\", "/") + "/"
        if os.name == "nt" and alt_cwd[1:2] == ":":
            alt_cwd = (alt_cwd[0].lower() if alt_cwd[0].isupper() else alt_cwd[0].upper()) + alt_cwd[1:]
        self.begin("修复密钥过滤误杀问题", turn_id="norm-1", cwd=str(work_dir))
        self.end("已修复密钥过滤误杀，单元测试全部通过。", turn_id="norm-1", cwd=alt_cwd)
        self.assertEqual(self.client.status()["records"], 1)

        # Unpaired stop records no_ticket.
        self.end("已完成某项工作。", turn_id="missing-begin")
        # Opted-out prompt records prompt_opt_out and leaves no ticket files behind.
        self.begin("先别记，处理一下私密任务 SECRET_PHRASE_XYZ", turn_id="opt-out")
        self.end("已完成私密任务 SECRET_PHRASE_XYZ。", turn_id="opt-out")
        # Secret reply records reply_secret.
        self.begin("检查配置", turn_id="sec-reply")
        self.end("已检查配置，API_KEY=supersecretvalue999。", turn_id="sec-reply")
        self.assertEqual(list((self.home / "codex-turns").glob("*.ok")), [])
        self.assertEqual(list((self.home / "codex-turns").glob("*.skip")), [])

        raw_activity = (self.home / "activity.json").read_text(encoding="utf-8")
        self.assertNotIn("SECRET_PHRASE_XYZ", raw_activity)
        self.assertNotIn("supersecretvalue999", raw_activity)
        stats = json.loads(raw_activity)["clients"]["codex"]["capture"]
        self.assertEqual((stats["processed"], stats["saved"], stats["skipped"]), (4, 1, 3))
        self.assertEqual([r["reason"] for r in stats["recent"]],
                         ["reply_secret", "prompt_opt_out", "no_ticket", "saved"])

    def test_codex_agent_suggest_deduplicates_stop_hook(self):
        import subprocess
        import sys

        hook_out = self.begin("发布 1.2.1 并补齐可观测性", turn_id="agent-1")
        context = hook_out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("memory-suggest", context)
        key = context.split("--turn-key ")[1][:64]
        self.begin("独立导出功能", session_id="other", turn_id="agent-1")

        proc = subprocess.run(
            [
                sys.executable, "-m", "cloudmem", "--home", str(self.home),
                "--client-id", "codex", "memory-suggest",
                "--turn-key", key, "--kind", "progress",
                "--topic", "Harbor",
                "--title", "1.2.1 自动记忆修复",
                "--summary", "已完成分段提取与可观测性改造，回归全部通过；下一步发版验收。",
            ],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "queued")

        # Stop fires afterward for the same turn and must not overwrite the richer agent summary.
        self.end("已完成修复。", turn_id="agent-1")
        notes = [n for n in self.client.indexed_notes().values() if n["current"]]
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["source"], "Codex")
        self.assertIn("分段提取与可观测性改造", notes[0]["summary"])
        stats = codex_capture.activity._load_activity(self.home)["codex"]["capture"]
        self.assertEqual((stats["processed"], stats["saved"], stats["skipped"]), (1, 1, 0))
        self.assertEqual(stats["last_reason"], "saved_agent")

        self.end("已完成独立的导出功能。", session_id="other", turn_id="agent-1")
        notes = [n for n in self.client.indexed_notes().values() if n["current"]]
        self.assertIn("独立的导出功能", notes[0]["summary"])
        stats = codex_capture.activity._load_activity(self.home)["codex"]["capture"]
        self.assertEqual((stats["processed"], stats["saved"]), (2, 2))

    def test_refusal_anywhere_vetoes_the_reply(self):
        for suffix in ("不要保存。", "别保存。", "请不要保存。",
                       "a" * 13000 + "\n请不要保存。\n" + "b" * 13000,
                       "a" * 100001 + "\n不要记录。"):
            self.begin()
            self.end("已完成分页修复。" + suffix)
        self.assertEqual(self.client.status()["records"], 0)
        stats = codex_capture.activity._load_activity(self.home)["codex"]["capture"]
        self.assertEqual([r["reason"] for r in stats["recent"]], ["reply_opt_out"] * 5)

    def test_skip_quotes_tables_and_example_sections(self):
        text = ("好消息，**项目已经被 \u0060catalog-list\u0060 正式收录了！**\n"
                "## 验证结果\n| 验证项目 | 结果 |\n|---|---|\n| Python 测试 | 全部通过 |\n"
                "> 最终决定采用本地队列。\n## 示例\n\n### 已完成\n已完成虚构功能。\n"
                "| 已完成虚构改动 | 通过 |\n## 下一步\n- 检查收录页面")
        summary = codex_capture.extract(text)
        for phrase in ("catalog-list", "Python 测试", "检查收录页面"):
            self.assertIn(phrase, summary)
        for phrase in ("验证项目", "虚构", "本地队列"):
            self.assertNotIn(phrase, summary)
        self.assertEqual(codex_capture.extract("## 示例\n\n> 最终决定采用本地队列。"), "")

    def test_no_agent_instruction_when_progress_disabled(self):
        memory.set_policy(self.home, "smart", True, ["lesson"])
        self.assertNotIn("memory-suggest", str(self.begin()))
        self.end()
        self.assertEqual(self.client.status()["records"], 0)
        self.assertEqual(codex_capture.activity._load_activity(self.home)["codex"]["capture"]["last_reason"],
                         "policy_disabled")
