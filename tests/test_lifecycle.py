import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cloudmem import __version__, index, updates
from cloudmem.cli import setup_local
from cloudmem.service import publish_state, runtime


class Lifecycle(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.home = self.root / "test space"

    def test_background_reopen_status_stop_and_stale_state(self):
        def ui(*args):
            cmd = [sys.executable, "-m", "cloudmem", "--home", str(self.home), "ui", *args]
            return json.loads(subprocess.check_output(cmd, timeout=30))

        path = runtime(self.home)
        path.write_text("invalid")
        self.addCleanup(path.with_suffix(".lock").unlink, missing_ok=True)
        self.addCleanup(path.unlink, missing_ok=True)
        self.assertEqual(ui("--status"), {"status": "stopped"})
        self.assertFalse(self.home.exists())
        try:
            first = ui("--no-browser")
            self.assertEqual(ui("--no-browser"), first)
            status = ui("--status")
            self.assertEqual(status["pid"], first["pid"])
            self.assertNotIn("url", status)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o077, 0)
            setup_local(self.home).queue(dict(topic="a", title="b", summary="saved"))
        finally:
            self.assertEqual(ui("--stop")["status"], "stopped")
        self.assertFalse(path.exists())
        self.assertEqual(ui("--stop")["status"], "stopped")
        self.assertEqual(setup_local(self.home).status()["pending"], 1)

    def test_stale_version_worker_is_replaced_automatically(self):
        def ui(*args):
            cmd = [sys.executable, "-m", "cloudmem", "--home", str(self.home), "ui", *args]
            return json.loads(subprocess.check_output(cmd, timeout=30))

        path = runtime(self.home)
        self.addCleanup(path.with_suffix(".lock").unlink, missing_ok=True)
        self.addCleanup(path.unlink, missing_ok=True)
        script = (
            "import sys, cloudmem, cloudmem.dashboard as d, cloudmem.cli as c\n"
            "cloudmem.__version__ = d.__version__ = '0.7.0.dev1'\n"
            "sys.argv = ['cloudmem', '--home', sys.argv[1], 'ui', '--worker', '--port', '0']\n"
            "c.main()\n"
        )
        old_worker = subprocess.Popen(
            [sys.executable, "-B", "-c", script, str(self.home)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            status = None
            for _ in range(200):
                current = ui("--status")
                if current.get("status") == "running":
                    status = current
                    break
                time.sleep(0.05)
            self.assertIsNotNone(status)
            self.assertEqual(status["version"], "0.7.0.dev1")
            # --status inspects without restarting the worker.
            self.assertEqual(ui("--status")["pid"], status["pid"])

            restarted = ui("--no-browser")
            self.assertEqual(restarted["version"], __version__)
            self.assertNotEqual(restarted["pid"], status["pid"])
            self.assertEqual(old_worker.wait(timeout=10), 0)
            # Subsequent launches with matching version reuse the new worker directly.
            self.assertEqual(ui("--no-browser"), restarted)
        finally:
            if old_worker.poll() is None:
                old_worker.kill()
                old_worker.wait(timeout=5)
            ui("--stop")

    def test_busy_session_file_is_retried(self):
        with patch("cloudmem.service.atomic_write", side_effect=[PermissionError(), None]) as write:
            publish_state(self.root / "session", type("Service", (), {"server_port": 8765, "key": "test"}))
            self.assertEqual(write.call_count, 2)

    def test_transaction_rolls_back_and_future_versions_are_refused(self):
        client = setup_local(self.home)
        client.queue(dict(topic="a", title="b", summary="original"))

        def fail(db):
            db.execute("DELETE FROM notes")
            raise ValueError("injected failure")

        with patch.object(index, "MIGRATIONS", (*index.MIGRATIONS, fail)):
            with self.assertRaisesRegex(ValueError, "injected"):
                setup_local(self.home)
        self.assertEqual(client.status()["pending"], 1)
        self.assertEqual(len(list((self.home / "backups").iterdir())), 1)
        with sqlite3.connect(client.db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], len(index.MIGRATIONS))
            db.execute("PRAGMA user_version=100")
        db.close()
        with self.assertRaisesRegex(ValueError, "索引版本"):
            setup_local(self.home)
        self.assertEqual(client.status()["pending"], 1)

    def test_only_release_assets_and_expected_version(self):
        release = {"tag_name": "v2.10.3", "assets": [
            {"name": "cloudmem-2.10.3-py3-none-any.whl", "digest": "sha256:" + "0" * 64,
             "browser_download_url": "https://example.org/ignored"}]}
        with patch.object(updates, "_fetch", return_value=json.dumps(release).encode()) as fetch:
            info, url, _ = updates._release()
            self.assertEqual(info["status"], "available")
            self.assertEqual(url, "https://github.com/RandomLJ/cloudmem/releases/download/v2.10.3/cloudmem-2.10.3-py3-none-any.whl")
            with self.assertRaisesRegex(ValueError, "变更"):
                updates.upgrade(self.home, expected="2.10.2")
            for tag in ("v1.0.0/other", "v1.0.0-rc.1", "v1.0.0"):
                fetch.return_value = json.dumps({**release, "tag_name": tag}).encode()
                with self.assertRaises(ValueError):
                    updates.upgrade(self.home, check=True)
        self.assertFalse(self.home.exists())

    def test_bad_hash_and_archive_rejected(self):
        for path in ("../outside", "cloudmem/../outside", "cloudmem/bad:name", "other/module.py"):
            data = BytesIO()
            with ZipFile(data, "w") as archive:
                archive.writestr(path, b"bad")
            payload = data.getvalue()
            with self.assertRaisesRegex(ValueError, "校验"):
                updates._stage(self.root, "1.0.0", payload, "")
            with self.assertRaisesRegex(ValueError, "路径"):
                updates._stage(self.root, "1.0.0", payload, hashlib.sha256(payload).hexdigest())

    def test_real_wheel_swap_and_failed_health_check(self):
        client = setup_local(self.home)
        client.queue(dict(topic="a", title="b", summary="original"))
        root = self.root / "site-packages"
        (root / "cloudmem").mkdir(parents=True)
        (root / "cloudmem/old").touch()
        metadata = root / f"cloudmem-{__version__}.dist-info"
        metadata.mkdir()
        (metadata / "RECORD").write_text("../bin/cloudmem,,\n")
        version = "9.9.9"
        data = BytesIO()
        package = Path(updates.__file__).parent
        with ZipFile(data, "w") as archive:
            for path in package.rglob("*"):
                if path.is_file() and path.suffix in (".py", ".mjs", ".css", ".html", ".js") and path.name != "_version.py":
                    archive.write(path, path.relative_to(package.parent))
            archive.writestr("cloudmem/_version.py", f'__version__ = "{version}"')
            archive.writestr(f"cloudmem-{version}.dist-info/RECORD", "")
        payload = data.getvalue()
        args = self.home, version, payload, hashlib.sha256(payload).hexdigest()
        with patch.object(updates, "ROOT", root), patch.object(sys, "prefix", str(self.root)):
            with patch.object(updates, "_probe", side_effect=[None, ValueError("health")]):
                with self.assertRaisesRegex(ValueError, "health"):
                    updates._install(*args)
            self.assertTrue((root / "cloudmem/old").is_file())
            self.assertTrue(metadata.is_dir())
            saved = Path(updates._install(*args))
            self.assertTrue((saved / "index.db").is_file())
            self.assertFalse((root / "cloudmem/old").exists())
            self.assertIn("../bin/cloudmem", (root / f"cloudmem-{version}.dist-info/RECORD").read_text())
        self.assertEqual(client.status()["pending"], 1)
