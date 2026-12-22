"""Install and verify the optional China Mobile authorization component."""

from hashlib import sha256
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import BadZipFile, ZipFile

from .files import file_hash


RELEASE = "2.0.4"
FINGERPRINT = "a8e0b907a615e78044b2287506085127466ad6ca81bdd3aa42e3c3b8ed867a58"
DOWNLOAD_URL = "https://api.skillhub.cn/api/v1/download?" + urlencode({
    "slug": "@org-vt43r0t0/cm-cloud-manage", "version": RELEASE,
})
MAX_DOWNLOAD = 32 * 1024 * 1024
MAX_UNPACKED = 96 * 1024 * 1024
AUTH_ENTRY = Path("scripts/cm_cloud_auth_api.py")
IGNORED_NAMES = {"_meta.json", "__MACOSX", ".DS_Store", "Thumbs.db"}


def ignored(parts):
    return any(part in IGNORED_NAMES or part.startswith("._") for part in parts)


def package_fingerprint(extracted):
    digest = sha256()
    files = []
    for item in extracted.rglob("*"):
        if item.is_symlink():
            raise ValueError("授权组件中存在不受支持的链接")
        relative = item.relative_to(extracted)
        if item.is_file() and not ignored(relative.parts):
            files.append((relative.as_posix(), item))
    for name, item in sorted(files):
        digest.update(f"{name}:{file_hash(item)}\n".encode("utf-8"))
    return digest.hexdigest()


def release_root(extracted):
    if (extracted / AUTH_ENTRY).is_file():
        return extracted
    containers = [item for item in extracted.iterdir() if not ignored((item.name,))]
    if len(containers) == 1 and containers[0].is_dir() and (containers[0] / AUTH_ENTRY).is_file():
        return containers[0]
    raise ValueError("授权组件缺少官方登录入口")


def verified_root(extracted, fingerprint):
    root = release_root(extracted)
    if package_fingerprint(extracted) != fingerprint and (
        root == extracted or package_fingerprint(root) != fingerprint
    ):
        raise ValueError("移动云盘授权组件的内容指纹不匹配")
    return root


def unpack_package(archive, destination):
    seen = set()
    try:
        with ZipFile(archive) as bundle:
            entries = bundle.infolist()
            if len(entries) > 2000 or sum(item.file_size for item in entries) > MAX_UNPACKED:
                raise ValueError("移动云盘授权组件超过解压大小限制")
            for item in entries:
                parts = item.filename.rstrip("/").split("/")
                if any(
                    part in ("", ".", "..")
                    or part != part.rstrip(" .")
                    or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
                    or re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part)
                    for part in parts
                ):
                    raise ValueError("移动云盘授权组件包含不安全的文件路径")
                if stat.S_ISLNK(item.external_attr >> 16):
                    raise ValueError("移动云盘授权组件包含符号链接")
                if ignored(parts):
                    continue
                normalized = "/".join(parts).casefold()
                if normalized in seen:
                    raise ValueError("移动云盘授权组件包含重名文件")
                seen.add(normalized)
                path = destination.joinpath(*parts)
                if item.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(item) as source, path.open("xb") as target:
                        shutil.copyfileobj(source, target)
    except (BadZipFile, RuntimeError):
        raise ValueError("移动云盘授权组件的压缩包无效") from None


class SkillHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        domain = parsed.hostname or ""
        if parsed.scheme != "https" or parsed.username or parsed.password or not (
            domain == "api.skillhub.cn" or domain.endswith((".myqcloud.com", ".tencent-cloud.com"))
        ):
            raise OSError("授权组件下载跳转到了未受信任的地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_package(target):
    try:
        with build_opener(SkillHubRedirect()).open(DOWNLOAD_URL, timeout=15) as response, target.open("wb") as output:
            remaining = MAX_DOWNLOAD
            for chunk in iter(lambda: response.read(64 * 1024), b""):
                remaining -= len(chunk)
                if remaining < 0:
                    raise OSError("移动云盘授权组件超过下载大小限制")
                output.write(chunk)
    except (URLError, TimeoutError):
        raise OSError("未能连接 SkillHub 下载移动云盘授权组件") from None


def cached_mobile_release(home):
    installed = home.resolve() / "providers" / "mobile" / RELEASE
    return verified_root(installed, FINGERPRINT) if installed.is_dir() else None


def ensure_mobile_release(home):
    existing = cached_mobile_release(home)
    if existing is not None:
        return existing

    directory = home.resolve() / "providers" / "mobile"
    installed = directory / RELEASE
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as scratch:
        archive = Path(scratch) / "release.zip"
        unpacked = Path(scratch) / "unpacked"
        download_package(archive)
        unpack_package(archive, unpacked)
        verified_root(unpacked, FINGERPRINT)
        try:
            unpacked.rename(installed)
        except OSError:
            if not installed.is_dir():
                raise
    return verified_root(installed, FINGERPRINT)
