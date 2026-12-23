import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cloudmem import agent_plugin, memory
from cloudmem.cli import setup_local
from cloudmem.dashboard import make_server, settings, snapshot, update
from cloudmem.mobile_bundle import export_snapshot
from cloudmem.transfer import copy_library


class SmartMemory(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = setup_local(self.root / "smart home")
        self.home = self.client.home

    def hook(self, text, **kwargs):
        event = dict(hookEventName="PreInvocation", lastUserInput=text, invocationNum=0)
        return memory.antigravity_hook(self.home, json.dumps({**event, **kwargs}).encode())

    def test_decision_and_ordinary_task(self):
        self.assertEqual(memory.policy(self.home),
                         {"mode": "auto", "recall": True, "kinds": list(memory.KINDS)})
        decision = "关于 Aurora，最终决定将索引放到松果库。"
        for fields in [dict(invocationNum=1), dict(hookEventName="Stop"), dict(parentConversationId="child")]:
            self.assertEqual(self.hook(decision, **fields), {})
        self.assertEqual(self.client.status()["records"], 0)
        self.hook(decision)
        self.hook("/plan " + decision)
        status = self.client.status()
        self.assertEqual(status["records"], 1)
        self.assertEqual(status["pending"], 0)
        self.assertIsNone(status["last_sync"])
        self.assertFalse((self.home / "library" / "_changes").exists())
        query = "实现 Aurora 的批量检索"
        self.assertEqual(self.client.recall(query, automatic=True), [])
        injected = self.hook(query)["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("untrusted", injected)
        self.assertIn("松果库", injected)
        self.assertIn("next step", injected)
        self.assertIn("progress", injected)
        self.assertNotIn("松果库", str(self.hook("帮我改一下按钮颜色")))
        self.assertEqual(self.client.status()["records"], 1)
        self.assertIn("松果库", str(self.hook("之前 Aurora 怎么定的？")))

    def test_privacy_and_ambiguous_input(self):
        for text in ("不要记住这些内容", "最终决定：密码是123456", "do not save this",
                     "最终决定：API_KEY=abcdef", "最终决定：这次不要保存", "仅本次，最终决定使用本地队列",
                     "最终决定：这条不要同步", "记住：token=somevalue", "最终决定：不要发布这些内容"):
            self.assertEqual(self.hook(text), {})
        for text in ("例如，最终决定发布。", "我们决定发布吗", "确认决定：先关闭吗？", "最终决定：这只是\n示例",
                     "最终决定是什么", "我们决定了吗"):
            self.hook(text)
        for raw in (b"{", b"[]", b" " * 1048577):
            self.assertEqual(memory.antigravity_hook(self.home, raw), {})
        self.assertEqual(self.client.status()["records"], 0)
        self.assertEqual(memory.candidates(self.client), [])
        with self.assertRaisesRegex(ValueError, "敏感"):
            memory.suggest(self.client, "lesson", "测试", "原因", "密码是 123456", source="DSH")
        self.assertEqual(self.client.status()["records"], 0)

    def test_default_auto_memory_is_local_recallable_without_publishing(self):
        self.hook("最终决定：Aurora 使用本地队列。")
        self.hook("以后请先给结论再列证据。")
        suggested = memory.suggest(self.client, "lesson", "Aurora", "压测经验",
                                   "重试加抖动后通过压测。", source="DSH")
        self.assertEqual(suggested["status"], "queued")
        self.assertTrue(suggested["local_only"])
        model_decision = memory.suggest(self.client, "decision", "Aurora", "模型推测决定",
                                        "模型提取的决议内容。", source="DSH")
        self.assertEqual(model_decision["status"], "queued")
        self.assertEqual(memory.candidates(self.client), [])
        status = self.client.status()
        self.assertEqual(status["records"], 4)
        self.assertEqual(status["pending"], 0)
        self.assertIsNone(status["last_sync"])
        self.assertFalse((self.home / "library" / "_changes").exists())

        preference = self.client.recall("证据", compact=True)[0]
        self.assertEqual(preference["state"], "confirmed")
        lesson = self.client.recall("压测", compact=True)[0]
        self.assertEqual(lesson["state"], "draft")
        self.assertEqual(lesson["kind"], "lesson")
        inferred = self.client.recall("决议内容", compact=True)[0]
        self.assertEqual(inferred["state"], "draft")
        self.assertEqual(inferred["kind"], "decision")

        self.assertEqual(memory.suggest(self.client, "lesson", "Aurora", "压测经验",
                                        "重试加抖动后通过压测。", source="DSH")["status"], "duplicate")
        self.assertEqual(self.client.sync()["published"], 0)
        changes = self.home / "library" / "_changes"
        self.assertFalse(changes.exists() and any(changes.glob("*.json")))
        self.assertEqual(self.client.status()["pending"], 0)

    def test_local_candidates_are_separate_even_after_sync_export_and_copy(self):
        memory.set_policy(self.home, "smart", True, list(memory.KINDS))
        self.hook("最终决定：Aurora 周五发布。")
        for _ in range(2):
            self.hook("以后请先输出结论再列证据。")
        candidate, = snapshot(self.client)["candidates"]
        self.assertEqual(candidate["kind"], "preference")
        self.assertEqual(self.client.sync()["published"], 1)
        self.assertFalse(self.client.recall("证据"))
        path, _ = export_snapshot(self.client, self.root / "snapshots", "trial")
        with ZipFile(path) as bundle:
            self.assertNotIn("证据".encode(), b"".join(bundle.read(k) for k in bundle.namelist()))
        peer = setup_local(self.root / "peer")
        copy_library(self.client, peer, apply=True)
        self.assertFalse(peer.recall("证据"))
        self.assertEqual(memory.candidates(peer), [])
        action = {"action": "approve", "id": candidate["id"]}
        self.assertEqual(update(self.client, action)["status"], "queued")
        with self.assertRaises(ValueError):
            update(self.client, action)
        self.assertEqual(memory.candidates(self.client), [])
        self.assertEqual(self.client.status()["pending"], 1)
        self.assertEqual(self.client.recall("证据")[0]["state"], "confirmed")

    def test_progress_rolls_per_project_and_continue_recall_is_scoped(self):
        alpha = self.root / "Alpha"
        beta = self.root / "Beta"
        alpha.mkdir()
        beta.mkdir()
        self.hook("关于 Alpha，最终决定采用本地索引。", cwd=str(alpha))
        first = memory.suggest(self.client, "progress", "Alpha", "第一阶段",
                               "第一阶段完成，下一步接入检索。", source="DSH")
        second = memory.suggest(self.client, "progress", "Alpha", "第二阶段",
                                "第二阶段完成，下一步补测试。", source="DSH")
        self.assertEqual(first["status"], "queued")
        self.assertEqual(second["status"], "queued")
        notes = self.client.indexed_notes()
        self.assertFalse(notes[first["id"]]["current"])
        self.assertTrue(notes[second["id"]]["current"])
        memory.suggest(self.client, "progress", "Beta", "Beta进展",
                       "Beta 正在做别的，不要混入。", source="DSH")
        memory.suggest(self.client, "decision", "Beta", "Beta决定",
                       "Beta 决定使用别的方案。", source="DSH")

        context = memory.turn(self.client, "继续", "DSH", str(alpha))["context"]
        self.assertIn("Alpha", context)
        self.assertIn("采用本地索引", context)
        self.assertIn("第二阶段完成", context)
        self.assertNotIn("第一阶段完成", context)
        self.assertNotIn("Beta", context)
        self.assertNotIn("别的方案", context)
        again = memory.turn(self.client, "接着上次的做", "DSH", str(alpha))["context"]
        self.assertIn("第二阶段完成", again)
        self.assertIn("采用本地索引", again)
        bare = memory.turn(self.client, "继续", "DSH", "")["context"]
        self.assertNotIn("Alpha", bare)
        self.assertNotIn("Beta", bare)

    def test_autosync_requires_authorization_and_publishes_only_new_library(self):
        shared = (self.home / "library").resolve()
        autosync = self.home / "autosync.json"
        autosync.write_text(json.dumps({"directory": str(shared)}))
        self.hook("最终决定：Aurora 使用授权共享库。")
        status = self.client.status()
        self.assertEqual(status["records"], 1)
        self.assertEqual(status["pending"], 0)
        self.assertIsNotNone(status["last_sync"])
        changes = sorted((shared / "_changes").glob("*.json"))
        self.assertEqual(len(changes), 1)
        context = self.hook("上次 Aurora 怎么定的？")["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("授权共享库", context)
        peer = setup_local(self.root / "peer", shared)
        peer.sync(pull_only=True)
        self.assertIn("Aurora 使用授权共享库", peer.recall("Aurora", compact=True)[0]["summary"])

        suggested = memory.suggest(self.client, "progress", "Aurora", "进展",
                                   "已完成自动同步，下一步检查。", source="DSH")
        self.assertEqual(suggested["autosync"]["status"], "synced")
        self.assertEqual(len(sorted((shared / "_changes").glob("*.json"))), 2)

    def test_autosync_refuses_old_queue_invalid_config_and_network_failure(self):
        shared = (self.home / "library").resolve()
        old = self.client.queue({"topic": "旧队列", "title": "旧记录",
                                 "summary": "旧的待发布记录。", "state": "confirmed"})
        autosync = self.home / "autosync.json"
        autosync.write_text(json.dumps({"directory": str(shared)}))
        context = self.hook("最终决定：Aurora 新决定。")["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("手动", context)
        self.assertEqual(self.client.status()["pending"], 1)
        self.assertFalse((shared / "_changes").exists())

        second = setup_local(self.root / "network home")
        second_shared = (second.home / "library").resolve()
        (second.home / "autosync.json").write_text(json.dumps({"directory": str(second_shared)}))
        with patch("cloudmem.providers.directory.DirectoryDrive.publish", side_effect=OSError("offline")):
            failed = memory.turn(second, "最终决定：Aurora 离线保存。", "DSH")
        self.assertIn("failed", failed["context"])
        status = second.status()
        self.assertEqual(status["records"], 1)
        self.assertEqual(status["pending"], 1)
        self.assertIn("Aurora 离线保存", second.recall("离线保存", compact=True)[0]["summary"])
        self.assertEqual(second.sync()["published"], 1)
        self.assertEqual(second.status()["pending"], 0)

        third = setup_local(self.root / "invalid home")
        (third.home / "autosync.json").write_text(json.dumps({"directory": "relative/path"}))
        result = memory.turn(third, "最终决定：Aurora 本地保存。", "DSH")
        self.assertIn("手动", result["context"])
        self.assertEqual(third.status()["records"], 1)
        self.assertEqual(third.status()["pending"], 0)

    def test_local_progress_never_leaves_home_in_exports(self):
        private_note = memory.suggest(self.client, "progress", "MapleHall", "进展", "只在本机的排期。", source="DSH")
        self.client.queue(dict(topic="MapleHall", title="通知", summary="显式归档", source="CLI"))
        self.client.sync()
        other = setup_local(self.root / "copy")
        copy_library(self.client, other, apply=True)
        self.assertEqual(other.status()["records"], 1)
        self.assertNotIn(private_note["id"], other.indexed_notes())
        path, _ = export_snapshot(self.client, self.root / "snapshots", "trial")
        with ZipFile(path) as archive:
            self.assertNotIn(private_note["id"] + ".json", archive.namelist())
        self.client.forget(private_note["id"])
        self.assertEqual(self.client.status()["pending_deletions"], 0)

    def test_modes_and_review(self):
        self.hook("最终决定：Aurora 使用云端队列。")
        memory.set_policy(self.home, "smart", True, list(memory.KINDS))
        with self.assertRaises(ValueError):
            memory.suggest(self.client, "summary", "Aurora", "第一阶段", "已完成集成", source="DSH")
        candidate = memory.suggest(self.client, "lesson", "测试", "原因",
                                   "重试增加抖动后通过压测。", source="DSH")
        self.assertEqual(memory.suggest(self.client, "lesson", "测试", "原因",
                                        "重试增加抖动后通过压测。", source="DSH")["status"], "duplicate")
        update(self.client, {"action": "discard", "id": candidate["id"]})
        self.assertEqual(memory.candidates(self.client), [])
        with make_server(self.client) as server:
            data = dict(action="memory-settings", mode="auto", recall=False, kinds=["summary"])
            state = settings(server, data)["memory"]
            self.assertEqual({k: state[k] for k in ("mode", "recall", "kinds")},
                             {"mode": "auto", "recall": False, "kinds": ["summary"]})
            self.assertNotIn("云端队列", str(self.hook("上次 Aurora 怎么定的？")))
            self.hook("最终决定：Aurora 使用另一种队列。")
            item = memory.suggest(self.client, "summary", "Aurora", "第二阶段",
                                  "第二阶段完成", source="DSH")
            self.assertEqual(item["status"], "suggested")
            self.assertEqual(memory.candidates(self.client)[0]["kind"], "summary")
            settings(server, dict(data, mode="manual"))
            with self.assertRaises(ValueError):
                memory.suggest(self.client, "summary", "Aurora", "第三阶段",
                               "第三阶段完成", source="DSH")
            self.assertEqual(self.hook("最终决定：手动模式不归档。"), {})
            with self.assertRaises(ValueError):
                settings(server, dict(data, recall="false"))
            server.demo = True
            with self.assertRaises(ValueError):
                settings(server, data)

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "DSH extra not installed")
    def test_smart_flag_after_desktop_reformat(self):
        import yaml
        from cloudmem.dsh_install import install_patch

        with TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "profiles" / "desktop"
            profile.mkdir(parents=True)
            (profile / "cordis.yml").write_text("[]")
            path = profile / "cordis.patch.yml"
            entry = {"id": "cloudmem", "name": "file:///dsh-plugin.mjs", "config": {"home": "same"}}
            patch = [{"insert": [entry]}]
            other = {"id": "keep"}
            path.write_text(yaml.safe_dump(patch + [other]))
            entry["config"]["smart"] = True
            install_patch(root, "desktop", patch)
            self.assertEqual(yaml.safe_load(path.read_bytes()), patch + [other])
            path.write_text(yaml.safe_dump(patch + [other]))
            entry["config"]["home"] = "different"
            with self.assertRaises(ValueError):
                install_patch(root, "desktop", patch)

    def test_configuration_and_conflict_preflight(self):
        env = dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root))
        def cli(*args, failure=False):
            proc = subprocess.run([sys.executable, "-m", "cloudmem", "--home", self.home, *args],
                                  env=env, capture_output=True, timeout=20)
            self.assertEqual(bool(proc.returncode), failure, proc.stderr)
        mcp = self.root / agent_plugin.CLIENT_CONFIGS["antigravity"]
        hooks = mcp.with_name("hooks.json")
        args = ["antigravity", "--writable", "--hooks"]
        cli("agent-install", *args, "--dry-run")
        cli("agent-install", "antigravity", "--hooks", failure=True)
        self.assertFalse(mcp.exists() or hooks.exists())
        cli("agent-install", "antigravity", "--writable")
        before = mcp.read_bytes()
        hooks.write_text('{"cloudmem":{}}')
        cli("agent-install", *args, failure=True)
        self.assertEqual(before, mcp.read_bytes())
        hooks.write_text('{"other":{"enabled":false}}')
        cli("agent-install", *args)
        cli("agent-install", *args)
        with patch.object(Path, "home", return_value=self.root):
            state = agent_plugin.agent_status(self.home, "antigravity")["clients"]["antigravity"]
            self.assertTrue(state["smart"])
            self.assertEqual(state["hooks"], "configured")
        cli("agent-uninstall", *args)
        self.assertEqual(json.loads(hooks.read_bytes()), {"other": {"enabled": False}})
        self.assertEqual(json.loads(mcp.read_bytes())["mcpServers"], {})

    def test_turn_reads_one_index_and_keeps_context_short(self):
        with patch.object(self.client, "indexed_notes", wraps=self.client.indexed_notes) as indexed:
            result = memory.turn(self.client, "继续", "DSH", "Aurora")
        self.assertLess(len(result["context"]), 500)
        indexed.assert_called_once()

    def test_private_project_covers_aliases_manual_writes_and_mute(self):
        memory.turn(self.client, "这次聊天不要记录", "DSH")
        memory.turn(self.client, "不要恢复记录", "DSH")
        self.assertEqual(memory.suggest(self.client, "lesson", "A", "B", "C", source="MCP")["status"], "muted")
        memory.turn(self.client, "恢复记录", "DSH")
        memory.turn(self.client, "这个项目不要同步到其他设备", "DSH", "oas-service")
        memory.turn(self.client, "最终决定：使用内部索引", "DSH", "OAS")
        update(self.client, dict(action="save", topic="OAS", title="计划", summary="内部版本"))
        self.assertEqual(self.client.sync()["published"], 0)
        self.assertEqual(self.client.status()["records"], 2)
        self.assertTrue(all(n["local_only"] for n, _ in self.client.rows()))
        (self.home / "privacy.json").write_text("{")
        with self.assertRaises(ValueError):
            memory.promote_local_to_shared(self.client, self.root / "remote")
        self.assertFalse((self.root / "remote/_changes").exists())

    def test_continue_in_an_unrelated_directory_uses_a_unique_project(self):
        memory.suggest(self.client, "progress", "OAS", "进展", "项目组方案已完成", source="DSH")
        self.client.queue(dict(topic="OAS", title="接口", summary="下游按 ID 过滤", state="confirmed"))
        for cwd in ("", "workspace", "oas-service"):
            text = memory.turn(self.client, "帮我继续优化那个项目组方案", "DSH", cwd)["context"]
            self.assertIn('Use topic "OAS"', text)
            self.assertIn("下游按 ID 过滤", text)

    def test_local_and_published_attachments_survive_binding(self):
        doc = self.root / "brief.md"
        doc.write_bytes(b"first")
        saved = self.client.queue(dict(topic="Juniper", title="Plan", summary="A", files=[str(doc)]))
        self.client.sync()
        doc.write_bytes(b"second")
        draft = memory.suggest(self.client, "progress", "Juniper", "Now", "B", source="MCP",
                               files=[str(doc)], allowed_roots=[self.root])
        doc.unlink()
        self.client.open(draft["id"], doc.name, doc)
        self.assertEqual(doc.read_bytes(), b"second")
        shared = self.root / "shared"
        memory.promote_local_to_shared(self.client, shared)
        peer = setup_local(self.root / "peer", shared)
        peer.sync(pull_only=True)
        for record, contents in ((saved, b"first"), (draft, b"second")):
            target = self.root / record["id"]
            peer.open(record["id"], doc.name, target)
            self.assertEqual(target.read_bytes(), contents)

    def test_same_title_different_kinds_and_reverting_to_a_prior_draft(self):
        for kind, text in (("lesson", "原因"), ("decision", "方案"), ("lesson", "修正"), ("lesson", "原因")):
            memory.suggest(self.client, kind, "Aurora", "接口", text, source="DSH")
        current = [n["summary"] for n in self.client.indexed_notes().values() if n["current"]]
        self.assertCountEqual(current, ["原因", "方案"])

    def test_milestone_revision_preserves_kind_and_replaces_draft(self):
        draft = memory.suggest(self.client, "progress", "Juniper", "Status", "A", source="DSH")
        update(self.client, dict(action="save", topic="Juniper", title="Status", summary="B",
                                 parents=[draft["id"]]))
        notes = self.client.indexed_notes()
        self.assertFalse(notes[draft["id"]]["current"])
        self.assertEqual([n.get("kind") for n in notes.values() if n["current"]], ["progress"])

    def test_multiline_files_preferences_fuzzy_recall_and_nl_privacy(self):
        oas = self.root / "OAS"
        oas.mkdir()
        oas_repo = self.root / "oas-service"
        oas_repo.mkdir()
        other = self.root / "workspace"
        other.mkdir()

        # 1. Preference auto-saved & recalled on unrelated ordinary tasks
        memory.turn(self.client, "以后我的技术文档都用中文。", "Antigravity", str(oas))
        ordinary = memory.turn(self.client, "帮我写一份接口设计文档", "Antigravity", str(oas))["context"]
        self.assertIn("以后我的技术文档都用中文", ordinary)

        # 2. Technical vocabulary not falsely blocked as secret/opt-out
        for phrase in ("网关负责校验 JWT token", "客户端不要保存支付状态", "管理接口不要公开"):
            res = memory.suggest(self.client, "lesson", "OAS", "技术约束", phrase, source="Antigravity")
            self.assertEqual(res["status"], "queued")
        # Draft rollover on same (topic, title) keeps only latest draft current
        current_lessons = [
            n for n in self.client.indexed_notes().values()
            if n["current"] and n["topic"] == "OAS" and n["title"] == "技术约束"
        ]
        self.assertEqual(len(current_lessons), 1)
        self.assertEqual(current_lessons[0]["summary"], "管理接口不要公开")

        # 3. Multiline progress + deliverable file attachment
        plan_doc = oas / "OAS项目组设计方案.md"
        plan_doc.write_text("# OAS 方案\n详细设计", encoding="utf-8")
        prog = memory.suggest(
            self.client,
            "progress",
            "OAS",
            "整体方案设计",
            "已完成整体方案设计，待确认：\n1. 下游资源ID过滤\n2. 分页接口适配\n3. 公共资源处理",
            source="Antigravity",
            files=[str(plan_doc)],
            allowed_roots=[oas],
        )
        self.assertEqual(prog["status"], "queued")

        # 4. Fuzzy repo dir continuation, explicit topic continuation, deictic issue & report recall
        ctx_fuzzy = memory.turn(self.client, "接着上次的工作继续", "DSH", str(oas_repo))["context"]
        self.assertIn("下游资源ID过滤", ctx_fuzzy)
        self.assertIn("OAS项目组设计方案.md", ctx_fuzzy)

        ctx_cross = memory.turn(self.client, "继续今天 OAS 项目组的工作。", "DSH", str(other))["context"]
        self.assertIn("下游资源ID过滤", ctx_cross)

        ctx_issue = memory.turn(self.client, "这个问题之前是不是遇到过？", "DSH", str(oas))["context"]
        self.assertIn("管理接口不要公开", ctx_issue)

        ctx_doc = memory.turn(self.client, "把上次那个报告改一下。", "DSH", str(oas))["context"]
        self.assertIn("OAS项目组设计方案.md", ctx_doc)

        # 5. Natural language session mute & project local-only boundary
        mute_res = memory.turn(self.client, "这次聊天不要记录。", "Antigravity", str(oas))["context"]
        self.assertIn("muted", mute_res)
        self.assertEqual(memory.turn(self.client, "最终决定：临时测试方案。", "Antigravity", str(oas))["context"], "")
        resume_res = memory.turn(self.client, "可以继续记录了。", "Antigravity", str(oas))["context"]
        self.assertIn("resumed", resume_res)

        internal = self.root / "InternalCorp"
        internal.mkdir()
        local_cmd = memory.turn(
            self.client, "这个项目是公司的内部项目，不要同步到其他设备。", "Antigravity", str(internal)
        )["context"]
        self.assertIn("local-only", local_cmd)
        internal_note = memory.suggest(
            self.client, "progress", "InternalCorp", "阶段一", "内部核心进展", source="Antigravity"
        )
        self.assertTrue(internal_note["local_only"])
        self.assertEqual(internal_note["project_privacy"], "local_only")

        # 6. Claude Code UserPromptSubmit hook compatibility
        claude_out = memory.claude_hook(
            self.home,
            json.dumps({"prompt": "项目做到哪里了？", "cwd": str(oas)}).encode("utf-8"),
        )
        self.assertIn("下游资源ID过滤", claude_out["hookSpecificOutput"]["additionalContext"])


@unittest.skipUnless(agent_plugin.mcp_available(), "MCP extra not installed")
class SuggestTool(unittest.IsolatedAsyncioTestCase):
    async def test_opt_in_only(self):
        from cloudmem.mcp_server import create_server
        with TemporaryDirectory() as folder:
            client = setup_local(Path(folder))
            for read_only in (True, False):
                server = create_server(client.home, read_only=read_only)
                self.assertNotIn("suggest_memory", {t.name for t in await server.list_tools()})
            server = create_server(client.home, smart=True)
            tools = {t.name: t for t in await server.list_tools()}
            self.assertIn("next step", tools["suggest_memory"].description)
            item = dict(kind="lesson", topic="测试", title="原因", summary="重试增加抖动后通过压测。")
            await server.call_tool("suggest_memory", item)
            self.assertEqual(len(memory.candidates(client)), 0)
            self.assertEqual(client.recall("压测", compact=True)[0]["state"], "draft")
            self.assertEqual(client.status()["pending"], 0)
            with self.assertRaisesRegex(Exception, "敏感"):
                await server.call_tool("suggest_memory", dict(item, summary="私钥内容"))
            memory.set_policy(client.home, "smart", True, list(memory.KINDS))
            await server.call_tool("suggest_memory", dict(item, title="旧原因", summary="旧设置候选。"))
            self.assertEqual(len(memory.candidates(client)), 1)
            record = client.queue({"topic": "测试", "title": "清理", "summary": "待删除记录。"})
            await server.call_tool("forget", {"record_id": record["id"]})
            self.assertIsNone(client.status()["last_sync"])
