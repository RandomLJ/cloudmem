# CloudMem

**Pick up a project in another AI client.**

[简体中文](README.zh-CN.md) · [Agent setup](docs/agents.md) · [Test results](docs/validation.md) · [MIT](LICENSE)

CloudMem keeps project updates, decisions, lessons, preferences and files in a local SQLite library. Agree on an event schedule with one agent, open the project in another, and ask when volunteers should arrive. The second agent can retrieve the saved plan and its source.

## Start from a checkout

Use an activated Python 3.10+ virtual environment in the repository root. These commands target the development version. [Version 0.6.0](https://github.com/RandomLJ/cloudmem/releases/tag/v0.6.0) uses [manual setup](docs/agents.md).

```sh
python -m pip install ".[mcp,dsh]"
cloudmem connect
```

Review the clients and permissions before accepting. Restart connected clients and open a fresh session. Preview with `cloudmem connect --dry-run` or select one client with a command such as `cloudmem connect claude`.

| Client | Install target | Integration |
| --- | --- | --- |
| CLI, local dashboard, Codex | `.` | Standard library only. Codex uses a CLI skill |
| DeepSeek Harness | `".[dsh]"` | Native turn plugin |
| Antigravity, Claude Code | `".[mcp]"` | Writable MCP tools and turn hooks |
| Cursor, Gemini CLI | `".[mcp]"` | Writable MCP tools, plus a rule file for Cursor |

The readiness check inspects local configuration and exercises the database and search. Host loading and model calls depend on the client. See [ChatGPT desktop](docs/chatgpt-desktop.md) or the [agent guide](docs/agents.md) for other integrations.

## Try a disposable library

Run `python -m cloudmem ui --demo` from the checkout with no extra dependencies or model account. The dashboard is in Chinese. Open **待处理冲突**, select **处理冲突**, save a final schedule and inspect **全部版本**. Ctrl+C stops the demo and clears its temporary data.

![Compare two versions of a podcast schedule in the local dashboard](docs/dashboard.png)

## Everyday use

New libraries save automatic suggestions locally as drafts. Agents can miss things. To capture a specific decision yourself, run the following commands.

```sh
cloudmem remember "Doors open at 10. Volunteers arrive 20 minutes early." --topic Aurora --title "Event schedule"
cloudmem recall "Event schedule"
```

- Use up to 1,000 characters and repeat `--attach` for up to five files. Shell history may retain CLI arguments.
- Open `cloudmem ui` to inspect, correct or remove memories. Keep the private link to yourself. Run `cloudmem ui --stop` to stop the background service.
- Use `cloudmem pause` and `cloudmem resume` to control automatic memory and sync. Explicit tools remain available.

## Optional sharing

Run `cloudmem connect --directory "dedicated-shared-folder"` on each device. Approving the switch from the default local library publishes eligible history and attachments. Use separate local homes. Never sync the home directory itself. Your drive software handles transport. Use `cloudmem sync --pull-only` to fetch changes or `cloudmem sync` to publish the pending queue first.

- Project restrictions apply to matching topics. Previously shared copies can persist. On turn-hook clients, “don't record this chat” mutes automatic memory across the library for two hours. Use `cloudmem pause` for longer sessions.
- Storage is plaintext. Recalled data can reach the active model. Filters can miss credentials, especially in attachments. Use separate homes and storage roots for separate trust boundaries. See [Security](SECURITY.md).

[WebDAV](docs/webdav-validation.md) · [China Mobile snapshots](docs/china-mobile.md) · [Migration](docs/migration.md) · [Upgrades](docs/upgrading.md) · [Contributing](CONTRIBUTING.md)
