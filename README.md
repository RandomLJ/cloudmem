# CloudMem

**Switch agents without losing the decisions behind your work.**

[简体中文](README.zh-CN.md) · [Agent setup](docs/agents.md) · [Test results](docs/validation.md) · [MIT](LICENSE)

[Download v0.6.0](https://github.com/RandomLJ/cloudmem/releases/tag/v0.6.0) or install directly with Python 3.10+ in a virtual environment.

```sh
python -m pip install "cloudmem @ https://github.com/RandomLJ/cloudmem/archive/refs/tags/v0.6.0.zip"
cloudmem ui --demo
```

The CLI and dashboard use only the Python standard library. For MCP, replace `cloudmem @` with `cloudmem[desktop] @` in the install command. For DeepSeek Harness, use `cloudmem[dsh] @`.

DeepSeek Harness recorded a build number and a release window. Antigravity picked them up in a fresh session and added its own QA code. A new DeepSeek session found all three. [See the round trip](docs/validation.md) using two clients on one computer.

When two agents revise the same decision, you get to choose the final version.

![The local dashboard shows two conflicting podcast schedules with their sources and earlier versions. Demo data, Chinese UI.](docs/dashboard.png)

## Try a conflict in one command

From a source checkout with Python 3.10+ run

```sh
python -m cloudmem ui --demo
```

No account, API key or external database is needed. The interface is currently in Chinese. Select **待处理冲突** (conflicts), choose **处理冲突** (resolve), enter the final schedule and save. Check **全部版本** (all versions) to see what changed. The temporary library disappears when you stop the server with Ctrl+C.

Prefer the terminal? Run `python examples/demo.py` to simulate two clients revising one decision.

## Desktop and updates (current checkout, unreleased)

Run `cloudmem ui` to start or reopen the background dashboard. Use `cloudmem ui --status` or `cloudmem ui --stop` to manage it. Use `--foreground` for a terminal session. The demo stays in the foreground. Windows desktop builds include the tray and Python. For a Windows virtual environment install `.[tray]` to enable the tray.

Check GitHub with `cloudmem update --check`. Use **设置与更新** or `cloudmem update` to install in a dedicated virtual environment or desktop build. Source checkouts and system Python support checks only. The first upgrade from 0.6.0 is manual. See [upgrades and recovery](docs/upgrading.md).

## Quick capture from the current checkout (unreleased)

```sh
python -m cloudmem remember "Friday at 8 pm" --topic Aurora --title "Launch window"
python -m cloudmem recall "Launch window"
python -m cloudmem ui
```

Direct text capture initializes a missing library and queues a confirmed note locally. With only `remember "text"`, the topic defaults to `随记` and the title to the first 40 characters of the first line. Notes allow 440 characters. Repeat `--attach ./brief.md` for up to five files. Find a file by name or stem with `recall brief.md` or `recall brief`. Shell history may retain arguments. Use the dashboard for private text.

In the dashboard, press `/` to search across fields with space-separated terms or paste a record ID. Copy a handoff with sources and IDs, including all competing versions for an unresolved decision. Pick a version to edit and save with Ctrl or Cmd + Enter. **仅拉取** applies remote changes, including withdrawals, without publishing local edits.

## Start your own library

```sh
python -m pip install .
cloudmem ui
```

The first launch sets up a local library in `~/.cloudmem`. Existing configurations are reused. Keep the private startup URL to yourself. For a headless setup, use `cloudmem setup`. To check sync status, run `cloudmem doctor --check-sync`.

- **Keep the evidence.** Archive readable Markdown and original files alongside summaries, sources and version links. CloudMem indexes its change records. Editing the exported Markdown directly will not update the index.
- **Review what changed.** Search, compare revisions, merge competing decisions and withdraw records. A conflict means multiple active confirmed or verified records with exactly the same topic and title.
- **Control where it lives.** Each client maintains its own SQLite index and queue. Sync through a shared directory or [WebDAV](docs/webdav-validation.md). Full sync publishes the entire queue before pulling changes. Use `cloudmem sync --pull-only` to refresh without publishing.
- **Keep projects apart.** Use a distinct `--home` and a distinct storage root for each space. Topics are labels, not permissions. See [data boundaries](SECURITY.md).

### China Mobile Cloud Drive

The optional [mobile connector](docs/china-mobile.md) transfers full snapshots of a directory library with explicit write confirmation. Connected agents use the local library. The official component uses its generic host identity, not a separately registered CloudMem app. Remote snapshots are unencrypted and older copies survive local withdrawals. A regular sync does not upload a mobile snapshot.

## Connect an agent

After installing the desktop extra, choose **one** user-level command. Each reuses the default library or creates it on first use. Restart the host and approve the server if prompted.

```sh
cloudmem agent-install antigravity
cloudmem agent-install cursor
cloudmem agent-install gemini
```

These commands configure read-only MCP tools. Use `--dry-run` to preview. See [permissions, removal and other hosts](docs/agents.md). For a different storage provider, [copy and verify your library](docs/migration.md) before switching clients.

| Client | Entry point | Coverage |
| --- | --- | --- |
| DeepSeek Harness | Native plugin and tools | Headless 0.3.0-rc.4 round trip |
| Antigravity | MCP, skill bundle or CLI | CLI and workspace MCP handoffs tested |
| Cursor and Gemini CLI | User MCP settings | Configuration tests only |
| MCP & `SKILL.md` clients | Local stdio + portable `SKILL.md` | Read-only default or writable tools |
| ChatGPT desktop Work | [Local plugin generator](docs/chatgpt-desktop.md) | Plugin files and local protocol tested. Account installation unverified |

```sh
python -m pip install ".[desktop]"
cloudmem setup
cloudmem mcp-config
cloudmem agent-plugin --out ./cloudmem-plugin
```

Merge the printed MCP entry into a compatible MCP client, or point an open plugin/skill host (such as Antigravity `~/.gemini/config/plugins/cloudmem` or `.agents/skills/`) at the generated bundle. Both default to read-only recall and record reading. Add `--writable` only for trusted clients. [Agent recipes and a two-client walkthrough](docs/agents.md).

## Scope of this release

CloudMem is designed for one person and trusted clients. Retrieval uses keywords and Chinese character pairs. It doesn't import private chat histories or automatically capture every conversation. Availability of automatic recall depends on the host. Sync runs on request or through an integration. No hosted service, continuous background replication or multi-user access control is included.

Coming next, we want to measure recall quality on real tasks, add English UI copy and test more client and storage combinations. [Contributions](CONTRIBUTING.md) with reproducible examples are welcome.

[Storage adapters](docs/providers.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)
