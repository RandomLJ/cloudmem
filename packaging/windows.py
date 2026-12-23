"""Build an x64, current-user MSI with Python 3.10–3.12 on Windows."""

from hashlib import sha256
import msilib as msi
from msilib import schema, sequence
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.request import urlopen
from zipfile import ZipFile

sys.path.insert(0, str(Path.cwd()))
from cloudmem import __version__
from cloudmem.tray import icon_image

RUNTIME = "python-3.14.11-embed-amd64.zip"
DIGEST = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
UPGRADE = "{D456A040-5E65-4EF6-A7BD-77864A5CBDEC}"
BUILD = Path("build/windows").resolve()
APP = BUILD / "runtime"


def prepare():
    BUILD.mkdir(parents=True, exist_ok=True)
    archive = BUILD / RUNTIME
    if not archive.exists():
        with urlopen("https://www.python.org/ftp/python/3.14.11/" + RUNTIME, timeout=90) as src:
            archive.write_bytes(src.read())
    if sha256(archive.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Python runtime checksum mismatch")
    if APP.exists():
        if APP.resolve() != BUILD / "runtime" or BUILD != Path.cwd() / "build/windows":
            raise ValueError("Unsafe build path")
        shutil.rmtree(APP)
    with ZipFile(archive) as z:
        z.extractall(APP)
    (APP / "python314._pth").write_text("python314.zip\n.\npackages\napp\n", encoding="ascii")
    subprocess.run([sys.executable, "-m", "pip", "install", "--target", APP / "packages",
                    "--disable-pip-version-check", "--no-compile", "--only-binary=:all:", "--platform", "win_amd64", "--python-version", "3.14",
                    "--no-deps", "pystray==0.19.5", "Pillow==12.3.0", "six==1.17.0"], check=True)
    with ZipFile(f"dist/cloudmem-{__version__}-py3-none-any.whl") as wheel:
        wheel.extractall(APP / "app")
    (APP / "app/.cloudmem-managed").touch()
    icon_image().save(APP / "cloudmem.ico")
    subprocess.run([APP / "python.exe", "-B", "-c",
                    "import pystray, cloudmem.updates as u; assert u.supported()"], check=True)


def build():
    if not msi.AMD64:
        raise RuntimeError("Build with x64 Python")
    target = Path(f"dist/CloudMem-{__version__}-win-x64.msi")
    version = __version__.partition(".dev")[0]
    db = msi.init_database(str(target), schema, "CloudMem", msi.gen_uuid(), version, "CloudMem")
    # Remove a previous per-user package inside the rollback boundary, before installing files.
    sequence.InstallExecuteSequence = [(name, cond, 1501 if name == "RemoveExistingProducts" else n)
                                      for name, cond, n in sequence.InstallExecuteSequence]
    msi.add_tables(db, sequence)
    msi.add_data(db, "Property", [("UpgradeCode", UPGRADE), ("SecureCustomProperties", "OLDAPP;NEWAPP"),
                                  ("ARPPRODUCTICON", "CloudMem.ico")])
    msi.add_data(db, "Upgrade", [(UPGRADE, None, version, None, 512, None, "OLDAPP"),
                                 (UPGRADE, version, None, None, 2, None, "NEWAPP")])
    msi.add_data(db, "LaunchCondition", [("NOT NEWAPP", "A newer CloudMem is already installed.")])
    msi.add_data(db, "Icon", [("CloudMem.ico", msi.Binary(str(APP / "cloudmem.ico")))])
    cab = msi.CAB("payload")
    feature = msi.Feature(db, "Main", "CloudMem", "Local dashboard", 1)
    feature.set_current()
    root = msi.Directory(db, cab, None, str(APP), "TARGETDIR", "SourceDir")
    local = msi.Directory(db, cab, root, "", "LocalAppDataFolder", ".")
    msi.Directory(db, cab, root, "", "ProgramMenuFolder", ".")
    msi.Directory(db, cab, root, "", "DesktopFolder", ".")
    app = msi.Directory(db, cab, local, "", "INSTALLDIR", "CLOUDMEM|CloudMemDesktop")
    folders = {APP: app}
    for index, path in enumerate(sorted(APP.rglob("*"))):
        parent = folders[path.parent]
        if path.is_dir():
            folders[path] = msi.Directory(db, cab, parent, path.name, "Dir" + str(index),
                                          parent.make_short(path.name) + "|" + path.name)
        else:
            parent.add_file(path.name)
    msi.add_data(db, "Shortcut", [
        (folder + "Link", folder, "CloudMem", app.logical, "[INSTALLDIR]pythonw.exe",
         "-B -m cloudmem ui", "CloudMem", None, "CloudMem.ico", 0, 1, app.logical)
        for folder in ("ProgramMenuFolder", "DesktopFolder")])
    cab.commit(db)
    print(target)


if __name__ == "__main__":
    prepare()
    build()
