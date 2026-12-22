"""Explicit, user-confirmed transfers via China Mobile's official local component."""

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from uuid import uuid4

from .files import atomic_write, file_hash, json_bytes, read_json
from .mobile_auth import run_component
from .mobile_bundle import BUNDLE, MAX_TOTAL, export_snapshot, merge_snapshot, require_directory


class Mobile:
    def __init__(self, root: Path, home: Path, profile=None):
        self.root, self.home, self.profile = root, home.resolve(), profile
        self.staging = self.home / "mobile-transfers"

    def call(self, domain, action, *args, planning=False):
        _, reply = run_component(self.root, domain, action, self.profile, *args)
        valid = {"CONFIRMATION_REQUIRED"} if planning else {"SUCCESS"}
        if (domain, action) == ("files", "list"):
            valid.add("EMPTY")
        if reply.get("status") not in valid or not isinstance(reply.get("data"), dict):
            code = (reply.get("error") or {}).get("code") or reply.get("status")
            if not isinstance(code, str) or not re.fullmatch("[A-Z0-9_-]{1,64}", code):
                code = "FAILED"
            raise OSError(f"移动云盘 {domain}.{action} 未完成（{code}）。请核对授权和云端状态。")
        return reply

    def directory(self, folder=None):
        scope = ["--folderRef", folder] if folder else ["--rootScope", "dedicated"]
        cursor = None
        entries = []
        seen = set()
        root = None
        while True:
            extra = ["--cursor", cursor] if cursor else []
            page = self.call("files", "list", *scope, "--pageSize", "100", *extra)
            data = page["data"]
            if not folder:
                root = data["dedicatedRoot"]
                if not root.get("rootRef") or not root.get("namePath"):
                    raise ValueError("无法确认官方专属目录")
            entries.extend(data["items"])
            if page["page"].get("complete") is True:
                return root, entries
            cursor = page["page"].get("nextCursor")
            if not cursor or cursor in seen:
                raise ValueError("官方目录未列完，已停止")
            seen.add(cursor)

    def locate(self):
        root, entries = self.directory()
        folders = [n for n in entries if n.get("name") == "CloudMem"]
        if len(folders) > 1 or (folders and not folders[0].get("folderRef")):
            raise ValueError("CloudMem 目录同名冲突")
        return root, folders[0]["folderRef"] if folders else None

    def plan(self, root, action, *args, path=None, counts=None):
        payload = self.call("files", action, *args, planning=True)["data"]
        plan_id = uuid4().hex
        record = {"ref": payload["operationRef"], "hash": payload["planHash"],
                  "profile": self.profile, "action": action, "filename": path.name if path else None}
        target = root["namePath"].rstrip("/") + "/CloudMem"
        if path:
            target += "/" + path.name
        atomic_write(self.staging / (plan_id + ".json"), json_bytes(record), immutable=True)
        return {"status": "confirmation_required", "plan_id": plan_id, "action": action,
                "destination": target, "size": path.stat().st_size if path else 0, **(counts or {})}

    def confirm(self, plan_id):
        if not re.fullmatch("[a-f0-9]{32}", plan_id):
            raise ValueError("无效的计划 ID")
        record_path = self.staging / (plan_id + ".json")
        record = read_json(record_path)
        if record["profile"] != self.profile:
            raise ValueError("确认必须使用原计划的 profile")
        filename = record["filename"]
        if record["action"] == "upload":
            match = BUNDLE.fullmatch(filename)
            if not match or file_hash(self.staging / filename) != match[2]:
                raise ValueError("快照已变动，请重新生成计划")
        elif record["action"] != "mkdir":
            raise ValueError("不支持的计划类型")
        ref = record["ref"]
        confirmed = self.call("operation", "confirm", "--operation-ref", ref, "--plan-hash",
                              record["hash"], "--confirmation", "CONFIRM")["data"]
        result = self.call("operation", "execute", "--operation-ref", ref,
                           "--confirm-token", confirmed["confirmToken"])["data"]
        expected = filename or "CloudMem"
        if result.get("name") != expected or not result.get("fileRef" if filename else "folderRef"):
            raise ValueError("回执与计划不符，请核对云端，勿直接重试")
        record_path.unlink()
        if filename:
            (self.staging / filename).unlink(missing_ok=True)
        return {"status": "uploaded" if filename else "created", "name": expected}

    def transfer(self, action, client=None, library=None, filename=None):
        if action in {"push", "pull"}:
            require_directory(client)
        root, folder = self.locate()
        if action == "init":
            if not folder:
                return self.plan(root, "mkdir", "--parentRef", root["rootRef"], "--name", "CloudMem")
            return {"status": "ready", "directory": root["namePath"].rstrip("/") + "/CloudMem"}
        if not folder:
            raise ValueError("请先运行 mobile init 并确认新建目录")
        _, entries = self.directory(folder)
        files = [item for item in entries if item.get("fileRef") and BUNDLE.fullmatch(item.get("name") or "")]
        if action == "list":
            return {"snapshots": [{"name": n["name"], "size": n.get("size")} for n in files]}
        if action == "push":
            path, counts = export_snapshot(client, self.staging, library)
            if any(n["name"] == path.name for n in files):
                path.unlink(missing_ok=True)
                return {"status": "same_name_exists", "name": path.name}
            return self.plan(root, "upload", "--localFile", str(path), "--destinationRef", folder,
                             "--overwritePolicy", "reject", path=path, counts=counts)
        matches = [item for item in files if item["name"] == filename]
        if len(matches) != 1 or action != "pull":
            raise ValueError("请用 mobile list 选择唯一的 CloudMem 快照文件名")
        selected = matches[0]
        if int(selected.get("size") or 0) > MAX_TOTAL + 4 * 1024 * 1024:
            raise ValueError("快照超过大小限制")
        with TemporaryDirectory(dir=self.home) as tmp:
            result = self.call("files", "download", "--resources", json.dumps([selected["fileRef"]]),
                               "--localDirectory", tmp, "--conflictPolicy", "fail")["data"]
            item, = result["items"]
            if item["status"] != "DOWNLOADED" or item["localPath"] != filename:
                raise ValueError("下载回执不匹配")
            return {"snapshot": filename, **merge_snapshot(client, Path(tmp) / filename)}
