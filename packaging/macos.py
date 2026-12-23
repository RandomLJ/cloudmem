"""Assemble the native-architecture dashboard disk image on a macOS build host."""

from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path.cwd()))
from cloudmem import __version__


def build(work):
    image = work / "image"
    contents = image / "CloudMem.app/Contents"
    launcher = contents / "MacOS/CloudMem"
    launcher.parent.mkdir(parents=True)
    info = {"CFBundleName": "CloudMem", "CFBundleExecutable": "CloudMem", "CFBundlePackageType": "APPL",
            "CFBundleIdentifier": "io.github.randomlj.cloudmem", "LSUIElement": True,
            "CFBundleVersion": __version__.partition(".dev")[0]}
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(["uv", "python", "install", "3.14", "--no-bin", "--install-dir", work / "python"], check=True)
    runtime = contents / "Resources/runtime"
    runtime.parent.mkdir()
    source, = (work / "python").glob("cpython-3.14.*-macos-*")
    shutil.copytree(source, runtime, symlinks=True)
    site = runtime / "lib/python3.14/site-packages"
    with ZipFile(f"dist/cloudmem-{__version__}-py3-none-any.whl") as wheel:
        wheel.extractall(site)
    (site / ".cloudmem-managed").touch()
    launcher.write_text('#!/bin/sh\nexec "$(dirname "$0")/../Resources/runtime/bin/python3" -I -B -m cloudmem ui\n')
    launcher.chmod(0o755)
    (image / "Applications").symlink_to("/Applications")
    subprocess.run([runtime / "bin/python3", "-I", "-B", "-c",
                    "import cloudmem.updates as u; assert u.supported()"], check=True)
    name = f"dist/CloudMem-{__version__}-macos-{platform.machine()}.dmg"
    subprocess.run(["hdiutil", "create", "-ov", "-volname", "CloudMem", "-srcfolder", image, name], check=True)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        build(Path(tmp))
