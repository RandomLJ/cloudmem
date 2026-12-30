"""Non-interactive setup with isolated client configuration and a real stdio probe."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cloudmem import agent_plugin, memory, updates


class Onboarding(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "new library"
        self.cursor = self.root / agent_plugin.CLIENT_CONFIGS["cursor"]
        self.gemini = self.root / agent_plugin.CLIENT_CONFIGS["gemini"]

    def cli(self, *args, fails=False):
        env = dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root))
        proc = subprocess.run([sys.executable, "-m", "cloudmem", "--home", self.home, *args],
                              env=env, capture_output=True, timeout=45)
        if fails:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn(b"Traceback", proc.stderr)
            return proc.stderr.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_codex_hook_opt_in_and_removal(self):
        root = self.root / "codex"
        path = root / "hooks.json"
        with patch.dict(os.environ, CODEX_HOME=str(root)):
            self.assertTrue(self.cli("codex-hooks")["preview"])
            self.assertFalse(path.exists())
            root.mkdir()
            original = {"hooks": {"UserPromptSubmit": [{"hooks": [{"command": "other"}]}]}}
            path.write_text(json.dumps(original), encoding="utf-8")
            self.assertEqual(self.cli("codex-hooks", "--yes")["status"], "install")
            self.assertEqual(self.cli("codex-hooks", "--yes")["status"], "unchanged")
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                agent_plugin.configure_codex_hooks(path, self.root / "other", preview=False)
            self.assertEqual(path.read_bytes(), before)
            self.cli("codex-hooks", "--remove", "--yes")
            self.assertEqual(json.loads(path.read_bytes()), original)
            self.cli("codex-hooks", "--yes")
            row = next(r for r in self.cli("activity") if r["id"] == "codex")
            self.assertTrue(row["configured"])
            self.assertEqual(row["mode"], "hook")
            self.assertIn(str(path), self.cli("disconnect", "codex", "--dry-run")["paths"])
            self.cli("disconnect", "codex")
            self.assertEqual(json.loads(path.read_bytes()), original)

    def test_preflight_does_not_create_files(self):
        self.assertEqual(self.cli("doctor")["status"], "uninitialized")
        plan = self.cli("agent-install", "cursor", "gemini", "--dry-run")
        self.assertEqual(set(plan["clients"]), {"cursor", "gemini"})
        self.assertTrue(all(v["preview"] and not v["writable"] for v in plan["clients"].values()))
        self.assertFalse(self.home.exists() or self.cursor.exists() or self.gemini.exists())

    def test_conflict_in_second_host_prevents_first_write(self):
        self.gemini.parent.mkdir(parents=True)
        custom = b'{"mcpServers":{"cloudmem":{"command":"private-config"}}}'
        self.gemini.write_bytes(custom)
        self.assertIn("gemini", self.cli("agent-install", "cursor", "gemini", fails=True))
        self.assertEqual(self.gemini.read_bytes(), custom)
        self.assertFalse(self.cursor.exists() or self.home.exists())
        report = self.cli("agent-status")
        self.assertEqual(report["clients"]["gemini"]["status"], "custom")
        self.assertNotIn("private-config", str(report))

    @unittest.skipUnless(agent_plugin.mcp_available(), "MCP extra not installed")
    def test_batch_registration_and_stdio(self):
        self.cli("agent-install", "cursor", "gemini")
        result = self.cli("agent-install", "cursor")
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(result["next_argv"][-3:], ["agent-status", "cursor", "--verify"])
        report = self.cli("agent-status", "cursor", "--verify")
        self.assertEqual(report["probe"]["tools"], ["read_record", "recall"])
        self.assertFalse(report["clients"]["cursor"]["writable"])
        self.cli("agent-uninstall", "cursor", "gemini")
        self.assertTrue(all(not json.loads(p.read_bytes())["mcpServers"] for p in (self.cursor, self.gemini)))
        self.assertTrue((self.home / "config.json").exists())

    def test_cli_skill_needs_no_mcp_or_user_configuration(self):
        output = self.root / "cloudmem"
        skill = self.cli("agent-plugin", "--out", output, "--cli-only")
        self.assertEqual([p.name for p in output.iterdir()], ["SKILL.md"])
        text = Path(skill["skill"]).read_text(encoding="utf-8")
        self.assertIn("--local", text)
        self.assertIn("read-only", text)
        self.assertIn(str(self.home), text)
        self.assertNotIn("MCP", text)
        self.assertFalse(self.home.exists())

    def test_upgrade_preview_and_environment_mismatch(self):
        info = dict(current="0.6.0", latest="0.7.0", supported=True, status="available", installation="virtualenv")
        with patch.object(updates, "_release", return_value=(info, "unused", "unused")), \
             patch("cloudmem.service.contact", return_value={"installation_id": "somewhere-else"}) as contact:
            plan = updates.upgrade(self.home, check=True)
            self.assertEqual(plan["next_argv"][-3:], ["update", "--to", "0.7.0"])
            contact.assert_not_called()
            with self.assertRaisesRegex(ValueError, "其他安装"):
                updates.upgrade(self.home, expected="0.7.0")
            self.assertEqual(contact.call_count, 1)
        self.assertFalse(self.home.exists())


class ConnectOnboarding(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "connect home"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = {
            **os.environ,
            "PYTHONIOENCODING": "utf-8",
            "HOME": str(self.root),
            "USERPROFILE": str(self.root),
            "LOCALAPPDATA": str(self.root / "AppData" / "Local"),
            "APPDATA": str(self.root / "AppData" / "Roaming"),
            "PROGRAMFILES": str(self.root / "ProgramFiles"),
            "ProgramFiles(x86)": str(self.root / "ProgramFiles"),
            "PATH": str(self.bin),
        }
        self.env.pop("DSH_HOME", None)
        self.env.pop("CLOUDMEM_HOME", None)

    def cli(self, *args, fails=False, input_text=None, home=None):
        proc = subprocess.run(
            [sys.executable, "-m", "cloudmem", "--home", str(home or self.home), *args],
            env=self.env, capture_output=True, timeout=45,
            input=(input_text.encode("utf-8") if input_text is not None else None),
        )
        if fails:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn(b"Traceback", proc.stderr)
            return proc.stderr.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def add_clients(self):
        config_dir = self.root / ".gemini" / "config"
        config_dir.mkdir(parents=True)
        mcp = config_dir / "mcp_config.json"
        mcp.write_text(json.dumps({"mcpServers": {"keep": {"command": "keep"}}}), encoding="utf-8")
        profile = self.root / ".dsh" / "profiles" / "web"
        profile.mkdir(parents=True)
        (profile / "cordis.yml").write_text("[]\n", encoding="utf-8")
        patch_file = profile / "cordis.patch.yml"
        patch_file.write_text("- id: keep\n  config: {enabled: true}\n", encoding="utf-8")
        return mcp, config_dir / "hooks.json", patch_file

    def test_connect_dry_run_discovers_and_writes_nothing(self):
        mcp, hooks, patch_file = self.add_clients()
        before_mcp = mcp.read_bytes()
        before_patch = patch_file.read_bytes()
        plan = self.cli("connect", "--dry-run")
        self.assertEqual(plan["status"], "preview")
        self.assertEqual(set(plan["clients"]), {"antigravity", "dsh"})
        self.assertTrue(plan["clients"]["antigravity"]["preview"])
        self.assertTrue(plan["clients"]["dsh"]["preview"])
        self.assertFalse(plan["ready"])
        self.assertFalse(self.home.exists())
        self.assertFalse(hooks.exists())
        self.assertEqual(mcp.read_bytes(), before_mcp)
        self.assertEqual(patch_file.read_bytes(), before_patch)
        self.assertIn("重启", "".join(plan["restart_instructions"]))
        self.assertIn("交接", plan["handoff"])
        self.assertTrue(plan["limitations"])

    def test_workspace_conflict_is_refused_before_writes(self):
        workspace = self.root / "project workspace"
        agents = workspace / ".agents"
        agents.mkdir(parents=True)
        hooks = agents / "hooks.json"
        hooks.write_text('{"cloudmem": {}}', encoding="utf-8")
        error = self.cli("connect", "--yes", "--client", "antigravity",
                         "--workspace", str(workspace), fails=True)
        self.assertIn("cloudmem", error)
        self.assertIn("antigravity", error)
        self.assertFalse((agents / "mcp_config.json").exists())
        self.assertFalse(self.home.exists())

    def test_workspace_antigravity_preview_and_install(self):
        workspace = self.root / "workspace"
        plan = self.cli("connect", "--dry-run", "--client", "antigravity",
                        "--workspace", str(workspace))
        self.assertEqual(plan["clients"]["antigravity"]["scope"], "workspace")
        self.assertFalse(workspace.exists())
        if not agent_plugin.mcp_available():
            self.skipTest("MCP extra not installed")
        result = self.cli("connect", "--yes", "--client", "antigravity",
                          "--workspace", str(workspace))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["clients"]["antigravity"]["status"], "configured")
        self.assertTrue((workspace / ".agents" / "mcp_config.json").is_file())
        self.assertTrue((workspace / ".agents" / "hooks.json").is_file())
        self.assertTrue((self.home / "config.json").is_file())
        self.assertFalse((self.root / ".gemini").exists())

    def test_directory_requires_consent_and_is_idempotent(self):
        shared = self.root / "shared"
        plan = self.cli("connect", "--dry-run", "--directory", str(shared))
        self.assertEqual(plan["autosync"]["status"], "install")
        self.assertFalse(self.home.exists())
        self.assertFalse(shared.exists())
        error = self.cli("connect", "--directory", str(shared), fails=True, input_text="")
        self.assertIn("授权", error)
        self.assertFalse(self.home.exists())
        self.assertFalse(shared.exists())
        result = self.cli("connect", "--yes", "--directory", str(shared))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["autosync"]["directory"], str(shared.resolve()))
        self.assertEqual(json.loads((self.home / "autosync.json").read_bytes()),
                         {"directory": str(shared.resolve())})
        config = json.loads((self.home / "config.json").read_bytes())
        self.assertEqual(config["provider"], "directory")
        self.assertEqual(config["options"]["root"], str(shared.resolve()))
        policy = memory.policy(self.home)
        self.assertEqual(policy, {"mode": "auto", "recall": True, "kinds": list(memory.KINDS)})
        again = self.cli("connect", "--yes", "--directory", str(shared))
        self.assertEqual(again["status"], "ready")
        self.assertEqual(again["autosync"]["status"], "unchanged")
        self.assertEqual(json.loads((self.home / "autosync.json").read_bytes()),
                         {"directory": str(shared.resolve())})

    def test_second_device_joins_existing_shared_directory(self):
        directory = self.root / "project-share"
        self.cli("connect", "--yes", "--directory", str(directory))
        from cloudmem.core import CloudMem
        first = CloudMem(self.home)
        memory.suggest(first, "progress", "MapleHall", "彩排", "彩排结束，下一步编写入场指引。", source="DSH")
        second = self.root / "second"
        self.cli("connect", "--yes", "--directory", str(directory), home=second)
        ctx = memory.turn(CloudMem(second), "接着上次的工作继续", "Antigravity", str(self.root / "MapleHall"))
        self.assertIn("编写入场指引", ctx["context"])

        reply = memory.suggest(CloudMem(second), "lesson", "MapleHall", "QA", "音频已校准", source="DSH")
        self.assertEqual(reply["autosync"]["published"], 1)
        first.sync(pull_only=True)
        self.assertTrue(first.recall("音频已校准"))
        deletion = memory.autosync_forget(first, first.forget(reply["id"]))
        self.assertEqual(deletion["autosync"]["published"], 1)
        receiver = CloudMem(second)
        receiver.sync(pull_only=True)
        self.assertFalse(receiver.recall("音频已校准"))

    def test_codex_upgrade_only_recognizes_our_own_skill(self):
        from cloudmem.activity import _configured

        path = self.root / ".codex/skills/cloudmem/SKILL.md"
        path.parent.mkdir(parents=True)
        def generated(home):
            skill = agent_plugin._skill_markdown(home, writable=True, artifact_directory=None, cli_only=True)
            return "".join(line for line in skill.splitlines(True)
                           if "On explicit request use" not in line).encode()

        legacy = generated(self.home).replace(b"\n", b"\r\n")
        for other in (generated(self.root / "other"), legacy + b"My rules", legacy.replace(b"writable", b"read-only")):
            path.write_bytes(other)
            self.cli("connect", "codex", "--yes", fails=True)
            self.assertEqual(path.read_bytes(), other)
        path.write_bytes(legacy)
        preview = self.cli("connect", "codex", "--dry-run")
        self.assertEqual(preview["clients"]["codex"]["action"], "upgrade")
        self.assertEqual(path.read_bytes(), legacy)
        self.assertFalse(self.home.exists())
        self.cli("connect", "codex", "--yes")
        self.assertIn(b"--client-id codex", path.read_bytes())
        crlf = path.read_bytes().replace(b"\n", b"\r\n")
        path.write_bytes(crlf)
        self.assertTrue(_configured(self.root, self.home, "codex"))
        result = self.cli("connect", "codex", "--yes")
        self.assertEqual(result["clients"]["codex"]["action"], "unchanged")
        self.assertEqual(path.read_bytes(), crlf)

        previous = agent_plugin._skill_markdown(
            self.home, writable=True, artifact_directory=None, cli_only=True,
            codex=True, continuation=False).encode()
        path.write_bytes(previous)
        self.assertTrue(_configured(self.root, self.home, "codex"))
        preview = self.cli("connect", "codex", "--dry-run")
        self.assertEqual(preview["clients"]["codex"]["action"], "upgrade")
        self.assertEqual(path.read_bytes(), previous)
        self.cli("connect", "codex", "--yes")
        self.assertIn('list --topic "<project>" --limit 5', path.read_text(encoding="utf-8"))
        self.assertIn("memory-suggest --kind progress", path.read_text(encoding="utf-8"))

        # Upgrading from the 1.2.0 skill (with continuation, without memory-suggest) also works cleanly.
        v120 = agent_plugin._skill_markdown(
            self.home, writable=True, artifact_directory=None, cli_only=True,
            codex=True, continuation=True, suggest=False).encode()
        path.write_bytes(v120)
        self.assertTrue(_configured(self.root, self.home, "codex"))
        self.assertEqual(self.cli("connect", "codex", "--dry-run")["clients"]["codex"]["action"], "upgrade")
        self.cli("connect", "codex", "--yes")
        self.assertIn("memory-suggest --kind progress", path.read_text(encoding="utf-8"))

    def test_preserves_custom_client_files_before_any_writes(self):
        for filename in (".cursor/rules/cloudmem.mdc", ".codex/skills/cloudmem/SKILL.md"):
            path = self.root / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"custom")
            self.assertIn("未覆盖", self.cli("connect", "--yes", fails=True))
            self.assertEqual(path.read_bytes(), b"custom")
            self.assertFalse(self.home.exists())
            self.assertFalse((self.root / ".cursor/mcp.json").exists())
            path.unlink()

    def test_global_cloudmem_prevents_shadowed_workspace_install(self):
        self.cli("connect", "antigravity", "--yes")
        project = self.root / "MapleHall"
        project.mkdir()
        other = self.root / "other"
        error = self.cli("connect", "antigravity", "--yes", "--workspace", str(project), home=other, fails=True)
        self.assertIn("全局", error)
        self.assertFalse(other.exists())

    def test_directory_refuses_nonempty_and_existing_library(self):
        shared = self.root / "occupied"
        shared.mkdir()
        (shared / "private.txt").write_text("private personal notes", encoding="utf-8")
        error = self.cli("connect", "--yes", "--directory", str(shared), fails=True)
        self.assertIn("共享目录", error)
        self.assertNotIn("private", error)
        self.assertNotIn("private.txt", error)
        self.assertFalse(self.home.exists())

        old_home = self.root / "old home"
        old_home.mkdir()
        (old_home / "config.json").write_text(
            json.dumps({"directory": str(self.root / "old shared")}), encoding="utf-8")
        new_shared = self.root / "new shared"
        error = self.cli("connect", "--yes", "--directory", str(new_shared),
                         fails=True, home=old_home)
        self.assertIn("资料库", error)
        self.assertFalse((old_home / "autosync.json").exists())
        self.assertFalse(new_shared.exists())

    def test_pause_and_resume_preserve_explicit_policy_and_autosync(self):
        self.home.mkdir(parents=True)
        old_policy = b'{"mode":"smart","recall":false,"kinds":["decision"]}\n'
        (self.home / "memory.json").write_bytes(old_policy)
        shared = self.root / "shared pause"
        result = self.cli("connect", "--yes", "--directory", str(shared))
        self.assertEqual(result["status"], "ready")
        self.assertEqual((self.home / "memory.json").read_bytes(), old_policy)
        self.assertEqual(result["library"]["policy"],
                         {"mode": "smart", "recall": False, "kinds": ["decision"]})
        paused = self.cli("pause")
        self.assertEqual(paused["status"], "paused")
        self.assertTrue(paused["changed"])
        self.assertEqual(memory.policy(self.home)["mode"], "manual")
        self.assertFalse((self.home / "autosync.json").exists())
        self.assertFalse(self.cli("pause")["changed"])
        resumed = self.cli("resume")
        self.assertEqual(resumed["status"], "resumed")
        self.assertTrue(resumed["changed"])
        self.assertEqual((self.home / "memory.json").read_bytes(), old_policy)
        self.assertEqual(json.loads((self.home / "autosync.json").read_bytes()),
                         {"directory": str(shared.resolve())})
        self.assertFalse(self.cli("resume")["changed"])
        preview = self.cli("pause", "--dry-run")
        self.assertEqual(preview["status"], "preview")
        self.assertTrue((self.home / "autosync.json").exists())

    @unittest.skipUnless(agent_plugin.mcp_available() and importlib.util.find_spec("yaml"),
                         "MCP and DSH extras not installed")
    def test_connect_both_clients_consent_ready_and_idempotent(self):
        mcp, hooks, patch_file = self.add_clients()
        result = self.cli("connect", input_text="y\n")
        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["ready"])
        self.assertTrue(result["authorized"])
        self.assertEqual(set(result["restart_clients"]), {"antigravity", "dsh"})
        self.assertEqual(result["verification"]["host_loaded"], "not_tested")
        antigravity = result["clients"]["antigravity"]
        self.assertEqual(antigravity["status"], "configured")
        self.assertTrue(antigravity["verified"])
        self.assertTrue(antigravity["writable"])
        self.assertTrue(antigravity["smart"])
        dsh = result["clients"]["dsh"]
        self.assertEqual(dsh["status"], "configured")
        self.assertTrue(dsh["verified"])
        self.assertEqual(dsh["profile"], "web")
        self.assertEqual(dsh["action"], "install")
        self.assertEqual(memory.policy(self.home),
                         {"mode": "auto", "recall": True, "kinds": list(memory.KINDS)})
        mcp_data = json.loads(mcp.read_bytes())
        self.assertIn("keep", mcp_data["mcpServers"])
        entry = mcp_data["mcpServers"]["cloudmem"]
        self.assertIn("--smart", entry["args"])
        self.assertNotIn("--read-only", entry["args"])
        self.assertIn(str(self.home.resolve()), entry["args"])
        hooks_data = json.loads(hooks.read_bytes())
        self.assertIn("cloudmem", hooks_data)
        patch_text = patch_file.read_text(encoding="utf-8")
        self.assertIn("id: keep", patch_text)
        self.assertIn("cloudmem", patch_text)
        before_mcp, before_hooks = mcp.read_bytes(), hooks.read_bytes()
        before_patch = patch_file.read_bytes()
        again = self.cli("connect", "--yes")
        self.assertEqual(again["status"], "ready")
        self.assertEqual(again["clients"]["antigravity"]["action"], "unchanged")
        self.assertEqual(again["clients"]["dsh"]["action"], "unchanged")
        self.assertEqual(mcp.read_bytes(), before_mcp)
        self.assertEqual(hooks.read_bytes(), before_hooks)
        self.assertEqual(patch_file.read_bytes(), before_patch)
        self.assertEqual(result["verification"]["read_write"], "verified")
        self.assertIn("记忆读写验证通过", result["summary_card"])

    @unittest.skipUnless(agent_plugin.mcp_available(), "MCP extra not installed")
    def test_upgrade_local_library_to_shared_and_extra_clients(self):
        from cloudmem.core import CloudMem

        # 1. Start purely local with Claude, Cursor, and Codex present
        (self.root / ".claude").mkdir()
        (self.root / ".cursor").mkdir()
        (self.root / ".codex").mkdir()
        first = self.cli("connect", "--yes")
        self.assertEqual(first["status"], "ready")
        self.assertEqual(set(first["clients"]), {"claude", "cursor", "codex"})
        self.assertEqual(first["verification"]["read_write"], "verified")
        self.assertIn("Claude Code 已配置", first["summary_card"])
        self.assertIn("Cursor 已配置", first["summary_card"])
        self.assertIn("Codex 已配置", first["summary_card"])

        again = self.cli("connect", "--yes")
        self.assertTrue(all(info["action"] == "unchanged" for info in again["clients"].values()))

        # 2. Accumulate local memories (plus one local-only internal project)
        client_a = CloudMem(self.home)
        memory.suggest(client_a, "progress", "OAS", "方案", "已完成整体方案设计，等待下游确认。", source="Claude Code")
        memory.turn(client_a, "这个项目是内部项目，不要同步到其他设备。", "Claude Code", str(self.root / "SecretProj"))
        memory.suggest(client_a, "progress", "SecretProj", "内部", "绝不同步的内部记录。", source="Claude Code")

        # 3. Later bind a cloud-drive shared folder: promotes OAS, keeps SecretProj strictly local!
        cloud_dir = self.root / "cloud-drive"
        upgraded = self.cli("connect", "--yes", "--directory", str(cloud_dir))
        self.assertEqual(upgraded["status"], "ready")
        self.assertEqual(upgraded["autosync"]["status"], "upgrade")

        # 4. Second device (isolated user profile) connects to the same cloud-drive folder
        device_b_root = self.root / "device-b-user"
        device_b_root.mkdir()
        second_home = device_b_root / ".cloudmem"
        env_b = {**self.env, "HOME": str(device_b_root), "USERPROFILE": str(device_b_root)}
        proc = subprocess.run(
            [sys.executable, "-m", "cloudmem", "--home", str(second_home),
             "connect", "--yes", "--directory", str(cloud_dir)],
            env=env_b, capture_output=True, timeout=45,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        client_b = CloudMem(second_home)
        ctx = memory.turn(client_b, "继续今天 OAS 项目组的工作。", "DSH", "")["context"]
        self.assertIn("已完成整体方案设计", ctx)
        self.assertEqual(client_b.recall("SecretProj"), [])
