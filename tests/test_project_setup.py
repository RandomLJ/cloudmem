import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cloudmem import dashboard, memory, projects
from cloudmem.cli import setup_local
from cloudmem.codex_setup import _review_state


class ProjectSetup(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = setup_local(self.root / "home")

    def note(self, topic, title):
        return self.client.queue(dict(topic=topic, title=title, summary=title, state="confirmed"))["id"]

    def test_alias_is_reversible_and_revisions_keep_original_parent(self):
        old = self.note("CloudMem 产品方向", "安装策略")
        self.note("CloudMem", "测试结果")
        self.note("cloudmem", "改进记录")
        self.note("CloudMem Pro", "独立产品")
        before = self.client.rows()
        projects.change(self.client, "CloudMem 产品方向", "CloudMem")
        self.assertEqual(before, self.client.rows())
        self.assertEqual(self.client.list_records()["topics"], {"CloudMem": 3, "CloudMem Pro": 1})
        self.assertIn("安装策略", memory.turn(self.client, "继续工作", "Codex", "cloudmem")["context"])
        new = self.note("CloudMem 产品方向", "新计划")
        self.assertEqual(self.client.indexed_notes()[new]["topic"], "CloudMem")
        dashboard.update(self.client, dict(action="save", topic="CloudMem", title="安装策略",
                                           summary="修改后的策略", parents=[old]))
        self.assertFalse(self.client.indexed_notes()[old]["current"])
        projects.change(self.client, "CloudMem 产品方向")
        self.assertEqual(self.client.list_records(topic="CloudMem 产品方向")["total"], 1)
        self.assertEqual(self.client.list_records(topic="cloudmem")["total"], 3)

    def test_categories_are_not_projects_and_privacy_cannot_be_weakened(self):
        self.note("CloudMem", "原始决定")
        self.note("cloudmem 产品方向", "后续改进")
        self.assertEqual(self.client.list_records()["topics"], {"CloudMem": 2})
        self.note("Private", "保密")
        memory._mark_project_local_only(self.client, "Private")
        with self.assertRaises(ValueError):
            projects.change(self.client, "Private", "CloudMem")

    def test_workspace_and_content_avoid_new_projects(self):
        self.note("CloudMem", "发布")
        self.note("OAS", "分组")
        repo = self.root / "cloudmem"
        (repo / ".git").mkdir(parents=True)
        (repo / "docs").mkdir()
        memory.turn(self.client, "我们决定精简安装。", "Codex", repo / "docs")
        memory.turn(self.client, "我们决定为 CloudMem 增加授权提示。", "DSH")
        self.note("产品方向", "CloudMem 首次使用")
        self.note("随记", "比较 CloudMem 与 OAS")
        self.note("随记", "改进 CloudMem 安装")
        self.assertEqual(self.client.list_records()["topics"], {"CloudMem": 5, "OAS": 1, "随记": 1})

    def test_hook_reader_does_not_wait_for_eof(self):
        from cloudmem.cli import _read_hook_event
        from unittest.mock import Mock
        stream = Mock()
        stream.read1.side_effect = [b'{"a":{', b'}', b'}', AssertionError("waited for EOF")]
        self.assertEqual(_read_hook_event(stream), b'{"a":{}}')

    def test_codex_auto_preflight_and_authorization(self):
        with patch.dict(os.environ, USERPROFILE=str(self.root), HOME=str(self.root),
                        CODEX_HOME=str(self.root / ".codex")), dashboard.make_server(self.client) as server, \
                patch("cloudmem.codex_setup.executable", return_value="codex"), \
                patch("cloudmem.codex_setup.open_review", return_value=True) as launch:
            data = dict(client="codex", operation="automatic")
            plan = dashboard.settings(server, dict(action="client-plan", **data))
            self.assertEqual(len(plan["paths"]), 2)
            self.assertFalse((self.root / ".codex/hooks.json").exists())
            with self.assertRaises(ValueError):
                dashboard.settings(server, dict(action="client-apply", token=plan["token"],
                                                 client="codex", operation="connect"))
            launch.assert_not_called()
            plan = dashboard.settings(server, dict(action="client-plan", **data))
            dashboard.settings(server, dict(action="client-apply", token=plan["token"], **data))
            launch.assert_called_once()
            self.assertTrue((self.root / ".codex/hooks.json").exists())
            self.assertTrue((self.root / ".codex/skills/cloudmem/SKILL.md").exists())

    def test_both_exact_commands_must_be_enabled_and_trusted(self):
        hooks = [dict(eventName=event, enabled=True, sourcePath="hooks.json", command=cmd,
                      trustStatus="trusted", handlerType="command")
                 for event, cmd in (("userPromptSubmit", "a"), ("stop", "b"))]
        def status():
            return _review_state({"data": [{"hooks": hooks}]}, Path("hooks.json"),
                                 {"command": "a", "stop_command": "b"})
        self.assertEqual(status(), "trusted")
        hooks[1]["trustStatus"] = "modified"
        self.assertEqual(status(), "review")
        hooks[1]["enabled"] = False
        self.assertEqual(status(), "disabled")
        hooks[1]["command"] = "unknown"
        self.assertEqual(status(), "unknown")
