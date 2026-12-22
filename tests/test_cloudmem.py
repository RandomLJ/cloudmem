import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote

from cloudmem.cli import initialize
from cloudmem.core import CloudMem
from cloudmem.mobile_auth import authorization_result, mobile_login, mobile_status
from cloudmem.storage import available_drives, load_drive


class StorageTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.config = {"directory": str(self.root / "remote")}

    def verify_two_clients(self, config):
        left, right = (self.root / folder for folder in ("left", "right"))
        for home in (left, right):
            initialize(home, config)
        writer, reader = CloudMem(left), CloudMem(right)
        original = self.root / "架构图.svg"
        original.write_text("<svg/>", encoding="utf-8")
        candidate = {"topic": "网关", "title": "架构决定", "summary": "网关保留鉴权和路由。",
                     "state": "confirmed", "files": [str(original)]}
        event_id = writer.queue(candidate)["id"]
        self.assertEqual(writer.queue(candidate)["status"], "duplicate")
        self.assertEqual(writer.status()["pending"], 1)
        self.assertEqual(reader.recall("网关"), [])
        self.assertEqual(reader.inspect_shared_store()["status"], "empty_or_missing")
        self.assertEqual(writer.sync()["published"], 1)
        local = reader.queue({"topic": "存储", "title": "待发布", "summary": "本地待发布草稿"})
        self.assertEqual(reader.inspect_shared_store(), {"status": "readable", "published_records": 1,
                                                        "available_to_pull": 1})
        self.assertEqual(reader.status()["pending"], 1)
        self.assertEqual(writer.inspect_shared_store()["published_records"], 1)
        self.assertEqual(reader.sync(pull_only=True)["pulled"], 1)
        self.assertEqual(reader.status()["pending"], 1)
        self.assertEqual(reader.inspect_shared_store()["available_to_pull"], 0)
        self.assertEqual(reader.sync()["published"], 1)
        self.assertEqual(writer.inspect_shared_store()["available_to_pull"], 1)
        self.assertEqual(writer.sync(pull_only=True)["pulled"], 1)
        self.assertEqual(writer.recall("待发布")[0]["id"], local["id"])
        self.assertEqual(reader.sync()["pulled"], 0)
        self.assertEqual(reader.recall("上次网关怎么定的", automatic=True)[0]["id"], event_id)
        self.assertEqual(reader.recall("你好", automatic=True), [])
        target = self.root / "download.svg"
        reader.open(event_id, original.name, target)
        self.assertEqual(target.read_bytes(), original.read_bytes())

    def test_directory_round_trip(self):
        self.verify_two_clients(self.config)
        initialize(self.root / "legacy", self.config)
        (self.root / "legacy" / "config.json").write_text(json.dumps(self.config), encoding="utf-8")
        self.assertEqual(CloudMem(self.root / "legacy").status()["records"], 0)
        self.assertIn("directory", available_drives())

    def test_paths_and_secret_text_are_rejected(self):
        drive = load_drive(self.config)
        with self.assertRaises(ValueError):
            drive.fetch("../wrong", self.root / "out")
        home = self.root / "local"
        initialize(home, self.config)
        with self.assertRaises(ValueError):
            CloudMem(home).queue({"topic": "方案", "title": "参考", "summary": "password is omitted, Token: fake-not-a-real-credential"})

    def test_mobile_login_wrapper_keeps_credentials_out(self):
        skill = self.root / "skill"
        script = skill / "scripts" / "cm_cloud_auth_api.py"
        script.parent.mkdir(parents=True)
        script.write_text(
            'import json, sys\n'
            'assert sys.argv[1:] == ["login", "--format", "json"]\n'
            'print(json.dumps({"code":"AUTH_REQUIRED","data":{"authPageUrl":"https://example.org/authorize","accessToken":"secret"}}))\n',
            encoding="utf-8",
        )
        self.assertEqual(mobile_login(skill), {"code": "AUTH_REQUIRED", "authorization_url": "https://example.org/authorize"})
        self.assertEqual(authorization_result({"data": {"authPageUrl": "http://example.org", "refreshToken": "secret"}}), {})

    def test_mobile_status_reports_local_presence_only(self):
        skill = self.root / "skill"
        script = skill / "scripts" / "cm_cloud_auth_api.py"
        script.parent.mkdir(parents=True)
        script.write_text(
            'import json, sys\n'
            'assert sys.argv[1:] == ["status", "--format", "json", "--profile", "test"]\n'
            'print(json.dumps({"status":"SUCCESS","data":{"authPageUrl":"https://example.com/","accessToken":"secret",'
            '"localCredentials":{"ticket":{"present":True,"creditToken":"secret"},'
            '"deviceIdentity":{"agentCode":"codex","namespace":"private"}}}}))\n',
            encoding="utf-8",
        )
        self.assertEqual(mobile_status(None), {"status": "component_not_installed", "local_only": True})
        self.assertEqual(mobile_status(skill, "test"), {"status": "checked", "local_only": True,
                                                       "local_ticket_present": True, "agent": "codex"})

    def test_webdav_round_trip_and_immutable_publish(self):
        files = {}
        folders = {"/wiki/"}
        class DavHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def respond(self, status, payload=b""):
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_MKCOL(self):
                path = unquote(self.path)
                if path in folders:
                    self.respond(405)
                else:
                    folders.add(path)
                    self.respond(201)

            def do_PUT(self):
                path = unquote(self.path)
                data = self.rfile.read(int(self.headers["Content-Length"]))
                if self.headers.get("If-None-Match") != "*":
                    self.respond(400)
                elif path in files:
                    self.respond(412)
                else:
                    files[path] = data
                    self.respond(201)

            def do_GET(self):
                path = unquote(self.path)
                self.respond(200, files[path]) if path in files else self.respond(404)

            def do_DELETE(self):
                path = unquote(self.path)
                if path in files:
                    del files[path]
                    self.respond(204)
                else:
                    self.respond(404)

            def do_PROPFIND(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                prefix = unquote(self.path)
                if prefix not in folders:
                    self.respond(404)
                    return
                members = [f"<d:response><d:href>{quote(path)}</d:href></d:response>"
                           for path in files if path.startswith(prefix)]
                self.respond(207, ('<d:multistatus xmlns:d="DAV:">' + "".join(members) + "</d:multistatus>").encode())
        with ThreadingHTTPServer(("127.0.0.1", 0), DavHandler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                config = {"provider": "webdav", "options": {"url": f"http://127.0.0.1:{server.server_port}/wiki/"}}
                self.verify_two_clients(config)
                drive = load_drive(config)
                source = self.root / "immutable"
                source.write_bytes(b"first")
                drive.publish("主题/immutable.md", source)
                drive.publish("主题/immutable.md", source)
                source.write_bytes(b"second")
                with self.assertRaises(OSError):
                    drive.publish("主题/immutable.md", source)
                self.assertEqual(files["/wiki/主题/immutable.md"], b"first")
                drive.remove("主题/immutable.md")
                drive.remove("主题/immutable.md")
                self.assertNotIn("/wiki/主题/immutable.md", files)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
