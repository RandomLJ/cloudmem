"""Focused offline tests for the CloudMem 1.0.0 installer."""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def load_installer():
    path = ROOT / "install.py"
    name = "cloudmem_installer_under_test"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


installer = load_installer()


class FakeResponse:
    def __init__(self, data, status=200, headers=None):
        self.stream = io.BytesIO(data)
        self.status = status
        self.headers = headers or {}

    def read(self, size=-1):
        return self.stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.stream.close()
        return False


def make_wheel(folder, version="1.0.0", filename=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = filename or f"cloudmem-{version}-py3-none-any.whl"
    path = folder / name
    dist_info = f"cloudmem-{version}.dist-info"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            f"{dist_info}/METADATA",
            f"Metadata-Version: 2.1\nName: cloudmem\nVersion: {version}\n",
        )
        archive.writestr(
            f"{dist_info}/WHEEL",
            "Wheel-Version: 1.0\nGenerator: cloudmem-tests\n"
            "Root-Is-Purelib: true\nTag: py3-none-any\n",
        )
        archive.writestr("cloudmem/__init__.py", f'__version__ = "{version}"\n')
    return path


def release_payload(**overrides):
    digest = "sha256:" + ("ab" * 32)
    asset = {
        "name": installer.WHEEL_NAME,
        "browser_download_url": installer.DOWNLOAD_URL,
        "digest": digest,
    }
    payload = {
        "tag_name": installer.TAG,
        "draft": False,
        "prerelease": False,
        "assets": [asset],
    }
    payload.update(overrides)
    return payload


class InstallerConstantsTests(unittest.TestCase):
    def test_release_is_pinned_to_exact_github_asset(self):
        self.assertEqual(installer.VERSION, "1.0.0")
        self.assertEqual(installer.REPO, "RandomLJ/cloudmem")
        self.assertEqual(installer.TAG, "v1.0.0")
        self.assertEqual(installer.WHEEL_NAME, "cloudmem-1.0.0-py3-none-any.whl")
        self.assertEqual(
            installer.RELEASE_API_URL,
            "https://api.github.com/repos/RandomLJ/cloudmem/releases/tags/v1.0.0",
        )
        self.assertEqual(
            installer.DOWNLOAD_URL,
            "https://github.com/RandomLJ/cloudmem/releases/download/v1.0.0/"
            "cloudmem-1.0.0-py3-none-any.whl",
        )
        self.assertEqual(installer.DEFAULT_EXTRAS, ("mcp", "dsh"))

    def test_installer_source_compiles_and_avoids_remote_code_patterns(self):
        source = (ROOT / "install.py").read_text(encoding="utf-8")
        compile(source, "install.py", "exec")
        self.assertNotIn("shell=True", source)
        self.assertNotIn("--yes", source)


class ReleaseMetadataTests(unittest.TestCase):
    def test_parses_exact_wheel_digest_and_download_url(self):
        payload = release_payload()
        url, digest = installer.parse_release_asset(payload)
        self.assertEqual(url, installer.DOWNLOAD_URL)
        self.assertEqual(digest, "ab" * 32)

    def test_rejects_missing_or_malformed_digest(self):
        for value in (None, "", "md5:" + "0" * 32, "sha256:xyz"):
            with self.subTest(digest=value):
                payload = release_payload()
                payload["assets"][0]["digest"] = value
                with self.assertRaisesRegex(installer.InstallerError, "digest"):
                    installer.parse_release_asset(payload)

    def test_rejects_wrong_tag_missing_asset_and_wrong_url(self):
        cases = [
            (release_payload(tag_name="v0.9.0"), "tag"),
            (release_payload(assets=[]), "asset"),
            (release_payload(draft=True), "draft"),
        ]
        wrong_name = release_payload()
        wrong_name["assets"][0]["name"] = "cloudmem-1.0.0-py3-none-any.whl.exe"
        cases.append((wrong_name, "asset"))
        wrong_url = release_payload()
        wrong_url["assets"][0]["browser_download_url"] = "http://example.test/wheel.whl"
        cases.append((wrong_url, "URL"))
        missing_url = release_payload()
        missing_url["assets"][0].pop("browser_download_url")
        cases.append((missing_url, "download URL"))
        for payload, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(installer.InstallerError, message):
                    installer.parse_release_asset(payload)

    def test_accepts_https_asset_url_from_release_metadata(self):
        payload = release_payload()
        payload["assets"][0]["browser_download_url"] = "https://mirror.example.test/cloudmem.whl"
        url, _ = installer.parse_release_asset(payload)
        self.assertEqual(url, "https://mirror.example.test/cloudmem.whl")

    def test_fetch_uses_github_release_api_endpoint(self):
        requests = []
        payload = release_payload()

        def fake_urlopen(request, timeout=None):
            requests.append((request, timeout))
            return FakeResponse(json.dumps(payload).encode("utf-8"))

        with mock.patch.object(installer.urllib.request, "urlopen", side_effect=fake_urlopen):
            url, digest = installer.fetch_release_asset()
        self.assertEqual(url, installer.DOWNLOAD_URL)
        self.assertEqual(digest, "ab" * 32)
        request, timeout = requests[0]
        self.assertEqual(request.full_url, installer.RELEASE_API_URL)
        self.assertEqual(timeout, installer.HTTP_TIMEOUT)
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertIn("accept", headers)
        self.assertIn("user-agent", headers)

    def test_download_streams_wheel_and_rejects_mismatch(self):
        data = b"pretend wheel payload for digest verification"
        digest = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            requests = []

            def fake_urlopen(request, timeout=None):
                requests.append(request.full_url)
                return FakeResponse(data, headers={"Content-Length": str(len(data))})

            with mock.patch.object(installer.urllib.request, "urlopen", side_effect=fake_urlopen):
                path, actual = installer.download_wheel(installer.DOWNLOAD_URL, digest, folder)
            self.assertEqual(requests, [installer.DOWNLOAD_URL])
            self.assertEqual(path.name, installer.WHEEL_NAME)
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(actual, digest)

        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(
                installer.urllib.request,
                "urlopen",
                return_value=FakeResponse(data, headers={"Content-Length": str(len(data))}),
            ):
                with self.assertRaisesRegex(installer.InstallerError, "SHA-256 mismatch"):
                    installer.download_wheel(installer.DOWNLOAD_URL, "0" * 64, folder)
            self.assertFalse((Path(folder) / installer.WHEEL_NAME).exists())

    def test_download_refuses_oversized_response(self):
        with tempfile.TemporaryDirectory() as folder:
            response = FakeResponse(b"x" * 32, headers={"Content-Length": str(installer.MAX_WHEEL_BYTES + 1)})
            with mock.patch.object(installer.urllib.request, "urlopen", return_value=response):
                with self.assertRaisesRegex(installer.InstallerError, "larger than"):
                    installer.download_wheel(installer.DOWNLOAD_URL, "0" * 64, folder)
            self.assertFalse((Path(folder) / installer.WHEEL_NAME).exists())


class LocalWheelTests(unittest.TestCase):
    def test_accepts_cloudmem_1_0_0_wheel_and_computes_sha256(self):
        with tempfile.TemporaryDirectory() as folder:
            wheel = make_wheel(Path(folder) / "wheels with spaces", filename="renamed.whl")
            digest = installer.inspect_local_wheel(wheel)
            self.assertEqual(digest, hashlib.sha256(wheel.read_bytes()).hexdigest())
            installer.validate_wheel(wheel)

    def test_rejects_wrong_version_bad_zip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            wrong = make_wheel(folder, version="2.0.0")
            with self.assertRaisesRegex(installer.InstallerError, "1.0.0"):
                installer.inspect_local_wheel(wrong)
            bad = Path(folder) / "not-a-wheel.whl"
            bad.write_text("plain text", encoding="utf-8")
            with self.assertRaisesRegex(installer.InstallerError, "Could not read local wheel"):
                installer.inspect_local_wheel(bad)
            other = Path(folder) / "empty.whl"
            with zipfile.ZipFile(other, "w") as archive:
                archive.writestr("unrelated/README.txt", "not cloudmem")
            with self.assertRaisesRegex(installer.InstallerError, "not a CloudMem wheel"):
                installer.inspect_local_wheel(other)
            with self.assertRaisesRegex(installer.InstallerError, "not found"):
                installer.inspect_local_wheel(Path(folder) / "missing.whl")

    def test_pip_command_targets_venv_and_quotes_spaces_in_uri(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            venv_path = root / "My CloudMem Env"
            wheel = make_wheel(root / "wheel folder")
            command = installer.pip_install_command(venv_path, wheel, ("mcp", "dsh"))
            self.assertEqual(command[0], str(installer.venv_python_path(venv_path)))
            self.assertIn("-I", command)
            self.assertEqual(
                command[command.index("-m") : command.index("-m") + 3],
                ["-m", "pip", "install"],
            )
            self.assertIn("--no-input", command)
            self.assertTrue(command[-1].startswith("cloudmem[mcp,dsh] @ file:///"))
            self.assertIn("wheel%20folder", command[-1])
            self.assertIn("%20", command[-1])

            core = installer.pip_install_command(venv_path, wheel, ())
            self.assertTrue(core[-1].startswith("cloudmem @ file:///"))
            self.assertNotIn("[mcp,dsh]", core[-1])


class OwnershipTests(unittest.TestCase):
    def test_classifies_absent_empty_owned_and_foreign_targets(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(installer.inspect_ownership(root / "new"), ("absent", None))

            empty = root / "empty"
            empty.mkdir()
            self.assertEqual(installer.inspect_ownership(empty), ("empty", None))

            owned = root / "owned env"
            owned.mkdir()
            marker = {
                "format": installer.MARKER_FORMAT,
                "installer": installer.INSTALLER_ID,
                "cloudmem_version": installer.VERSION,
                "status": "installed",
                "extras": ["mcp", "dsh"],
            }
            (owned / installer.MARKER_NAME).write_text(json.dumps(marker), encoding="utf-8")
            state, read_marker = installer.inspect_ownership(owned)
            self.assertEqual(state, "owned")
            self.assertEqual(read_marker, marker)

            foreign = root / "foreign"
            foreign.mkdir()
            (foreign / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
            with self.assertRaisesRegex(installer.InstallerError, "Refusing to overwrite"):
                installer.inspect_ownership(foreign)

            file_target = root / "file"
            file_target.write_text("not a directory", encoding="utf-8")
            with self.assertRaisesRegex(installer.InstallerError, "Refusing to overwrite"):
                installer.inspect_ownership(file_target)

    def test_rejects_marker_from_another_version_or_corrupt_marker(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for content, message in (
                (json.dumps({"format": 1, "installer": "cloudmem-install",
                             "cloudmem_version": "0.9.0"}), "not managed"),
                ("{not json", "unreadable"),
            ):
                target = root / ("env-" + str(abs(hash(content))))
                target.mkdir()
                (target / installer.MARKER_NAME).write_text(content, encoding="utf-8")
                with self.subTest(message=message):
                    with self.assertRaisesRegex(installer.InstallerError, message):
                        installer.inspect_ownership(target)

    def test_marker_completeness_requires_requested_extras(self):
        marker = {"format": 1, "installer": "cloudmem-install",
                  "cloudmem_version": "1.0.0", "status": "installed",
                  "extras": ["mcp", "dsh"]}
        self.assertTrue(installer._marker_looks_complete(marker, ("mcp",)))
        self.assertTrue(installer._marker_looks_complete(marker, ()))
        self.assertFalse(installer._marker_looks_complete(marker, ("mcp", "dsh", "extra")))
        self.assertFalse(installer._marker_looks_complete({**marker, "extras": []}, ("mcp",)))
        self.assertFalse(installer._marker_looks_complete({**marker, "status": "creating"}, ()))
        self.assertFalse(installer._marker_looks_complete({**marker, "extras": "mcp"}, ()))

    def test_foreign_environment_is_not_modified_by_installer(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            foreign = root / "Existing Env"
            foreign.mkdir()
            (foreign / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
            sentinel = foreign / "keep.txt"
            sentinel.write_text("do not touch", encoding="utf-8")
            before = {
                str(path.relative_to(foreign)): path.read_bytes()
                for path in foreign.rglob("*")
                if path.is_file()
            }
            wheel = make_wheel(root / "wheels")
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer.urllib.request, "urlopen",
                                   side_effect=AssertionError("network must not be used")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--venv", str(foreign), "--wheel", str(wheel)])
            self.assertEqual(code, 1)
            self.assertIn("Refusing to overwrite", err.getvalue())
            after = {
                str(path.relative_to(foreign)): path.read_bytes()
                for path in foreign.rglob("*")
                if path.is_file()
            }
            self.assertEqual(before, after)
            self.assertNotIn(installer.MARKER_NAME, after)


class DryRunTests(unittest.TestCase):
    def test_remote_dry_run_makes_no_network_or_file_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "Uncreated Env" / "venv"
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer.urllib.request, "urlopen",
                                   side_effect=AssertionError("dry-run must not use the network")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--dry-run", "--venv", str(target)])
            self.assertEqual(code, 0, err.getvalue())
            text = out.getvalue()
            self.assertIn("(dry run)", text)
            self.assertIn(installer.RELEASE_API_URL, text)
            self.assertIn(installer.WHEEL_NAME, text)
            self.assertIn("cloudmem[mcp,dsh] @ <verified wheel>", text)
            self.assertIn(str(target), text)
            self.assertIn("Dry run only", text)
            self.assertFalse(target.exists())
            self.assertFalse(target.parent.exists())

    def test_local_wheel_dry_run_with_spaces_and_core_flag(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            wheel = make_wheel(root / "wheel folder")
            target = root / "My CloudMem Env" / "venv"
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer.urllib.request, "urlopen",
                                   side_effect=AssertionError("dry-run must not use the network")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main([
                    "--dry-run", "--core", "--venv", str(target), "--wheel", str(wheel)
                ])
            self.assertEqual(code, 0, err.getvalue())
            text = out.getvalue()
            self.assertIn(str(wheel), text)
            self.assertIn("wheel%20folder", text)
            self.assertIn("Extras: none (--core)", text)
            self.assertIn("cloudmem @ file:///", text)
            self.assertNotIn("[mcp,dsh]", text)
            self.assertIn(str(installer.cloudmem_executable(target)), text)
            self.assertFalse(target.exists())
            self.assertFalse(target.parent.exists())

    def test_dry_run_detects_foreign_target_without_touching_it(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "Other Env"
            target.mkdir()
            (target / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--dry-run", "--venv", str(target)])
            self.assertEqual(code, 1)
            self.assertIn("Refusing to overwrite", err.getvalue())
            self.assertEqual(sorted(p.name for p in target.iterdir()), ["pyvenv.cfg"])


class InstallerFlowTests(unittest.TestCase):
    def _fake_prepare(self, venv_path, ownership_state):
        Path(venv_path).mkdir(parents=True, exist_ok=True)

    def test_local_wheel_install_default_and_core(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            wheel = make_wheel(root / "wheel folder")
            digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
            for case, extras in (("default", ("mcp", "dsh")), ("core", ())):
                with self.subTest(case=case):
                    target = root / f"My CloudMem Env {case}" / "venv"
                    calls = []

                    def fake_install(venv_path, wheel_path, requested):
                        calls.append((Path(venv_path), Path(wheel_path), requested))

                    out, err = io.StringIO(), io.StringIO()
                    args = ["--wheel", str(wheel), "--venv", str(target)]
                    if case == "core":
                        args.append("--core")
                    with mock.patch.object(installer, "prepare_venv", side_effect=self._fake_prepare), \
                            mock.patch.object(installer, "install_wheel", side_effect=fake_install), \
                            mock.patch.object(installer, "verify_installation",
                                              return_value=(True, {"version": "1.0.0"})), \
                            mock.patch.object(installer, "_terminal_is_interactive", return_value=False), \
                            mock.patch.object(installer.urllib.request, "urlopen",
                                              side_effect=AssertionError("local install must not use network")), \
                            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        code = installer.main(args)
                    self.assertEqual(code, 0, err.getvalue())
                    self.assertEqual(len(calls), 1)
                    called_venv, called_wheel, called_extras = calls[0]
                    self.assertEqual(called_venv, Path(os.path.abspath(str(target))))
                    self.assertEqual(called_wheel, Path(os.path.abspath(str(wheel))))
                    self.assertEqual(called_extras, extras)
                    marker = json.loads((target / installer.MARKER_NAME).read_text(encoding="utf-8"))
                    self.assertEqual(marker["status"], "installed")
                    self.assertEqual(marker["installer"], installer.INSTALLER_ID)
                    self.assertEqual(marker["cloudmem_version"], "1.0.0")
                    self.assertEqual(marker["wheel_sha256"], digest)
                    self.assertEqual(marker["extras"], list(extras))
                    text = out.getvalue()
                    self.assertIn("installed successfully", text)
                    self.assertIn("Executable:", text)
                    self.assertIn(str(installer.cloudmem_executable(target)), text)

    def test_remote_install_downloads_verifies_then_installs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            wheel = make_wheel(root / "source")
            wheel_bytes = wheel.read_bytes()
            digest = hashlib.sha256(wheel_bytes).hexdigest()
            payload = release_payload()
            payload["assets"][0]["digest"] = "sha256:" + digest
            target = root / "Remote Env"
            requests = []

            def fake_urlopen(request, timeout=None):
                requests.append(request.full_url)
                if request.full_url == installer.RELEASE_API_URL:
                    return FakeResponse(json.dumps(payload).encode("utf-8"))
                if request.full_url == installer.DOWNLOAD_URL:
                    return FakeResponse(wheel_bytes, headers={"Content-Length": str(len(wheel_bytes))})
                raise AssertionError(f"unexpected URL {request.full_url}")

            installs = []

            def fake_install(venv_path, wheel_path, extras):
                installs.append((Path(venv_path), Path(wheel_path), wheel_path.read_bytes(), extras))

            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer, "prepare_venv", side_effect=self._fake_prepare), \
                    mock.patch.object(installer, "install_wheel", side_effect=fake_install), \
                    mock.patch.object(installer, "verify_installation",
                                      return_value=(True, {"version": "1.0.0"})), \
                    mock.patch.object(installer, "_terminal_is_interactive", return_value=False), \
                    mock.patch.object(installer.urllib.request, "urlopen", side_effect=fake_urlopen), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--venv", str(target)])
            self.assertEqual(code, 0, err.getvalue())
            self.assertEqual(requests, [installer.RELEASE_API_URL, installer.DOWNLOAD_URL])
            self.assertEqual(len(installs), 1)
            _, installed_path, installed_bytes, installed_extras = installs[0]
            self.assertEqual(installed_path.name, installer.WHEEL_NAME)
            self.assertEqual(installed_bytes, wheel_bytes)
            self.assertEqual(installed_extras, ("mcp", "dsh"))
            marker = json.loads((target / installer.MARKER_NAME).read_text(encoding="utf-8"))
            self.assertEqual(marker["wheel_sha256"], digest)
            self.assertEqual(marker["extras"], ["mcp", "dsh"])
            self.assertIn("Verified SHA-256", out.getvalue())

    def test_remote_digest_mismatch_stops_before_venv_or_pip(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "Never Created"
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer, "fetch_release_asset",
                                   return_value=(installer.DOWNLOAD_URL, "0" * 64)), \
                    mock.patch.object(installer, "prepare_venv") as prepare, \
                    mock.patch.object(installer, "install_wheel") as install, \
                    mock.patch.object(installer.urllib.request, "urlopen",
                                      return_value=FakeResponse(b"tampered")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--venv", str(target)])
            self.assertEqual(code, 1)
            self.assertIn("SHA-256 mismatch", err.getvalue())
            prepare.assert_not_called()
            install.assert_not_called()
            self.assertFalse(target.exists())

    def test_safe_repeat_reuses_complete_environment_offline(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "Existing CloudMem Env"
            target.mkdir()
            marker = {
                "format": installer.MARKER_FORMAT,
                "installer": installer.INSTALLER_ID,
                "cloudmem_version": "1.0.0",
                "status": "installed",
                "extras": ["mcp", "dsh"],
                "wheel_sha256": "a" * 64,
            }
            marker_path = target / installer.MARKER_NAME
            marker_path.write_text(json.dumps(marker, indent=2), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer, "verify_installation",
                                   return_value=(True, {"version": "1.0.0"})), \
                    mock.patch.object(installer, "_terminal_is_interactive", return_value=False), \
                    mock.patch.object(installer.urllib.request, "urlopen",
                                      side_effect=AssertionError("repeat must not need network")), \
                    mock.patch.object(installer.subprocess, "run",
                                      side_effect=AssertionError("repeat must not rerun pip or probes")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--venv", str(target)])
            self.assertEqual(code, 0, err.getvalue())
            self.assertIn("already installed", out.getvalue())
            self.assertIn("Executable:", out.getvalue())
            self.assertEqual(json.loads(marker_path.read_text(encoding="utf-8")), marker)

            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer, "verify_installation",
                                   return_value=(True, {"version": "1.0.0"})), \
                    mock.patch.object(installer, "_terminal_is_interactive", return_value=False), \
                    mock.patch.object(installer.urllib.request, "urlopen",
                                      side_effect=AssertionError("repeat must not need network")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--venv", str(target), "--core"])
            self.assertEqual(code, 0, err.getvalue())
            self.assertIn("already installed", out.getvalue())
            self.assertEqual(json.loads(marker_path.read_text(encoding="utf-8")), marker)

    def test_failed_verification_keeps_environment_marked_incomplete(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            wheel = make_wheel(root / "wheels")
            target = root / "Broken Env"
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(installer, "prepare_venv", side_effect=self._fake_prepare), \
                    mock.patch.object(installer, "install_wheel"), \
                    mock.patch.object(installer, "verify_installation",
                                      return_value=(False, {"reason": "mcp dependency missing"})), \
                    mock.patch.object(installer, "_terminal_is_interactive", return_value=False), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = installer.main(["--wheel", str(wheel), "--venv", str(target)])
            self.assertEqual(code, 1)
            self.assertIn("could not be verified", err.getvalue())
            self.assertIn("mcp dependency missing", err.getvalue())
            self.assertFalse((target / installer.MARKER_NAME).exists())


class PostInstallConsentTests(unittest.TestCase):
    def run_post(self, args, *, interactive, answers=(), runner=None):
        calls = []
        prompts = []
        answers = list(answers)

        def input_func(prompt):
            prompts.append(prompt)
            if not answers:
                raise AssertionError("unexpected prompt")
            return answers.pop(0)

        def default_runner(command):
            calls.append(list(command))
            return 0

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            installer.run_post_install(
                "/path with spaces/venv/bin/cloudmem",
                args,
                interactive=interactive,
                input_func=input_func,
                command_runner=runner or default_runner,
            )
        return calls, prompts, out.getvalue()

    def test_connect_and_dashboard_default_to_no(self):
        args = mock.Mock(connect=False, dashboard=False)
        calls, prompts, text = self.run_post(
            args, interactive=True, answers=["", ""]
        )
        self.assertEqual(calls, [])
        self.assertEqual(len(prompts), 2)
        self.assertIn("[y/N]", prompts[0])
        self.assertIn("[y/N]", prompts[1])
        self.assertIn("Skipped client connection", text)
        self.assertIn("Dashboard not launched", text)

    def test_accepting_connect_uses_consent_flow_without_override(self):
        args = mock.Mock(connect=False, dashboard=False)
        calls, prompts, text = self.run_post(
            args, interactive=True, answers=["yes", "n"]
        )
        self.assertEqual(calls, [["/path with spaces/venv/bin/cloudmem", "connect"]])
        self.assertTrue(all("--yes" not in item for command in calls for item in command))
        self.assertEqual(len(prompts), 2)

    def test_accepting_dashboard_launches_ui_only(self):
        args = mock.Mock(connect=False, dashboard=False)
        calls, prompts, text = self.run_post(
            args, interactive=True, answers=["no", "y"]
        )
        self.assertEqual(calls, [["/path with spaces/venv/bin/cloudmem", "ui"]])
        self.assertEqual(len(prompts), 2)

    def test_connect_flag_in_noninteractive_session_does_not_bypass_consent(self):
        args = mock.Mock(connect=True, dashboard=False)
        calls, prompts, text = self.run_post(args, interactive=False, answers=[])
        self.assertEqual(calls, [])
        self.assertEqual(prompts, [])
        self.assertIn("interactive terminal", text)
        self.assertIn("connect", text)

    def test_dashboard_flag_is_explicit_opt_in_without_connect(self):
        args = mock.Mock(connect=True, dashboard=True)
        calls, prompts, text = self.run_post(args, interactive=False, answers=[])
        self.assertEqual(calls, [["/path with spaces/venv/bin/cloudmem", "ui"]])
        self.assertEqual(prompts, [])

    def test_declined_connect_reports_fallback_and_dashboard_can_still_run(self):
        args = mock.Mock(connect=True, dashboard=True)

        attempted = []
        def runner(command):
            attempted.append(command)
            return 1 if command[-1] == "connect" else 0

        calls, prompts, text = self.run_post(args, interactive=True, answers=[], runner=runner)
        self.assertEqual(attempted, [
            ["/path with spaces/venv/bin/cloudmem", "connect"],
            ["/path with spaces/venv/bin/cloudmem", "ui"],
        ])
        self.assertIn("Client connection was not completed", text)
        self.assertTrue(all("--yes" not in item for command in attempted for item in command))

    def test_noninteractive_without_flags_runs_nothing(self):
        args = mock.Mock(connect=False, dashboard=False)
        calls, prompts, text = self.run_post(args, interactive=False, answers=[])
        self.assertEqual(calls, [])
        self.assertEqual(prompts, [])
        self.assertIn("not requested", text)
        self.assertIn("Dashboard was not launched", text)


class DocumentationTests(unittest.TestCase):
    def test_docs_are_bilingual_and_include_copyable_ai_prompts(self):
        docs = (ROOT / "docs" / "install.md").read_text(encoding="utf-8")
        self.assertIn("## English", docs)
        self.assertIn("## 简体中文", docs)
        self.assertIn("Copyable prompt for delegating the install to an AI assistant", docs)
        self.assertIn("可复制给 AI 助手的安装提示词", docs)
        self.assertIn("curl -fsSL -o install.py", docs)
        self.assertIn("Invoke-WebRequest", docs)
        self.assertIn("--dry-run", docs)
        self.assertIn("--core", docs)
        self.assertIn("--wheel", docs)
        self.assertIn("--venv", docs)
        self.assertIn("--dashboard", docs)
        self.assertIn("cloudmem.exe", docs)
        for forbidden in (
            "--yes",
            "| python",
            "| bash",
            "| sh",
            "| iex",
            "curl -fsSL https://raw.githubusercontent.com/RandomLJ/cloudmem/v1.0.0/install.py |",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, docs)

    def test_installer_is_stdlib_only_and_reports_executable(self):
        source = (ROOT / "install.py").read_text(encoding="utf-8")
        self.assertIn("print_next_steps(executable)", source)
        self.assertIn("--version", source)
        self.assertIn("doctor", source)
        self.assertIn("connect", source)
        self.assertIn("ui", source)
        self.assertNotIn("import requests", source)
        self.assertNotIn("import yaml", source)


if __name__ == "__main__":
    unittest.main()
