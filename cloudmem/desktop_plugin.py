"""Build a personal ChatGPT desktop marketplace for the installed CloudMem."""

from pathlib import Path
import sys

from . import __version__
from .files import atomic_write, json_bytes


def create_marketplace(destination: Path, home: Path, artifact_directory: Path | None = None):
    destination, home = destination.resolve(), home.resolve()
    if not (home / "config.json").is_file():
        raise ValueError("请先初始化所选的 CloudMem 资料库")
    release = __version__
    args = ["-m", "cloudmem", "--home", str(home), "mcp"]
    if artifact_directory:
        directory = artifact_directory.resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("附件目录必须是已存在的目录")
        args.extend(["--artifact-directory", str(directory)])
    manifest = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": "cloudmem",
        "version": release,
        "description": "Find, save, and sync a user-owned CloudMem notebook.",
        "extensions": {"com.openai": {
            "requires_local_executor": True,
            "interface": {
                "displayName": "CloudMem",
                "shortDescription": "Search and save your CloudMem notes.",
                "category": "Productivity",
                "capabilities": ["Read", "Write"],
            },
        }},
    }
    mcp = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
        "mcpServers": {"cloudmem": {"type": "stdio", "command": sys.executable, "args": args}},
    }
    marketplace = {
        "name": "cloudmem-local",
        "interface": {"displayName": "CloudMem Local"},
        "plugins": [{
            "name": "cloudmem",
            "source": {"source": "local", "path": "./plugins/cloudmem"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": "Productivity",
        }],
    }
    entries = {
        "plugins/cloudmem/plugin.json": manifest,
        "plugins/cloudmem/mcp.json": mcp,
        ".agents/plugins/marketplace.json": marketplace,
    }
    # Never overwrite an existing marketplace or a hand-edited plugin.
    for name, data in entries.items():
        path = destination / name
        contents = json_bytes(data) + b"\n"
        if path.exists() and path.read_bytes() != contents:
            raise ValueError(f"目标 {name} 已有不同的配置，请使用新目录")
    for name, data in entries.items():
        atomic_write(destination / name, json_bytes(data) + b"\n")
    return {"marketplace": str(destination), "plugin": str(destination / "plugins" / "cloudmem")}
