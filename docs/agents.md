# Agent handoff

## Choose an interface

For agents with a terminal, install the package with `python -m pip install .` from a checkout in an activated virtual environment. Use `cloudmem setup` once and `cloudmem doctor` to check the home, interpreter, installation type and optional MCP dependency. No running Web UI is required.

Generate a CLI-only skill with `cloudmem agent-plugin --cli-only --out .agents/skills/cloudmem`. Choose a skill directory that the host loads. This writes only `SKILL.md`, with absolute paths for the current machine. Regenerate it after changing interpreters or moving libraries. Its default read-only instructions are guidance for the agent. Shell permissions are enforced by the host.

## Install a user-level MCP server

Install `python -m pip install ".[mcp]"` from a checkout. The older `desktop` extra is an alias for MCP. These paths follow the [Antigravity](https://antigravity.google/docs/settings/), [Cursor](https://cursor.com/guides/coding-agent-mcp) and [Gemini CLI](https://geminicli.com/docs/tools/mcp-server/) configuration guides.

| Client | Run once | Configuration |
| --- | --- | --- |
| Antigravity | `cloudmem agent-install antigravity` | `~/.gemini/config/mcp_config.json` |
| Cursor | `cloudmem agent-install cursor` | `~/.cursor/mcp.json` |
| Gemini CLI | `cloudmem agent-install gemini` | `~/.gemini/settings.json` |

You can pass several client names in one command. All targets are checked for conflicts before writing. A later I/O failure can leave some clients configured. Rerun the same command after resolving the error.

~~~sh
cloudmem agent-install cursor gemini --dry-run
cloudmem agent-install cursor gemini
cloudmem agent-status
cloudmem agent-status cursor --verify
~~~

A preview works without MCP and reports the dependency command if missing. Status checks configuration without executing client-provided commands. Verification starts a fresh read-only stdio server with the current interpreter and checks its tool list. With a named client the configured Python and library must also match. A successful probe does not demonstrate that the host loaded the tools. Restart it and confirm inside the client.

Close the client before editing settings. Back up custom settings privately. The installer reformats strict JSON, preserves other keys and refuses ambiguous or conflicting entries. Use `--dry-run` to preview the target. On first install the default library is created if needed. Reopen the client, approve the server if prompted, and check for `recall` and `read_record`. Installation does not enable automatic recall or conversation recording.

Use `cloudmem agent-uninstall cursor` to remove a matching entry. To change libraries or permissions, uninstall with the original Python, home and flags, then reinstall. For example, `cloudmem --home ./work agent-install cursor --writable` grants save, sync **and deletion**. File access also requires `--artifact-directory` with an existing directory. User-level settings apply to all workspaces. For project-specific use, copy just the output of `mcp-config` into private project settings. Keep absolute paths out of Git.

For [ChatGPT desktop Work](chatgpt-desktop.md), generate a local marketplace and approve it in the host. For DSH use `cloudmem setup` followed by `cloudmem dsh-install --profile desktop` if your profile is named desktop. DSH can publish automatically. Use a disposable home for the walkthrough below.

Use a fresh directory outside the repository for this walkthrough. Install CloudMem from the source root first with `python -m pip install ".[mcp,dsh]"`. Make the same Python available to each client.

## Two independent indexes

Run these commands in the walkthrough directory. Use absolute paths when agents work in different directories.

```sh
cloudmem --home ./a setup --directory ./shared
cloudmem --home ./b setup --directory ./shared
cloudmem --home ./a dsh-patch --out ./overlay.json
dsh headless --patch ./overlay.json "Use cloudmem_remember to save topic Aurora, title Launch plan, state confirmed, summary Build CM-826 at 19:42 UTC. Publish with cloudmem_sync."
```

The patch is temporary. Check that the CLI can see your configured DSH account. To install persistently, see [DSH instructions](../README.zh-CN.md). Only grant write access to a trusted agent.

## Antigravity desktop

Open a fresh conversation. Ask the agent to use its terminal in the walkthrough directory and run

```sh
python -m cloudmem --home ./b recall Aurora --refresh
```

Ask it to create `reply.json` as UTF-8 with topic Aurora, title QA handoff, state confirmed, source Antigravity and a summary containing the retrieved build and time plus a QA code of its choice. Check the requested commands before approving them.

```sh
python -m cloudmem --home ./b remember --file reply.json
python -m cloudmem --home ./b sync
```

Back in a new DSH session, leave the expected code out of the prompt.

```sh
dsh headless --patch ./overlay.json "Only use cloudmem_recall with refresh true for QA handoff. Report the QA code, time, build and source."
cloudmem --home ./a ui
```

Inspect **当前记忆** in the UI. **刷新** reloads the local index. **同步资料库** publishes pending items and pulls remote changes. If either agent cannot run tools, diagnose with `cloudmem --home ./b doctor --check-sync`. A successful direct CLI call alone does not verify a host integration.

## Antigravity CLI

The same handoff works in [print mode](https://antigravity.google/docs/cli/headless/) with an authenticated CLI. Use a dedicated directory. Allow only the exact recall, remember and sync commands and the reply file for the session. Before relying on the result, inspect the published records from a second home. An agent process may exit successfully even when a tool was denied. Ask the receiving agent to return the literal source, title and summary fields.

## MCP stdio and open `SKILL.md` plugin

```sh
cloudmem --home ./b mcp-config
cloudmem --home ./b mcp-config --writable --artifact-directory ./artifacts
cloudmem --home ./b agent-plugin --out ./cloudmem-plugin
cloudmem --home ./b agent-plugin --out ./cloudmem-plugin-rw --writable --artifact-directory ./artifacts
```

Choose **one** output mode. For MCP-only hosts, merge `mcp-config` into the client's server configuration without replacing other entries. For hosts that support open plugin bundles and `SKILL.md` (such as Antigravity `~/.gemini/config/plugins/cloudmem`, or copying `skills/cloudmem/SKILL.md` into `.agents/skills/cloudmem/` for Claude Code, Codex, Cursor, or Gemini CLI), generate an `agent-plugin` bundle. Read-only exposes `recall` and `read_record`. Writable adds `remember`, `sync` and `forget`, plus `download_attachment` when `--artifact-directory` is set.

Explicit `recall` returns up to 3 distinct matching decisions by default (pass `--limit 1..10` on the CLI or `limit` in MCP/DSH tools). Use `cloudmem --home ./b list [--topic Aurora]` to browse active decisions and topics when keyword phrasing misses.

Ask for recall with refresh when you need the latest shared record. If freshness indicates a failure, the answer may use cached records. MCP remember queues locally, sync publishes all pending changes, and forget attempts to sync immediately. Search results have a size budget. When a conflict is flagged, open the dashboard to inspect every version before choosing a resolution.

For two machines, replace the shared directory with the same dedicated [WebDAV collection](webdav-validation.md) and initialize separate local homes. Do not copy an index between devices.
