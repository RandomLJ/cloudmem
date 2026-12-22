import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from cloudmem import mobile_release


class MobileReleaseTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.entry = "scripts/cm_cloud_auth_api.py"
        self.payload = b'print("test stub")\n'
        self.expected = sha256(f"{self.entry}:{sha256(self.payload).hexdigest()}\n".encode()).hexdigest()

    def fixture(self, target):
        with ZipFile(target, "w") as bundle:
            bundle.writestr("vendor/" + self.entry, self.payload)
            bundle.writestr("vendor/_meta.json", "{}")

    def test_download_once_and_validate_offline_cache(self):
        with patch.object(mobile_release, "FINGERPRINT", self.expected), patch.object(
            mobile_release, "download_package", side_effect=self.fixture
        ) as download:
            self.assertIsNone(mobile_release.cached_mobile_release(self.home))
            download.assert_not_called()
            root = mobile_release.ensure_mobile_release(self.home)
            self.assertEqual(mobile_release.cached_mobile_release(self.home), root)
            self.assertEqual((root / self.entry).read_bytes(), self.payload)
            self.assertFalse((root / "_meta.json").exists())
            self.assertEqual(mobile_release.ensure_mobile_release(self.home), root)
            self.assertEqual(download.call_count, 1)
            (root / self.entry).write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "指纹不匹配"):
                mobile_release.ensure_mobile_release(self.home)

    def test_wrong_release_is_not_installed(self):
        with patch.object(mobile_release, "download_package", side_effect=self.fixture):
            with self.assertRaisesRegex(ValueError, "指纹不匹配"):
                mobile_release.ensure_mobile_release(self.home)
        self.assertFalse((self.home / "providers" / "mobile" / mobile_release.RELEASE).exists())

    def test_reject_archive_traversal(self):
        archive = self.home / "bad.zip"
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("../outside.py", "test")
        with self.assertRaisesRegex(ValueError, "不安全"):
            mobile_release.unpack_package(archive, self.home / "extracted")
        self.assertFalse((self.home / "outside.py").exists())


if __name__ == "__main__":
    unittest.main()
