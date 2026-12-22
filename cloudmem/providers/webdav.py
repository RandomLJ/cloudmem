"""WebDAV adapter for a user-configured dedicated collection."""

from base64 import b64encode
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from ..files import atomic_write, file_hash
from ..storage import CHANGE_ID, key_parts


MAX_LIST_BYTES = 16 * 1024 * 1024
DAV = {"d": "DAV:"}
PROPFIND = b'<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def create(options):
    return WebDavDrive(options)


class WebDavDrive:
    def __init__(self, options):
        base = options.get("url")
        if not isinstance(base, str):
            raise ValueError("webdav 需要 url")
        parsed = urlsplit(base)
        local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if ((parsed.scheme != "https" and not local_http) or not parsed.hostname
                or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError("WebDAV URL 必须是无内嵌凭证的 HTTPS 目录")
        if any(part in {".", ".."} for part in unquote(parsed.path).split("/")):
            raise ValueError("WebDAV URL 不能包含目录跳转")
        self.base = base.rstrip("/") + "/"
        self.opener = build_opener(NoRedirect())
        self.known_folders = set()
        username_env, password_env = options.get("username_env"), options.get("password_env")
        if (username_env, password_env) != (None, None):
            if local_http or not all(isinstance(name, str) and name for name in (username_env, password_env)):
                raise ValueError("WebDAV 认证需要 HTTPS，以及两个环境变量名称")
            self.username_env = username_env
            self.password_env = password_env
        else:
            self.username_env = self.password_env = None

    def url(self, key):
        key_parts(key.rstrip("/"))
        return self.base + quote(key, safe="/")

    @contextmanager
    def request(self, method, key, *, data=None, headers=None, allowed=()):
        request_headers = dict(headers or {})
        if self.username_env:
            username = os.environ.get(self.username_env)
            password = os.environ.get(self.password_env)
            if not username or password is None:
                raise OSError("WebDAV 认证环境变量尚未配置")
            token = b64encode(f"{username}:{password}".encode()).decode("ascii")
            request_headers["Authorization"] = f"Basic {token}"
        request = Request(self.url(key), data=data, headers=request_headers, method=method)
        try:
            response = self.opener.open(request, timeout=30)
        except HTTPError as error:
            if error.code not in allowed:
                error.close()
                raise OSError(f"WebDAV {method} 请求失败（HTTP {error.code}）") from None
            response = error
        with response:
            yield response

    def publish(self, key, path):
        folders = key_parts(key)[:-1]
        for length in range(1, len(folders) + 1):
            folder = "/".join(folders[:length]) + "/"
            if folder not in self.known_folders:
                with self.request("MKCOL", folder, allowed=(405,)):
                    pass
                self.known_folders.add(folder)
        headers = {"If-None-Match": "*", "Content-Length": str(path.stat().st_size),
                   "Content-Type": "application/octet-stream"}
        with path.open("rb") as source, self.request("PUT", key, data=source, headers=headers, allowed=(412,)) as response:
            conflict = response.code == 412
        if conflict:
            digest = hashlib.sha256()
            with self.request("GET", key) as response:
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != file_hash(path):
                raise OSError("WebDAV 已存在同名文件，但内容不同")

    def changes(self):
        key = "_changes/"
        with self.request("PROPFIND", key, data=PROPFIND, allowed=(404,),
                          headers={"Depth": "1", "Content-Type": "application/xml"}) as response:
            if response.code == 404:
                return []
            if response.code != 207:
                raise OSError("WebDAV 未返回目录清单")
            xml = response.read(MAX_LIST_BYTES + 1)
        if len(xml) > MAX_LIST_BYTES:
            raise OSError("WebDAV 变更目录清单超过大小限制")
        prefix = unquote(urlsplit(self.url(key)).path).rstrip("/") + "/"
        ids = set()
        try:
            entries = ElementTree.fromstring(xml).findall("d:response/d:href", DAV)
        except ElementTree.ParseError:
            raise OSError("WebDAV 目录清单解析失败") from None
        for entry in entries:
            path = unquote(urlsplit(entry.text or "").path)
            if path.startswith(prefix):
                tail = path[len(prefix):]
                if tail.endswith(".json") and CHANGE_ID.fullmatch(tail[:-5]):
                    ids.add(tail[:-5])
        return sorted(ids)

    def fetch(self, key, target):
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as scratch:
            staged = Path(scratch) / "data"
            with self.request("GET", key) as response, staged.open("wb") as file:
                shutil.copyfileobj(response, file)
            atomic_write(target, staged)

    def remove(self, key):
        with self.request("DELETE", key, allowed=(404,)):
            pass
