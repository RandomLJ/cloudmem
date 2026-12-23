"""Portable snapshots for trusted CloudMem directory libraries. No config or credentials."""

from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile, ZipInfo

from .core import CloudMem, ID, MAX_ATTACHMENT
from .files import atomic_write, component, file_hash, json_bytes, read_json
from .providers.directory import DirectoryDrive

MAX_TOTAL = 512 * 1024 * 1024
MAX_FILES = 10000
BUNDLE = re.compile(r"CloudMem-([a-zA-Z0-9_]{1,32})-([0-9a-f]{64})\.zip")


def require_directory(client):
    if not isinstance(client.drive, DirectoryDrive):
        raise ValueError("移动云盘快照仅适用于本地目录后端，请使用独立 --home")


def export_snapshot(client, folder, library):
    require_directory(client)
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", library):
        raise ValueError("库名须为 1–32 个字母、数字或下划线")
    folder.mkdir(parents=True, exist_ok=True)
    with client.sync_lock() as acquired, TemporaryDirectory(dir=folder) as scratch:
        if not acquired:
            raise OSError("同步进行中，请稍后重试")
        client.sync_drive(0)
        rows = [row for row in client.rows() if not row[0].get("local_only")]
        markers = [row for row in client.tombstone_rows() if not row[0].get("local_only")]
        if not rows and not markers:
            raise ValueError("资料库为空")
        tmp = Path(scratch) / "snapshot.zip"
        total = 0
        blobs = set()
        with ZipFile(tmp, "w") as archive:
            for record, pending in sorted(rows + markers, key=lambda r: r[0]["id"]):
                if pending:
                    raise ValueError("存在尚未发布的记录，请重新生成快照")
                data = json_bytes(record)
                total += len(data)
                archive.writestr(ZipInfo(record["id"] + ".json"), data)
                for item in record.get("files", []):
                    digest = item["sha256"]
                    if digest in blobs:
                        continue
                    path = client.drive.path(item["key"])
                    if path.stat().st_size > MAX_ATTACHMENT or total + path.stat().st_size > MAX_TOTAL:
                        raise ValueError("快照超过大小限制")
                    content = path.read_bytes()
                    if sha256(content).hexdigest() != digest:
                        raise ValueError("本地附件内容与索引不匹配")
                    archive.writestr(ZipInfo(digest + ".blob"), content)
                    total += len(content)
                    blobs.add(digest)
            if total > MAX_TOTAL or len(archive.infolist()) > MAX_FILES:
                raise ValueError("快照过大，请拆分资料库")
        target = folder / f"CloudMem-{library}-{file_hash(tmp)}.zip"
        atomic_write(target, tmp, immutable=True)
        return target, {"records": len(rows), "withdrawals": len(markers), "blobs": len(blobs)}


def unpack_checked(path, root):
    match = BUNDLE.fullmatch(path.name)
    if not match or file_hash(path) != match[2]:
        raise ValueError("移动云盘快照文件名或内容校验失败")
    drive = DirectoryDrive(root / "incoming")
    check = CloudMem(root / "verify", drive)
    records = {}
    try:
        with ZipFile(path) as z:
            entries = z.infolist()
            if (len(entries) > MAX_FILES or len(set(z.namelist())) != len(entries)
                    or sum(e.file_size for e in entries) > MAX_TOTAL):
                raise ValueError("快照重复或超过大小限制")
            for entry in entries:
                name = entry.filename
                if re.fullmatch(r"[0-9a-f]{64}\.blob", name):
                    if entry.file_size > MAX_ATTACHMENT:
                        raise ValueError("附件过大")
                    continue
                if not name.endswith(".json") or not ID.fullmatch(name[:-5]) or entry.file_size > 65536:
                    raise ValueError("无效的快照条目")
                change = drive.path("_changes/" + name)
                atomic_write(change, z.read(entry))
                records[name[:-5]] = read_json(change)
            if not records:
                raise ValueError("快照中没有记录")
            check.sync(pull_only=True)
            rows = check.rows()
            if len(rows) + len(check.tombstone_rows()) != len(records):
                raise ValueError("快照包含已撤回的记录")
            for note, _ in rows:
                topic, key = note["topic"], note["id"]
                if component(topic) != topic or note["wiki"] != (
                        f"主题/{topic}/说明/{note['date'][:10]}-{key}-{component(note['title'], 55)}.md"):
                    raise ValueError("快照中的说明路径不匹配")
                atomic_write(drive.path(note["wiki"]), check.markdown(note).encode("utf-8"))
                for index, item in enumerate(note["files"]):
                    if item["key"] != f"主题/{topic}/文件/{key}-{index}-{item['name']}":
                        raise ValueError("快照中的附件路径不匹配")
                    target = drive.path(item["key"])
                    atomic_write(target, z.read(item["sha256"] + ".blob"))
                    if file_hash(target) != item["sha256"]:
                        raise ValueError("附件校验失败")
    except (BadZipFile, KeyError, RuntimeError, NotImplementedError) as error:
        raise ValueError("移动云盘快照损坏或缺少附件") from error
    return drive, records


def merge_snapshot(client, path):
    require_directory(client)
    with TemporaryDirectory(dir=client.home) as scratch, client.sync_lock() as acquired:
        if not acquired:
            raise OSError("同步进行中，请稍后重试")
        drive, records = unpack_checked(path, Path(scratch))
        client.sync_drive(0)
        withdrawn = client.tombstoned_targets()
        known = {r["id"]: r for r, _ in client.rows() + client.tombstone_rows()}
        for key in records.keys() & known.keys():
            if records[key] != known[key]:
                raise ValueError("同一条记录的内容不一致，已停止合并")
        for key, record in records.items():
            if key in withdrawn or key in known:
                continue
            if record.get("kind") != "tombstone":
                for storage_key in [record["wiki"], *(f["key"] for f in record["files"])]:
                    client.drive.publish(storage_key, drive.path(storage_key))
            change = "_changes/" + key + ".json"
            client.drive.publish(change, drive.path(change))
        return client.sync_drive(0)
