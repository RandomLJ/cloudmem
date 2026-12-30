import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from cloudmem import memory
from cloudmem.cli import setup_local
from cloudmem.dashboard import ASSETS, PAUSE_STATE, WEB, _storage_status, make_server, settings, snapshot


class DashboardUXTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.client = setup_local(self.root / "home")
        self.home = self.client.home

    def test_snapshot_reports_local_and_autosync_directory_truthfully(self):
        base = snapshot(self.client)
        self.assertFalse(base["paused"])
        self.assertTrue(base["storage"]["local_only"])
        self.assertEqual(base["storage"]["autosync"]["status"], "none")
        self.assertEqual(base["candidates"], [])

        demo_snap = snapshot(self.client, demo=True)
        self.assertTrue(demo_snap["storage"]["demo"])
        self.assertTrue(demo_snap["storage"]["local_only"])
        self.assertEqual(demo_snap["storage"]["autosync"]["status"], "none")

        sync_dir = self.root / "AutoSync"
        sync_dir.mkdir()
        (self.home / "autosync.json").write_text(
            json.dumps({"directory": str(sync_dir.resolve())}), encoding="utf-8"
        )
        configured = snapshot(self.client)["storage"]
        self.assertFalse(configured["local_only"])
        self.assertEqual(configured["autosync"]["status"], "configured")
        self.assertEqual(configured["autosync"]["directory"], str(sync_dir.resolve()))
        self.assertTrue(configured["autosync"]["exists"])

        missing_dir = self.root / "MissingSync"
        (self.home / "autosync.json").write_text(
            json.dumps({"directory": str(missing_dir.resolve())}), encoding="utf-8"
        )
        missing = snapshot(self.client)["storage"]
        self.assertEqual(missing["autosync"]["status"], "missing")
        self.assertFalse(missing["autosync"]["exists"])

        for bad in ("{", "[]", json.dumps({"directory": "relative/path"}), json.dumps({"directory": ""})):
            (self.home / "autosync.json").write_text(bad, encoding="utf-8")
            invalid = snapshot(self.client)["storage"]
            self.assertEqual(invalid["autosync"]["status"], "invalid")
            self.assertIsNone(invalid["autosync"]["directory"])

    def test_manual_shared_storage_and_webdav_redact_credentials(self):
        shared_home = self.root / "shared-home"
        shared_dir = self.root / "shared-store"
        shared_dir.mkdir()
        shared_client = setup_local(shared_home, shared_dir)
        storage = snapshot(shared_client)["storage"]
        self.assertFalse(storage["local_only"])
        self.assertEqual(storage["autosync"]["status"], "none")
        self.assertEqual(storage["shared_target"], str(shared_dir.resolve()))
        self.assertTrue(storage["manual_differs"])

        (shared_home / "autosync.json").write_text(
            json.dumps({"directory": str(shared_dir.resolve())}), encoding="utf-8"
        )
        same = snapshot(shared_client)["storage"]
        self.assertEqual(same["autosync"]["status"], "configured")
        self.assertFalse(same["manual_differs"])

        dav_home = self.root / "dav-home"
        # Exercise display sanitization without asking the provider to accept an unsafe URL.
        dav_storage = _storage_status(dav_home, config={"provider": "webdav", "options": {
            "url": "https://user:secret@dav.example.com:8443/cloudmem/?token=1"
        }})
        self.assertEqual(dav_storage["provider"], "webdav")
        self.assertEqual(dav_storage["shared_target"], "https://dav.example.com:8443/cloudmem/")
        self.assertNotIn("secret", dav_storage["shared_target"])
        self.assertNotIn("token", dav_storage["shared_target"])

    def test_privacy_pause_and_resume_preserve_default_and_custom_policy(self):
        with make_server(self.client) as server:
            # 1. Default library without memory.json: pause then resume restores engine default without stray file.
            default_before = memory.policy(self.home)
            self.assertFalse(settings(server, {"action": "settings"})["memory"]["paused"])
            paused = settings(server, {"action": "memory-pause", "paused": True})
            self.assertTrue(paused["memory"]["paused"])
            self.assertEqual(memory.policy(self.home)["mode"], "manual")
            self.assertFalse(memory.policy(self.home)["recall"])
            self.assertTrue((self.home / PAUSE_STATE).is_file())
            resumed = settings(server, {"action": "memory-pause", "paused": False})
            self.assertFalse(resumed["memory"]["paused"])
            self.assertFalse((self.home / "memory.json").exists())
            self.assertFalse((self.home / PAUSE_STATE).exists())
            self.assertEqual(memory.policy(self.home), default_before)

            # 2. Custom legacy policy is preserved across pause -> repeated pause -> resume.
            custom = memory.set_policy(self.home, "smart", False, ["decision", "lesson"])
            settings(server, {"action": "memory-pause", "paused": True})
            settings(server, {"action": "memory-pause", "paused": True})
            self.assertEqual(memory.policy(self.home)["mode"], "manual")
            settings(server, {"action": "memory-pause", "paused": False})
            self.assertEqual(memory.policy(self.home), custom)

            # 3. Pre-existing manual policy without backup resumes to auto + recall while keeping chosen kinds.
            memory.set_policy(self.home, "manual", False, ["decision", "preference"])
            settings(server, {"action": "memory-pause", "paused": False})
            self.assertEqual(
                memory.policy(self.home),
                {"mode": "auto", "recall": True, "kinds": ["decision", "preference"]},
            )

            # 4. Pre-existing manual policy with empty kinds resumes to auto + all kinds.
            memory.set_policy(self.home, "manual", False, [])
            settings(server, {"action": "memory-pause", "paused": False})
            self.assertEqual(
                memory.policy(self.home),
                {"mode": "auto", "recall": True, "kinds": list(memory.KINDS)},
            )

            # 5. Validation and demo mode guards.
            with self.assertRaises(ValueError):
                settings(server, {"action": "memory-pause", "paused": "yes"})
            server.demo = True
            with self.assertRaises(ValueError):
                settings(server, {"action": "memory-pause", "paused": True})

    def test_http_api_memory_pause_and_web_assets_contract(self):
        with make_server(self.client) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                def post(payload):
                    conn = HTTPConnection(server.authority, timeout=5)
                    try:
                        conn.request(
                            "POST",
                            "/api",
                            json.dumps(payload),
                            {
                                "Content-Type": "application/json",
                                "Origin": "http://" + server.authority,
                                "X-CloudMem": server.key,
                            },
                        )
                        response = conn.getresponse()
                        return response.status, json.loads(response.read())
                    finally:
                        conn.close()

                status, data = post({"action": "memory-pause", "paused": True})
                self.assertEqual(status, 200)
                self.assertTrue(data["memory"]["paused"])
                status, listed = post({"action": "list"})
                self.assertEqual(status, 200)
                self.assertTrue(listed["paused"])
                status, resumed = post({"action": "memory-pause", "paused": False})
                self.assertEqual(status, 200)
                self.assertFalse(resumed["memory"]["paused"])

                def get_asset(route):
                    conn = HTTPConnection(server.authority, timeout=5)
                    try:
                        conn.request("GET", route, headers={"Host": server.authority})
                        response = conn.getresponse()
                        return response.status, response.read()
                    finally:
                        conn.close()

                for route in ("/", "/i18n.js", "/app.js", "/assistants.js", "/assistants.css", "/style.css"):
                    code, body = get_asset(route)
                    self.assertEqual(code, 200, route)
                    self.assertTrue(body)

                # Background workers serve their startup asset snapshot instead of mixed on-disk edits.
                server.assets = {"/i18n.js": (b"window.tr = (z, e) => z;\n", "text/javascript; charset=utf-8")}
                code, body = get_asset("/i18n.js")
                self.assertEqual(code, 200)
                self.assertEqual(body, b"window.tr = (z, e) => z;\n")
            finally:
                server.shutdown()

        for filename, _ in ASSETS.values():
            self.assertTrue((WEB / filename).is_file())
        html = (WEB / "index.html").read_text(encoding="utf-8")
        js = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="review" hidden', html)
        self.assertIn('id="memory-pause"', html)
        self.assertNotIn("memory-modes", html)
        self.assertNotIn("memory-recall", html)
        self.assertNotIn("memory-kinds", html)
        self.assertIn("cloudmem connect", js)
        assistants_js = (WEB / "assistants.js").read_text(encoding="utf-8")
        self.assertIn("captureReasonLabel", assistants_js)
        self.assertIn("codex_capture_stats", assistants_js)


if __name__ == "__main__":
    unittest.main()
