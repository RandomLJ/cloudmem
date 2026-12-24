#!/usr/bin/env python3
"""Single-command installer for CloudMem 1.0.0.

The script is self-contained and uses only the Python 3.10+ standard library.
It installs into a dedicated user-owned virtual environment and never edits
PATH, system Python, or client configuration without explicit consent.
"""

from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import venv
import zipfile


VERSION = "1.0.0"
REPO = "RandomLJ/cloudmem"
TAG = f"v{VERSION}"
WHEEL_NAME = f"cloudmem-{VERSION}-py3-none-any.whl"
RELEASE_API_URL = f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}"
DOWNLOAD_URL = f"https://github.com/{REPO}/releases/download/{TAG}/{WHEEL_NAME}"

INSTALLER_ID = "cloudmem-install"
MARKER_FORMAT = 1
MARKER_NAME = ".cloudmem-installer.json"
DEFAULT_EXTRAS = ("mcp", "dsh")
EXTRA_MODULES = {"mcp": "mcp", "dsh": "yaml"}

MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_WHEEL_BYTES = 256 * 1024 * 1024
HTTP_TIMEOUT = 30
CHUNK_SIZE = 64 * 1024

_VERIFY_SCRIPT = (
    "import importlib.metadata as md, importlib.util as su, json\n"
    "try:\n"
    "    version = md.version('cloudmem')\n"
    "except Exception:\n"
    "    version = None\n"
    "print(json.dumps({'version': version, "
    "'mcp': su.find_spec('mcp') is not None, "
    "'yaml': su.find_spec('yaml') is not None}))\n"
)


class InstallerError(RuntimeError):
    """A user-actionable installer failure."""


def _configure_output():
    """Avoid crashes when a Windows console cannot encode a path."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="backslashreplace")
            except (OSError, ValueError):
                pass


def default_venv_path():
    """Return a per-user, non-global default environment location."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "CloudMem" / "venv"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CloudMem" / "venv"
    xdg = os.environ.get("XDG_DATA_HOME")
    root = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local" / "share"
    return root / "cloudmem" / "venv"


def _absolute(path):
    return Path(os.path.abspath(os.path.expanduser(os.fspath(path))))


def _bin_dir(venv_path):
    return venv_path / ("Scripts" if os.name == "nt" else "bin")


def venv_python_path(venv_path):
    return _bin_dir(venv_path) / ("python.exe" if os.name == "nt" else "python")


def cloudmem_executable(venv_path):
    return _bin_dir(venv_path) / ("cloudmem.exe" if os.name == "nt" else "cloudmem")


def _clean_env():
    """Build a child environment that cannot redirect installs globally."""
    child = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if upper.startswith(("PIP_", "PYTHON")) or upper in {"VIRTUAL_ENV", "CONDA_PREFIX"}:
            continue
        child[key] = value
    child["PYTHONNOUSERSITE"] = "1"
    child["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    child["PIP_NO_INPUT"] = "1"
    return child


def _format_command(argv):
    values = [str(item) for item in argv]
    if os.name == "nt":
        return "& " + subprocess.list2cmdline(values)
    return shlex.join(values)


def _marker_path(venv_path):
    return venv_path / MARKER_NAME


def _valid_marker(marker):
    return (
        isinstance(marker, dict)
        and marker.get("installer") == INSTALLER_ID
        and marker.get("format") == MARKER_FORMAT
        and marker.get("cloudmem_version") == VERSION
    )


def inspect_ownership(venv_path):
    """Classify a target directory without modifying it.

    Returns (state, marker) where state is "absent", "empty", or "owned".
    Existing non-empty directories without our marker are never touched.
    """
    if venv_path.is_symlink():
        raise InstallerError(
            f"Refusing to use a symbolic link as the environment path: {venv_path}"
        )
    if not venv_path.exists():
        return "absent", None
    if not venv_path.is_dir():
        raise InstallerError(
            f"Refusing to overwrite existing non-directory path: {venv_path}"
        )

    marker_path = _marker_path(venv_path)
    if marker_path.is_symlink():
        raise InstallerError(
            f"Refusing to use environment with a symbolic-link marker: {venv_path}"
        )
    if marker_path.exists():
        if not marker_path.is_file():
            raise InstallerError(
                f"Refusing to modify environment with an invalid marker: {venv_path}"
            )
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as error:
            raise InstallerError(
                f"Existing environment at {venv_path} has an unreadable installer marker; "
                "refusing to modify it. Choose a new path with --venv."
            ) from error
        if not _valid_marker(marker):
            raise InstallerError(
                f"Refusing to overwrite environment at {venv_path}: it is not managed by "
                f"this installer for CloudMem {VERSION}. Choose a new path with --venv."
            )
        return "owned", marker

    try:
        if any(venv_path.iterdir()):
            raise InstallerError(
                f"Refusing to overwrite existing environment or directory at {venv_path}: "
                "it was not created by this installer. Choose a new path with --venv."
            )
    except OSError as error:
        raise InstallerError(
            f"Could not inspect {venv_path}: {error}. Choose a new path with --venv."
        ) from error
    return "empty", None


def _write_marker(venv_path, *, status, extras, wheel_sha256=None):
    payload = {
        "format": MARKER_FORMAT,
        "installer": INSTALLER_ID,
        "cloudmem_version": VERSION,
        "status": status,
        "extras": [item for item in DEFAULT_EXTRAS if item in set(extras)],
    }
    if wheel_sha256:
        payload["wheel_sha256"] = wheel_sha256
    target = _marker_path(venv_path)
    temporary = venv_path / (MARKER_NAME + ".tmp")
    try:
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        os.replace(temporary, target)
    except OSError as error:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise InstallerError(
            f"Could not write the installer marker in {venv_path}: {error}"
        ) from error


def _ordered_extras(values):
    selected = set(values)
    return tuple(item for item in DEFAULT_EXTRAS if item in selected)


def _marker_looks_complete(marker, extras):
    if not isinstance(marker, dict) or marker.get("status") != "installed":
        return False
    installed = marker.get("extras")
    if not isinstance(installed, list) or not all(isinstance(item, str) for item in installed):
        return False
    return set(extras).issubset(set(installed))


def verify_installation(venv_path, extras):
    """Check metadata, extras, and the console script inside the venv."""
    python = venv_python_path(venv_path)
    executable = cloudmem_executable(venv_path)
    if not python.is_file():
        return False, {"reason": "the virtual environment Python is missing"}
    try:
        completed = subprocess.run(
            [str(python), "-I", "-c", _VERIFY_SCRIPT],
            capture_output=True,
            text=True,
            timeout=60,
            env=_clean_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, {"reason": f"could not run the environment Python: {error}"}
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        return False, {"reason": detail[-1] if detail else "verification command failed"}
    lines = [line for line in (completed.stdout or "").splitlines() if line.strip()]
    if not lines:
        return False, {"reason": "verification produced no output"}
    try:
        info = json.loads(lines[-1])
    except ValueError:
        return False, {"reason": "verification output was not valid JSON"}
    if not isinstance(info, dict) or info.get("version") != VERSION:
        return False, {
            "reason": f"expected CloudMem {VERSION}, found {info.get('version') if isinstance(info, dict) else None}",
        }
    for extra in extras:
        module = EXTRA_MODULES.get(extra)
        if module and not info.get(module):
            return False, {"reason": f"the {extra} dependency is not available"}
    if not executable.is_file():
        return False, {"reason": f"the executable {executable} is missing"}
    info["executable"] = str(executable)
    return True, info


def _is_complete(venv_path, extras, marker):
    if not _marker_looks_complete(marker, extras):
        return False
    ok, _ = verify_installation(venv_path, extras)
    return ok


def prepare_venv(venv_path, ownership_state):
    """Create or finish an installer-owned virtual environment in place."""
    if ownership_state == "owned":
        ready = (
            (venv_path / "pyvenv.cfg").is_file()
            and venv_python_path(venv_path).is_file()
        )
        if ready:
            print(f"Using existing installer-managed environment: {venv_path}")
            return
        print(f"Completing installer-managed environment: {venv_path}")
    elif ownership_state == "empty":
        try:
            if any(venv_path.iterdir()):
                raise InstallerError(
                    f"Refusing to overwrite existing environment or directory at {venv_path}: "
                    "it was not created by this installer. Choose a new path with --venv."
                )
        except OSError as error:
            raise InstallerError(f"Could not inspect {venv_path}: {error}") from error
        _write_marker(venv_path, status="creating", extras=())
        print(f"Creating dedicated virtual environment: {venv_path}")
    else:
        try:
            venv_path.parent.mkdir(parents=True, exist_ok=True)
            venv_path.mkdir(mode=0o700)
        except FileExistsError as error:
            raise InstallerError(
                f"{venv_path} appeared while installing; refusing to overwrite it. "
                "Choose a new path with --venv."
            ) from error
        except OSError as error:
            raise InstallerError(
                f"Could not create environment directory {venv_path}: {error}"
            ) from error
        _write_marker(venv_path, status="creating", extras=())
        print(f"Creating dedicated virtual environment: {venv_path}")

    try:
        venv.EnvBuilder(with_pip=True, clear=False, upgrade_deps=False).create(str(venv_path))
    except Exception as error:
        raise InstallerError(
            f"Could not create virtual environment at {venv_path}: {error}. "
            "Fix the cause and rerun the same command; this installer-managed directory "
            "can be resumed safely."
        ) from error
    if not venv_python_path(venv_path).is_file():
        raise InstallerError(
            f"Virtual environment Python was not created at {venv_python_path(venv_path)}."
        )


def sha256_file(path):
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def validate_wheel(path):
    """Require a valid wheel whose metadata says CloudMem 1.0.0."""
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as archive:
            metadata_names = [
                name
                for name in archive.namelist()
                if name.count("/") == 1 and name.endswith(".dist-info/METADATA")
            ]
            found = None
            for name in metadata_names:
                info = archive.getinfo(name)
                if info.file_size > MAX_METADATA_BYTES:
                    raise InstallerError(
                        f"Wheel metadata in {path} is unexpectedly large; refusing to use it."
                    )
                message = BytesParser().parsebytes(archive.read(name))
                wheel_name = (message.get("Name") or "").strip()
                if wheel_name.lower() == "cloudmem":
                    found = wheel_name, (message.get("Version") or "").strip()
                    break
    except InstallerError:
        raise
    except (OSError, RuntimeError, NotImplementedError, zipfile.BadZipFile, KeyError) as error:
        raise InstallerError(f"Could not read local wheel {path}: {error}") from error
    if found is None:
        raise InstallerError(
            f"{path} is not a CloudMem wheel (missing cloudmem package metadata)."
        )
    if found[1] != VERSION:
        raise InstallerError(
            f"{path} contains CloudMem {found[1] or 'with an unknown version'}; "
            f"this installer requires exactly {VERSION}."
        )


def inspect_local_wheel(path):
    path = Path(path)
    if not path.exists():
        raise InstallerError(f"Local wheel not found: {path}")
    if not path.is_file():
        raise InstallerError(f"Local wheel is not a regular file: {path}")
    validate_wheel(path)
    try:
        return sha256_file(path)
    except OSError as error:
        raise InstallerError(f"Could not read local wheel {path}: {error}") from error


def parse_release_asset(payload):
    """Return (download_url, sha256) from a verified release API payload."""
    if not isinstance(payload, dict):
        raise InstallerError("GitHub release metadata was not a JSON object.")
    tag_name = payload.get("tag_name")
    if tag_name is not None and tag_name != TAG:
        raise InstallerError(
            f"GitHub release tag was {tag_name!r}, expected {TAG!r}; refusing to install."
        )
    if payload.get("draft") or payload.get("prerelease"):
        raise InstallerError(f"GitHub release {TAG} is a draft or prerelease.")
    assets = payload.get("assets")
    if not isinstance(assets, list):
        raise InstallerError(f"GitHub release {TAG} did not list any assets.")
    matches = [
        asset
        for asset in assets
        if isinstance(asset, dict) and asset.get("name") == WHEEL_NAME
    ]
    if len(matches) != 1:
        names = [
            str(asset.get("name"))
            for asset in assets
            if isinstance(asset, dict) and asset.get("name")
        ]
        raise InstallerError(
            f"GitHub release {TAG} must contain exactly one asset named {WHEEL_NAME}; "
            f"found {len(matches)}. Available assets: {', '.join(names) or 'none'}."
        )
    asset = matches[0]
    digest = asset.get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
        raise InstallerError(
            f"GitHub release asset {WHEEL_NAME} has no valid SHA-256 digest; "
            "refusing to install it. You can supply a reviewed local wheel with --wheel."
        )
    url = asset.get("browser_download_url")
    if not isinstance(url, str) or not url:
        raise InstallerError(
            f"GitHub release asset {WHEEL_NAME} has no download URL; refusing to install it."
        )
    try:
        parsed = urllib.parse.urlsplit(url)
        loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    except ValueError as error:
        raise InstallerError(
            f"GitHub release asset URL for {WHEEL_NAME} is invalid; refusing to download it."
        ) from error
    if parsed.username or parsed.password or not (
        (parsed.scheme == "https" and parsed.netloc)
        or (parsed.scheme == "http" and loopback)
    ):
        raise InstallerError(
            f"GitHub release asset URL for {WHEEL_NAME} is not a safe HTTPS URL; "
            "refusing to download it."
        )
    return url, digest.split(":", 1)[1].lower()


def fetch_release_asset():
    request = urllib.request.Request(
        RELEASE_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"cloudmem-installer/{VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            raw = response.read(MAX_METADATA_BYTES + 1)
    except urllib.error.HTTPError as error:
        hint = " (GitHub API rate limit or access policy)" if error.code in (403, 429) else ""
        raise InstallerError(
            f"Could not fetch GitHub release {TAG} metadata: HTTP {error.code}{hint}. "
            f"Download {WHEEL_NAME} manually and rerun with --wheel PATH."
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
        raise InstallerError(
            f"Could not fetch GitHub release {TAG} metadata: {error}. "
            f"Download {WHEEL_NAME} manually and rerun with --wheel PATH."
        ) from error
    if len(raw) > MAX_METADATA_BYTES:
        raise InstallerError("GitHub release metadata was unexpectedly large; refusing it.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise InstallerError("GitHub release metadata was not valid JSON.") from error
    return parse_release_asset(payload)


def download_wheel(url, expected_sha256, destination_dir):
    """Stream the wheel to a file, verify its digest, and return (path, sha256)."""
    destination = Path(destination_dir) / WHEEL_NAME
    request = urllib.request.Request(
        url, headers={"User-Agent": f"cloudmem-installer/{VERSION}"}
    )
    hasher = hashlib.sha256()
    total = 0

    def cleanup():
        try:
            destination.unlink()
        except OSError:
            pass

    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            status = getattr(response, "status", None)
            if status is not None and status != 200:
                raise InstallerError(f"Wheel download failed with HTTP status {status}.")
            headers = getattr(response, "headers", None)
            length = headers.get("Content-Length") if headers is not None else None
            if length and str(length).isdigit() and int(length) > MAX_WHEEL_BYTES:
                raise InstallerError(
                    f"Wheel download is larger than {MAX_WHEEL_BYTES} bytes; refusing it."
                )
            with open(destination, "xb") as handle:
                while True:
                    chunk = response.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_WHEEL_BYTES:
                        raise InstallerError(
                            f"Wheel download is larger than {MAX_WHEEL_BYTES} bytes; refusing it."
                        )
                    hasher.update(chunk)
                    handle.write(chunk)
    except InstallerError:
        cleanup()
        raise
    except urllib.error.HTTPError as error:
        cleanup()
        raise InstallerError(
            f"Wheel download failed with HTTP {error.code}. "
            f"Download {WHEEL_NAME} manually and rerun with --wheel PATH."
        ) from error
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
        cleanup()
        raise InstallerError(
            f"Wheel download failed: {error}. "
            f"Download {WHEEL_NAME} manually and rerun with --wheel PATH."
        ) from error
    if total == 0:
        cleanup()
        raise InstallerError("Downloaded wheel was empty; refusing to install it.")
    actual = hasher.hexdigest()
    if not hmac.compare_digest(actual, expected_sha256.lower()):
        cleanup()
        raise InstallerError(
            f"SHA-256 mismatch for {WHEEL_NAME}: expected {expected_sha256.lower()}, "
            f"got {actual}. Refusing to install the download."
        )
    return destination, actual


def wheel_requirement(wheel_path, extras):
    extras_text = f"[{','.join(extras)}]" if extras else ""
    uri = Path(wheel_path).resolve().as_uri()
    return f"cloudmem{extras_text} @ {uri}"


def pip_install_command(venv_path, wheel_path, extras):
    return [
        str(venv_python_path(venv_path)),
        "-I",
        "-m",
        "pip",
        "install",
        "--no-input",
        "--disable-pip-version-check",
        "--no-cache-dir",
        wheel_requirement(wheel_path, extras),
    ]


def install_wheel(venv_path, wheel_path, extras):
    command = pip_install_command(venv_path, wheel_path, extras)
    label = "extras: " + ", ".join(extras) if extras else "core only"
    print(f"Installing CloudMem {VERSION} into the dedicated environment ({label})...")
    print("  " + _format_command(command))
    try:
        completed = subprocess.run(command, env=_clean_env(), check=False)
    except OSError as error:
        raise InstallerError(f"Could not run pip in the virtual environment: {error}") from error
    if completed.returncode != 0:
        raise InstallerError(
            f"pip install failed with exit code {completed.returncode}. "
            "The environment is installer-managed; fix the cause and rerun the same command."
        )


def _run_optional(command):
    try:
        return subprocess.run(command, env=_clean_env(), check=False).returncode
    except OSError as error:
        print(f"Could not run {command[0]}: {error}", file=sys.stderr)
        return None


def _confirm(prompt, input_func):
    try:
        answer = input_func(prompt)
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    if answer is None:
        return False
    return str(answer).strip().casefold() in {"y", "yes", "是"}


def _terminal_is_interactive():
    try:
        return bool(
            sys.stdin is not None
            and sys.stdout is not None
            and sys.stdin.isatty()
            and sys.stdout.isatty()
        )
    except (OSError, ValueError):
        return False


def print_next_steps(executable):
    executable = str(executable)
    print()
    print("Executable:")
    print(f"  {executable}")
    print("Useful commands:")
    for arguments in (
        ["--version"],
        ["doctor"],
        ["connect", "--dry-run"],
        ["connect"],
        ["ui"],
    ):
        print("  " + _format_command([executable, *arguments]))


def run_post_install(executable, args, *, interactive=None, input_func=None, command_runner=None):
    """Run strictly opt-in connection and dashboard steps.

    Connection always starts CloudMem's own interactive consent prompt. This
    installer never supplies a non-interactive consent override.
    """
    if interactive is None:
        interactive = _terminal_is_interactive()
    if input_func is None:
        input_func = input
    if command_runner is None:
        command_runner = _run_optional
    executable = str(executable)
    connect_command = [executable, "connect"]
    dashboard_command = [executable, "ui"]

    print()
    connect_now = bool(args.connect)
    if connect_now:
        if not interactive:
            print(
                "Client connection requires an interactive terminal and explicit consent. "
                "Run this when ready:"
            )
            print("  " + _format_command(connect_command))
            connect_now = False
    elif interactive:
        connect_now = _confirm(
            "Connect CloudMem to AI clients now? This edits client configuration after "
            "CloudMem shows the plan and asks for your consent. [y/N]: ",
            input_func,
        )
    if connect_now:
        print("Starting CloudMem's interactive client connection...")
        result = command_runner(connect_command)
        if result is None or result != 0:
            print(
                "Client connection was not completed. You can run it later with:"
            )
            print("  " + _format_command(connect_command))
    elif not args.connect and not interactive:
        print("Client connection was not requested. Run this when ready:")
        print("  " + _format_command(connect_command))
    elif not args.connect:
        print("Skipped client connection. Run this when ready:")
        print("  " + _format_command(connect_command))

    launch_dashboard = bool(args.dashboard)
    if not launch_dashboard and interactive:
        print()
        launch_dashboard = _confirm(
            "Launch the CloudMem dashboard now? [y/N]: ", input_func
        )
    if launch_dashboard:
        print("Launching the CloudMem dashboard...")
        result = command_runner(dashboard_command)
        if result is None or result != 0:
            print("Dashboard launch did not complete. Start it later with:")
            print("  " + _format_command(dashboard_command))
    else:
        if interactive:
            print("Dashboard not launched. Open it any time with:")
            print("  " + _format_command(dashboard_command))
        else:
            print("Dashboard was not launched. Open it any time with:")
            print("  " + _format_command(dashboard_command))


def _print_header(dry_run=False):
    suffix = " (dry run)" if dry_run else ""
    print(f"CloudMem {VERSION} installer{suffix}")
    print(f"Release: https://github.com/{REPO}/releases/tag/{TAG}")
    print()


def _print_dry_run(wheel_path, venv_path, extras, ownership_state, marker):
    _print_header(dry_run=True)
    if wheel_path is None:
        print("Wheel source: GitHub release API")
        print(f"  API URL:       {RELEASE_API_URL}")
        print(f"  Exact asset:   {WHEEL_NAME}")
        print(f"  Download URL:  {DOWNLOAD_URL}")
        print("  Verification:  SHA-256 from the release asset digest; download is refused on mismatch")
    else:
        print("Wheel source: reviewed local file")
        print(f"  Path:          {wheel_path}")
        print("  Verification:  wheel metadata must be CloudMem 1.0.0; SHA-256 will be computed and shown")
    print(f"Target environment: {venv_path}")
    if ownership_state == "absent":
        print("  Action: create a new dedicated user virtual environment")
    elif ownership_state == "empty":
        print("  Action: use the empty directory for a new dedicated user virtual environment")
    elif _marker_looks_complete(marker, extras):
        print("  Action: existing installer-managed environment looks complete; verify and reuse it")
    else:
        print("  Action: complete or repair the existing installer-managed environment")
    print(f"Extras: {', '.join(extras) if extras else 'none (--core)'}")
    if wheel_path is None:
        print(
            "pip requirement: cloudmem"
            + (f"[{','.join(extras)}]" if extras else "")
            + " @ <verified wheel>"
        )
    else:
        print(f"pip requirement: {wheel_requirement(wheel_path, extras)}")
    print(
        "Commands to run when installed: "
        + _format_command([str(cloudmem_executable(venv_path)), "doctor"])
    )
    print("Connect: not run in dry-run mode; only opt-in interactive consent flow is used")
    print("Dashboard: not launched in dry-run mode; opt-in only")
    print()
    print("Dry run only: no network requests, downloads, files, environments, or client settings changed.")


def run_installer(args):
    if sys.version_info < (3, 10):
        raise InstallerError(
            f"Python 3.10 or newer is required (running {sys.version.split()[0]})."
        )
    wheel_path = _absolute(args.wheel) if args.wheel is not None else None
    venv_path = _absolute(args.venv) if args.venv is not None else default_venv_path()
    extras = () if args.core else DEFAULT_EXTRAS

    if wheel_path is not None:
        if not wheel_path.exists():
            raise InstallerError(f"Local wheel not found: {wheel_path}")
        if not wheel_path.is_file():
            raise InstallerError(f"Local wheel is not a regular file: {wheel_path}")

    ownership_state, marker = inspect_ownership(venv_path)
    if args.dry_run:
        _print_dry_run(wheel_path, venv_path, extras, ownership_state, marker)
        return 0

    _print_header()
    executable = cloudmem_executable(venv_path)
    previous_extras = ()
    if ownership_state == "owned" and isinstance(marker, dict):
        raw_extras = marker.get("extras")
        if isinstance(raw_extras, list):
            previous_extras = tuple(item for item in raw_extras if isinstance(item, str))

    if ownership_state == "owned" and _is_complete(venv_path, extras, marker):
        print(f"CloudMem {VERSION} is already installed in the installer-managed environment.")
        print(f"Environment: {venv_path}")
        print("No download or reinstall is needed.")
        print_next_steps(executable)
        run_post_install(executable, args)
        return 0

    with tempfile.TemporaryDirectory(prefix="cloudmem-install-") as temporary:
        if wheel_path is not None:
            digest = inspect_local_wheel(wheel_path)
            actual_wheel = wheel_path
            print(f"Using local wheel: {wheel_path}")
            print(f"SHA-256: {digest}")
        else:
            print(f"Fetching release metadata: {RELEASE_API_URL}")
            download_url, expected_digest = fetch_release_asset()
            print(f"Downloading {WHEEL_NAME} from {download_url}")
            actual_wheel, digest = download_wheel(download_url, expected_digest, temporary)
            print(f"Verified SHA-256: {digest}")
            validate_wheel(actual_wheel)
        prepare_venv(venv_path, ownership_state)
        install_wheel(venv_path, actual_wheel, extras)

    ok, info = verify_installation(venv_path, extras)
    if not ok:
        reason = info.get("reason", "unknown verification failure") if isinstance(info, dict) else "unknown"
        raise InstallerError(
            f"Installation could not be verified: {reason}. The environment at {venv_path} "
            "is installer-managed; rerun the same command to retry."
        )

    installed_extras = _ordered_extras(set(extras) | set(previous_extras))
    _write_marker(
        venv_path,
        status="installed",
        extras=installed_extras,
        wheel_sha256=digest,
    )
    print()
    print(f"CloudMem {VERSION} installed successfully in its dedicated virtual environment.")
    print(f"Environment: {venv_path}")
    print_next_steps(executable)
    run_post_install(executable, args)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="install.py",
        description=(
            "Install CloudMem 1.0.0 into a dedicated user virtual environment. "
            "No clone, no global changes, and no piped remote code."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python install.py --dry-run\n"
            "  python install.py\n"
            "  python install.py --core\n"
            "  python install.py --venv \"./My CloudMem Env\"\n"
            "  python install.py --wheel \"./cloudmem-1.0.0-py3-none-any.whl\"\n"
            "  python install.py --connect --dashboard\n"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"CloudMem installer {VERSION}",
    )
    parser.add_argument(
        "--wheel",
        type=Path,
        metavar="PATH",
        help=(
            "Install a reviewed local CloudMem 1.0.0 wheel instead of downloading "
            "the exact asset from the GitHub release."
        ),
    )
    parser.add_argument(
        "--venv",
        type=Path,
        metavar="DIR",
        help=(
            "Dedicated virtual environment directory. Defaults to a per-user data "
            "directory and must not be an existing environment created elsewhere."
        ),
    )
    parser.add_argument(
        "--core",
        action="store_true",
        help="Install the core package only instead of the default [mcp,dsh] extras.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the plan without downloading, creating, or changing anything.",
    )
    parser.add_argument(
        "--connect",
        action="store_true",
        help=(
            "Opt in to interactive client connection after install; CloudMem still "
            "shows its plan and requires explicit consent."
        ),
    )
    parser.add_argument(
        "--dashboard",
        "--launch-dashboard",
        "--ui",
        dest="dashboard",
        action="store_true",
        help="Launch the local CloudMem dashboard after install.",
    )
    return parser


def main(argv=None):
    _configure_output()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run_installer(args)
    except InstallerError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
