"""Storage contract for built-in and third-party providers."""

from importlib import import_module
from importlib.metadata import entry_points
from pathlib import Path
import re
from typing import Iterable, Protocol, runtime_checkable

from .files import component


CHANGE_ID = re.compile(r"[0-9a-f]{24}")
ENTRY_POINT_GROUP = "cloudmem.drives"
_BUILTINS = {"directory", "command", "webdav"}


@runtime_checkable
class Drive(Protocol):
    def publish(self, key: str, path: Path) -> None:
        """Publish an immutable file. A retry with identical bytes succeeds."""
        ...

    def changes(self) -> Iterable[str]:
        """Return the IDs of complete records in the _changes directory."""
        ...

    def fetch(self, key: str, target: Path) -> None:
        """Download a file to a caller-supplied local path."""
        ...


def key_parts(key: str) -> list[str]:
    parts = key.split("/")
    if any(component(part, 160) != part for part in parts):
        raise ValueError("无效的存储路径")
    return parts


def normalize_config(config: dict) -> dict:
    if not isinstance(config, dict):
        raise ValueError("后端配置必须是 JSON 对象")
    if set(config) == {"directory"}:
        return {"provider": "directory", "options": {"root": config["directory"]}}
    if set(config) == {"command"}:
        return {"provider": "command", "options": {"argv": config["command"]}}
    if set(config) != {"provider", "options"} or not isinstance(config["provider"], str) or not isinstance(config["options"], dict):
        raise ValueError("配置需要 provider 名称和 options 对象")
    return config


def _installed_drives():
    return entry_points(group=ENTRY_POINT_GROUP)


def available_drives() -> list[str]:
    return sorted(_BUILTINS | {entry.name for entry in _installed_drives()})


def load_drive(config: dict) -> Drive:
    config = normalize_config(config)
    name = config["provider"]
    if name in _BUILTINS:
        factory = import_module(f".providers.{name}", __package__).create
    else:
        matches = [entry for entry in _installed_drives() if entry.name == name]
        if len(matches) != 1:
            raise ValueError(f"云盘适配器未安装或重名：{name}")
        factory = matches[0].load()
    drive = factory(config["options"])
    if not isinstance(drive, Drive):
        raise TypeError("适配器需要实现 publish、changes 和 fetch")
    return drive
