import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cloudmem.dsh_install import install_patch, uninstall_patch


@unittest.skipUnless(importlib.util.find_spec("yaml"), "DSH installation extra is not installed")
class DshInstallTests(unittest.TestCase):
    def test_registers_persists_and_updates_without_rewriting_existing_patch(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "profiles" / "web"
            profile.mkdir(parents=True)
            (profile / "cordis.yml").write_bytes(b"[]\n")
            target = profile / "cordis.patch.yml"
            original = b"# custom option\n- id: shell\n  config: {enabled: true}\n"
            target.write_bytes(original)
            entry = {"id": "cloudmem", "name": "file:///dsh-plugin.mjs", "config": {"home": "old"}}
            patch = [{"insert": [entry]}]

            install_patch(root, "web", patch)
            registered = target.read_bytes()
            self.assertTrue(registered.startswith(original))
            install_patch(root, "web", patch)
            self.assertEqual(target.read_bytes(), registered)

            entry["config"]["home"] = "new"
            install_patch(root, "web", patch)
            self.assertTrue(target.read_bytes().startswith(original))
            self.assertIn(b'"home": "new"', target.read_bytes())
            self.assertEqual(target.read_bytes().count(b'"id": "cloudmem"'), 1)

    def test_preserves_flow_sequence_and_explicit_document_end(self):
        import yaml

        with TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "profiles" / "web"
            profile.mkdir(parents=True)
            (profile / "cordis.yml").write_bytes(b"[]\n")
            target = profile / "cordis.patch.yml"
            entry = {"insert": [{"id": "cloudmem", "name": "file:///dsh-plugin.mjs"}]}
            for original in (b"[]\n", b"[{id: shell},]\n", b"---\n- id: shell\n...\n"):
                with self.subTest(original=original):
                    target.write_bytes(original)
                    install_patch(root, "web", [entry])
                    content = target.read_bytes()
                    self.assertEqual(yaml.safe_load(content)[-1], entry)
                    if b"shell" in original:
                        self.assertEqual(yaml.safe_load(content)[0], {"id": "shell"})

    def test_uninstall_removes_only_cloudmem_and_preserves_other_config(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "profiles" / "web"
            profile.mkdir(parents=True)
            (profile / "cordis.yml").write_bytes(b"[]\n")
            target = profile / "cordis.patch.yml"
            original = b"# custom option\n- id: shell\n  config: {enabled: true}\n"
            target.write_bytes(original)
            entry = {"id": "cloudmem", "name": "file:///dsh-plugin.mjs"}
            install_patch(root, "web", [{"insert": [entry]}])
            self.assertIn(b"cloudmem", target.read_bytes())
            self.assertEqual(uninstall_patch(root, "web")["status"], "removed")
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(uninstall_patch(root, "web")["status"], "not_installed")

    def test_uninstall_on_empty_patch_leaves_valid_empty_list(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            profile = root / "profiles" / "web"
            profile.mkdir(parents=True)
            (profile / "cordis.yml").write_bytes(b"[]\n")
            target = profile / "cordis.patch.yml"
            entry = {"id": "cloudmem", "name": "file:///dsh-plugin.mjs"}
            install_patch(root, "web", [{"insert": [entry]}])
            uninstall_patch(root, "web")
            self.assertEqual(target.read_bytes(), b"[]\n")
