"""Non-interactive setup with isolated client configuration and a real stdio probe."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cloudmem import agent_plugin, updates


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
