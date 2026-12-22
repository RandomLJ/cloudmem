"""Build a personal ChatGPT desktop marketplace for the installed CloudMem."""

from pathlib import Path

from .agent_plugin import PLUGIN_VERSION, mcp_entry, write_bundle
from .files import json_bytes


def create_marketplace(destination: Path, home: Path, artifact_directory: Path | None = None):
    destination = destination.resolve()
    mcp = mcp_entry(home, writable=True, artifact_directory=artifact_directory)
    mcp["$schema"] = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
    mcp["mcpServers"]["cloudmem"]["type"] = "stdio"
    manifest = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": "cloudmem",
        "version": PLUGIN_VERSION,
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
    write_bundle(destination, {name: json_bytes(data) + b"\n" for name, data in entries.items()})
    return {"marketplace": str(destination), "plugin": str(destination / "plugins" / "cloudmem")}
