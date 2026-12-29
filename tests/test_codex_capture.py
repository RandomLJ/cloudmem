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
