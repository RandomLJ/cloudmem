from datetime import datetime
import json
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cloudmem import activity, agent_plugin
from cloudmem.cli import setup_local


class ActivityTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.home = self.root / "home"
        self.env = dict(
            os.environ,
            HOME=str(self.root),
            USERPROFILE=str(self.root),
            DSH_HOME=str(self.root / ".dsh"),
        )
        self.env.pop("CLOUDMEM_CLIENT", None)
        self.home_env = patch.dict(os.environ, {
            "HOME": str(self.root),
            "USERPROFILE": str(self.root),
            "DSH_HOME": str(self.root / ".dsh"),
        })
        self.home_env.start()
        self.addCleanup(self.home_env.stop)

    def cli(self, *args, input_text=None, env=None, fails=False):
        options = dict(self.env, **(env or {}))
        proc = subprocess.run(
            [sys.executable, "-m", "cloudmem", "--home", str(self.home), *args],
            env=options, capture_output=True, timeout=45,
            input=input_text.encode("utf-8") if input_text is not None else None,
        )
        if fails:
            self.assertNotEqual(proc.returncode, 0, proc.stderr)
            return proc.stderr.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def row(self, report, client_id):
        return next(item for item in report if item["id"] == client_id)

    def test_report_shape_and_real_activity_without_content(self):
        report = activity.report(self.home)
        self.assertEqual([item["id"] for item in report],
                         ["antigravity", "dsh", "claude", "cursor", "gemini", "codex"])
        for item in report:
            self.assertEqual(set(item) - {"detail"},
                             {"id", "name", "configured", "mode", "last_read", "last_write"})
            self.assertIn(item["mode"], {"hook", "tool", "skill"})
            self.assertIsNone(item["last_read"])
            self.assertIsNone(item["last_write"])
            self.assertFalse(item["configured"])

        self.assertTrue(activity.record_read(self.home, "dsh"))
        self.assertTrue(activity.record_write(self.home, "dsh"))
        report = activity.report(self.home)
        dsh = self.row(report, "dsh")
        self.assertIsNotNone(dsh["last_read"])
        self.assertIsNotNone(dsh["last_write"])
        for value in (dsh["last_read"], dsh["last_write"]):
            parsed = datetime.fromisoformat(value)
            self.assertIsNotNone(parsed.utcoffset())
        raw = (self.home / activity.ACTIVITY_FILE).read_text(encoding="utf-8")
        self.assertNotIn("secret-prompt-content", raw)

    def test_malformed_activity_is_fail_open_and_shared_mcp_is_separate(self):
        self.home.mkdir(parents=True)
        (self.home / activity.ACTIVITY_FILE).write_text("{broken", encoding="utf-8")
        report = activity.report(self.home)
        self.assertEqual(self.row(report, "claude")["last_read"], None)
        self.assertTrue(activity.record_write(self.home, "mcp"))
        report = activity.report(self.home)
        self.assertEqual(len(self.row(report, "claude")["last_write"] or ""), 0)
        mcp = self.row(report, "mcp")
        self.assertIsNone(mcp["configured"])
        self.assertIsNotNone(mcp["last_write"])
        for client_id in activity.CLIENT_IDS:
            self.assertIsNone(self.row(report, client_id)["last_write"])

        self.assertTrue(activity.record_capture(self.home, "codex", "saved", "saved_fallback",
                                                mark_stop=True, mark_write=True))
        self.assertFalse(activity.record_capture(self.home, "codex", "skipped", "arbitrary-prompt-text"))
        codex_row = self.row(activity.report(self.home), "codex")
        self.assertEqual(codex_row["detail"]["capture"]["saved"], 1)
        self.assertEqual(codex_row["detail"]["capture"]["last_reason"], "saved_fallback")
        self.assertNotIn("arbitrary-prompt-text", (self.home / activity.ACTIVITY_FILE).read_text(encoding="utf-8"))

        with patch.object(activity, "atomic_write", side_effect=PermissionError("denied")):
            self.assertFalse(activity.record_read(self.home, "dsh"))

    def test_configuration_status_reads_actual_client_configs(self):
        setup_local(self.home)
        for name in ("cursor", "gemini", "claude", "antigravity"):
            agent_plugin.configure_agent(
                self.root / agent_plugin.CLIENT_CONFIGS[name], self.home,
                writable=True, smart=True,
            )
        agent_plugin.configure_hooks(
            self.root / ".gemini/config/hooks.json", self.home)
        agent_plugin.configure_claude_hooks(
            self.root / ".claude/settings.json", self.home)
        report = activity.report(self.home)
        for client_id in ("antigravity", "claude", "cursor", "gemini"):
            self.assertTrue(self.row(report, client_id)["configured"], client_id)
        self.assertFalse(self.row(report, "codex")["configured"])
        self.assertFalse(self.row(report, "dsh")["configured"])

        skill = self.root / ".codex/skills/cloudmem/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_bytes(agent_plugin._skill_markdown(self.home.resolve(), writable=True, artifact_directory=None, cli_only=True, codex=True).encode())
        report = activity.report(self.home)
        self.assertTrue(self.row(report, "codex")["configured"])

        (self.root / ".cursor/mcp.json").write_text("{broken", encoding="utf-8")
        report = activity.report(self.home)
        self.assertIsNone(self.row(report, "cursor")["configured"])

    def test_hook_and_cli_paths_capture_named_clients(self):
        setup_local(self.home)
        self.cli("claude-hook", input_text=json.dumps({
            "prompt": "上次的网关决定是什么？", "cwd": str(self.root),
            "hook_event_name": "UserPromptSubmit",
        }))
        report = activity.report(self.home)
        self.assertIsNotNone(self.row(report, "claude")["last_read"])
        self.assertIsNone(self.row(report, "claude")["last_write"])

        self.cli("antigravity-hook", input_text=json.dumps({
            "hookEventName": "PreInvocation", "invocationNum": 0,
            "lastUserInput": "最终决定：Aurora 使用本地索引。", "cwd": str(self.root),
        }))
        report = activity.report(self.home)
        self.assertIsNotNone(self.row(report, "antigravity")["last_write"])
        self.assertIsNone(self.row(report, "antigravity")["last_read"])

        self.cli("remember", "Aurora 本地索引", "--topic", "Aurora", "--title", "决定",
                 env={"CLOUDMEM_CLIENT": "dsh"})
        report = activity.report(self.home)
        self.assertIsNotNone(self.row(report, "dsh")["last_write"])
        self.assertIsNone(self.row(report, "dsh")["last_read"])
        self.cli("recall", "Aurora", "--local", env={"CLOUDMEM_CLIENT": "dsh"})
        report = activity.report(self.home)
        self.assertIsNotNone(self.row(report, "dsh")["last_read"])
        # A plain CLI invocation is not silently attributed to any named client.
        before = self.row(activity.report(self.home), "codex")
        self.cli("remember", "另一条记录", "--topic", "Other", "--title", "Note")
        self.assertEqual(self.row(activity.report(self.home), "codex"), before)



class ClientManagementTests(unittest.TestCase):
    def test_setup_needs_preview_and_removes_only_matching_configuration(self):
        from cloudmem.dashboard import make_server, settings
        from cloudmem.onboarding import disconnect
        with TemporaryDirectory() as tmp, patch.dict(os.environ, HOME=tmp, USERPROFILE=tmp, DSH_HOME=str(Path(tmp)/".dsh")):
            root = Path(tmp)
            profile = root / ".dsh/profiles/web"
            profile.mkdir(parents=True)
            (profile / "cordis.yml").write_text("[]")
            with make_server(setup_local(root / "home")) as server:
                def action(op, **data):
                    return settings(server, dict(action=op, **data))
                for key in activity.CLIENT_IDS:
                    if key == "dsh" and not find_spec("yaml"):
                        continue
                    if key not in ("codex", "dsh") and not agent_plugin.mcp_available():
                        continue
                    with self.subTest(client=key):
                        for op in ("connect", "disconnect"):
                            data = dict(client=key, operation=op)
                            plan = action("client-plan", **data)
                            self.assertTrue(plan["paths"])
                            with self.assertRaises(ValueError):
                                action("client-apply", token="invalid", **data)
                            plan = action("client-plan", **data)
                            action("client-apply", token=plan["token"], **data)
                            rows = action("assistants")["clients"]
                            self.assertEqual(next(r["configured"] for r in rows if r["id"] == key), op == "connect")
                skill = root / ".codex/skills/cloudmem/SKILL.md"
                skill.write_text("user customizations")
                with self.assertRaises(ValueError):
                    disconnect(server.client.home, "codex")
                self.assertEqual(skill.read_text(), "user customizations")
                server.demo = True
                with self.assertRaises(ValueError):
                    action("client-plan", client="codex", operation="connect")


if __name__ == "__main__":
    unittest.main()
