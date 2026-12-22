import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from cloudmem.cli import initialize
from cloudmem.core import CloudMem
from cloudmem.desktop_plugin import create_marketplace


class DesktopTests(unittest.TestCase):
    def test_plugin_uses_the_selected_library_and_preserves_existing_configs(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            home = root / "profile"
            initialize(home, {"directory": str(root / "shared")})
            output = create_marketplace(root, home)
            plugin = Path(output["plugin"])
            config = json.loads((plugin / "mcp.json").read_bytes())["mcpServers"]["cloudmem"]
            self.assertEqual(config["type"], "stdio")
            self.assertEqual(config["args"], ["-m", "cloudmem", "--home", str(home.resolve()), "mcp"])
            index = json.loads((root / ".agents/plugins/marketplace.json").read_bytes())
            self.assertEqual((root / index["plugins"][0]["source"]["path"]).resolve(), plugin)
            create_marketplace(root, home)
            (plugin / "plugin.json").write_text("local edits", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "已有不同"):
                create_marketplace(root, home)


@unittest.skipUnless(importlib.util.find_spec("mcp"), "desktop extra is not installed")
class DesktopMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_between_independent_cloudmem_profiles(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            shared = {"directory": str(root / "shared")}
            desktop, dsh = root / "desktop", root / "dsh"
            initialize(desktop, shared)
            initialize(dsh, shared)
            other = CloudMem(dsh)
            decision = other.queue({"topic": "网关职责", "title": "路由", "summary": "网关负责鉴权与路由", "state": "confirmed"})
            other.sync()
            folder = root / "attachments"
            folder.mkdir()
            (folder / "notes.md").write_text("设计原文", encoding="utf-8")
            output = create_marketplace(root / "marketplace", desktop, folder)
            config = json.loads((Path(output["plugin"]) / "mcp.json").read_bytes())["mcpServers"]["cloudmem"]
            params = StdioServerParameters(command=config["command"], args=config["args"])

            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()

                    async def call(name, **arguments):
                        result = await session.call_tool(name, arguments)
                        self.assertFalse(result.isError, result.content)
                        return result.structuredContent

                    tools = {item.name: item for item in (await session.list_tools()).tools}
                    self.assertTrue(tools["recall"].annotations.readOnlyHint)
                    self.assertIn("read_record", tools)
                    saved = await call("remember", topic="存储", title="落盘", summary="存储使用本地索引", files=["notes.md"])
                    record = saved["id"]
                    marker = root / "shared" / "_changes" / f"{record}.json"
                    found = await call("recall", query="最新的网关职责", refresh=True)
                    self.assertEqual(found["results"][0]["id"], decision["id"])
                    self.assertFalse(marker.exists())
                    download = await call("download_attachment", record_id=record, filename="notes.md")
                    self.assertEqual(Path(download["downloaded"]).read_text(encoding="utf-8"), "设计原文")
                    outside = await session.call_tool("remember", {
                        "topic": "其他", "title": "测试", "summary": "超出范围", "files": ["../outside.txt"],
                    })
                    self.assertTrue(outside.isError)
                    await call("sync")
                    self.assertTrue(marker.exists())
                    other.sync()
                    self.assertIn("存储使用本地索引", other.open(record))
                    deleted = await call("forget", record_id=record)
                    self.assertEqual(deleted["status"], "queued")
                    self.assertEqual(deleted["sync"]["status"], "synced")
                    self.assertFalse(marker.exists())
            other.sync()
            self.assertEqual(other.recall("存储使用本地索引"), [])


if __name__ == "__main__":
    unittest.main()
