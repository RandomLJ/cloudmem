"""Copy published history between dedicated drives, without rebinding either home."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .core import CloudMem
from .files import file_hash, read_json
from .storage import normalize_config


def _records(client):
    entries = [(note, pending) for note, pending in client.rows() + client.tombstone_rows()
               if not note.get("local_only")]
    if any(pending for _, pending in entries):
        raise ValueError("存在待发布内容，请先检查并同步")
    return {item["id"]: item for item, _ in entries}


def _check_remote(client, expected):
    visible = set(client.drive.changes())
    withdrawn = client.tombstoned_targets()
    if visible - withdrawn != set(expected):
        raise ValueError("本地与共享存储不一致，请先检查并同步")


def _copy_record(source, target, note, scratch):
    def transfer(key, digest=None, change=False):
        incoming = scratch / "incoming"
        check = scratch / "check"
        incoming.unlink(missing_ok=True)
        check.unlink(missing_ok=True)
        source.fetch(key, incoming)
        if change and read_json(incoming) != note:
            raise ValueError("源记录与索引不一致")
        actual = file_hash(incoming)
        if digest and actual != digest:
            raise ValueError("源附件校验失败")
        target.publish(key, incoming)
        target.fetch(key, check)
        if file_hash(check) != actual:
            raise ValueError("目标文件回读校验失败")

    if note.get("kind") != "tombstone":
        for attachment in note["files"]:
            transfer(attachment["key"], attachment["sha256"])
        transfer(note["wiki"])
    transfer(f"_changes/{note['id']}.json", change=True)


def copy_library(source, destination, *, apply=False):
    configs = [normalize_config(read_json(c.home / "config.json")) for c in (source, destination)]
    if source.home == destination.home or configs[0] == configs[1]:
        raise ValueError("请使用独立的目标资料库和存储位置")
    with source.sync_lock() as first, destination.sync_lock() as second:
        if not first or not second:
            raise OSError("同步进行中，请稍后重试")
        records = _records(source)
        if not records:
            raise ValueError("源资料库为空")
        _check_remote(source, records)
        existing = _records(destination)
        remote = set(destination.drive.changes())
        if remote - records.keys() or any(records.get(k) != v for k, v in existing.items()):
            raise ValueError("目标存在其他记录，请使用新的专用存储位置")
        withdrawals = sum(r.get("kind") == "tombstone" for r in records.values())
        result = {
            "source": str(source.home), "destination": str(destination.home),
            "from_provider": configs[0]["provider"], "to_provider": configs[1]["provider"],
            "versions": len(records) - withdrawals, "withdrawals": withdrawals,
            "attachments": sum(len(r.get("files", [])) for r in records.values()),
            "already_present": len(remote),
        }
        if not apply:
            return {**result, "status": "preview"}
        with TemporaryDirectory(dir=source.home) as tmp:
            scratch = Path(tmp)
            for key in remote:
                path = scratch / key
                destination.drive.fetch(f"_changes/{key}.json", path)
                if read_json(path) != records[key]:
                    raise ValueError("目标同名记录与源记录不一致")
            for note in records.values():
                _copy_record(source.drive, destination.drive, note, scratch)
        _check_remote(source, records)
        if records != _records(source) or set(destination.drive.changes()) != records.keys():
            raise ValueError("复制期间资料库发生变化，请检查两端后重试")
        destination.sync_drive(0, pull_only=True)
        if _records(destination) != records:
            raise ValueError("目标索引校验失败")
        return {**result, "status": "verified"}
