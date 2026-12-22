import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

from cloudmem import __version__
from cloudmem.agent_plugin import create_agent_plugin, mcp_entry
from cloudmem.cli import setup_local
from cloudmem.desktop_plugin import create_marketplace


class OpenAgentAndRecallTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.client = setup_local(self.home, self.root / "shared")

    def test_ascii_word_boundaries_prevent_substring_false_positives(self):
        self.client.queue({
            "topic": "Helios", "title": "灰度发布窗口",
            "summary": "周六 01:00 UTC 放量 8%，系统 v10。", "state": "confirmed",
        })
        self.assertEqual(self.client.recall("iOS"), [])
        self.assertEqual(self.client.recall("v1"), [])

        ios = self.client.queue({
            "topic": "Mobile", "title": "支持iOS端",
            "summary": "最低兼容 iOS 17，代号 CM-826。", "state": "confirmed",
        })["id"]
        self.assertEqual([r["id"] for r in self.client.recall("iOS")], [ios])
        self.assertEqual([r["id"] for r in self.client.recall("CM-826")], [ios])

    def test_multi_record_limit_preserves_conflicts_and_skips_shadowed_drafts(self):
        c1 = self.client.queue({
            "topic": "Helios", "title": "缓存策略",
            "summary": "Redis TTL 15 分钟。", "state": "confirmed",
        })["id"]
        self.client.queue({
            "topic": "Helios", "title": "缓存策略",
            "summary": "未确认的本地草稿。", "state": "draft",
        })
        w1 = self.client.queue({
            "topic": "Helios", "title": "发布窗口",
            "summary": "周五 10:00 UTC。", "state": "confirmed",
        })["id"]
        w2 = self.client.queue({
            "topic": "Helios", "title": "发布窗口",
            "summary": "周六 02:00 UTC。", "state": "confirmed",
        })["id"]
        g1 = self.client.queue({
            "topic": "Helios", "title": "网关协议",
            "summary": "gRPC over HTTP/2 端口 9443。", "state": "confirmed",
        })["id"]

        # Default programmatic limit=1 remains single (topic, title) group
        single = self.client.recall("Helios")
        self.assertEqual(len({(r["topic"], r["title"]) for r in single}), 1)

        # Explicit limit=3 returns all 3 distinct decisions + both conflicting heads on 发布窗口
        multi = self.client.recall("Helios", limit=3)
        returned_ids = {r["id"] for r in multi}
        self.assertEqual(returned_ids, {c1, w1, w2, g1})
        conflicts = [r for r in multi if r.get("conflict")]
        self.assertEqual({r["id"] for r in conflicts}, {w1, w2})
        self.assertTrue(all(r["conflict_count"] == 2 for r in conflicts))

    def test_list_records_and_cli_non_hanging_recall(self):
        self.client.queue({
            "topic": "Helios", "title": "值班排班",
            "summary": "双周轮值 On-Call，周一 10:00 交接。", "state": "confirmed",
        })
        self.client.queue({
            "topic": "Apollo", "title": "缓存策略",
            "summary": "Caffeine 30 分钟。", "state": "confirmed",
        })
        listed = self.client.list_records(topic="helios")
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["topics"], {"Apollo": 1, "Helios": 1})
        self.assertEqual(listed["results"][0]["title"], "值班排班")

        env = {**os.environ, "PYTHONUTF8": "1"}
        # Bare `cloudmem recall` with open idle stdin pipe must fail fast instead of hanging
        t0 = time.monotonic()
        proc = subprocess.Popen(
            [sys.executable, "-m", "cloudmem", "--home", str(self.home), "recall"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        )
        try:
            proc.wait(timeout=8)
            stderr = proc.stderr.read() if proc.stderr else b""
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream:
                    stream.close()
            if proc.poll() is None:
                proc.kill()
        self.assertNotEqual(proc.returncode, 0)
        self.assertLess(time.monotonic() - t0, 6.0)
        self.assertIn("cloudmem list", stderr.decode("utf-8", errors="replace"))

        # Piped stdin query still works immediately
        piped = subprocess.run(
            [sys.executable, "-m", "cloudmem", "--home", str(self.home), "recall"],
            input="值班排班".encode("utf-8"), capture_output=True, env=env, timeout=10, check=True,
        )
        self.assertEqual(json.loads(piped.stdout)["results"][0]["title"], "值班排班")

    def test_agent_plugin_and_desktop_version(self):
        artifacts = self.root / "artifacts"
        artifacts.mkdir()
        with self.assertRaises(ValueError):
            mcp_entry(self.home, writable=False, artifact_directory=artifacts)

        ro_dir = self.root / "plugin-ro"
        ro = create_agent_plugin(ro_dir, self.home)
        self.assertFalse(ro["writable"])
        manifest = json.loads((ro_dir / "plugin.json").read_bytes())
        self.assertEqual(manifest["version"].replace("-dev.", ".dev"), __version__)
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+(-dev\.\d+)?$")
        self.assertEqual(
            set(manifest),
            {"name", "displayName", "version", "description", "suggestedPrompts"},
        )
        ro_mcp = json.loads((ro_dir / "mcp_config.json").read_bytes())["mcpServers"]["cloudmem"]
        self.assertEqual(ro_mcp["args"][-1], "--read-only")
        skill_text = (ro_dir / "skills/cloudmem/SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_text.startswith("---\nname: cloudmem\n"))
        self.assertIn("read-only", skill_text)

        # Idempotent re-run succeeds; hand-edit is protected
        create_agent_plugin(ro_dir, self.home)
        (ro_dir / "plugin.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "已有不同"):
            create_agent_plugin(ro_dir, self.home)

        rw_dir = self.root / "plugin-rw"
        create_agent_plugin(rw_dir, self.home, writable=True, artifact_directory=artifacts)
        rw_mcp = json.loads((rw_dir / "mcp_config.json").read_bytes())["mcpServers"]["cloudmem"]
        self.assertNotIn("--read-only", rw_mcp["args"])
        self.assertIn(str(artifacts.resolve()), rw_mcp["args"])

        mkt = create_marketplace(self.root / "chatgpt", self.home)
        chatgpt_manifest = json.loads((Path(mkt["plugin"]) / "plugin.json").read_bytes())
        self.assertEqual(chatgpt_manifest["version"], manifest["version"])


@unittest.skipUnless(importlib.util.find_spec("mcp"), "desktop extra is not installed")
class OpenAgentPluginMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_generated_agent_plugin_mcp_multi_recall(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            client = setup_local(root / "home", root / "shared")
            for idx in range(3):
                client.queue({
                    "topic": "Helios", "title": f"决策{idx}",
                    "summary": f"第 {idx} 项已确认架构约定。", "state": "confirmed",
                })
            bundle = create_agent_plugin(root / "plugin", client.home)
            cfg = json.loads(Path(bundle["mcp_config"]).read_bytes())["mcpServers"]["cloudmem"]
            params = StdioServerParameters(command=cfg["command"], args=cfg["args"])
            async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                self.assertEqual(tools, {"recall", "read_record"})
                res = await session.call_tool("recall", {"query": "Helios", "limit": 3})
                self.assertFalse(res.isError, res.content)
                self.assertEqual(len(res.structuredContent["results"]), 3)


if __name__ == "__main__":
    unittest.main()
