# CloudMem

[![Tests](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml) · [Latest release](https://github.com/RandomLJ/cloudmem/releases/latest) · Python 3.10+ · [MIT](LICENSE)

**Switch AI agents. Keep your work.** Save a project decision in one assistant and recall it in another. Review earlier versions and manage notes and files on your computer.

[Try the interactive demo](https://randomlj.github.io/cloudmem/) · [Install](#install-cloudmem-10) · [Watch the one-minute handoff (Chinese)](https://randomlj.github.io/cloudmem/#video) · [简体中文](README.zh-CN.md)

[![Simulated handoff of a retry delay from DeepSeek Harness to a fresh Antigravity chat](docs/handoff.gif)](https://randomlj.github.io/cloudmem/)

**Tested on 1.0.1.** DeepSeek Harness saved a 17-second retry delay to avoid duplicate billing. A fresh Antigravity chat retrieved the delay, the reason and the pending timeout tests. Both assistants were explicitly asked to use CloudMem on one PC. [Test notes](docs/validation.md)

Connect Codex, Claude Code, Cursor, Gemini CLI, Antigravity or DeepSeek Harness. Start on one computer without cloud storage. Local SQLite data is plaintext and recalled content may reach your model. Try fictional data first.

## Install CloudMem 1.0

Download [install.py](https://github.com/RandomLJ/cloudmem/releases/download/v1.0.1/install.py) and run it with Python 3.10 or later.

```sh
python install.py --dashboard
```

The installer verifies the release wheel and creates a private Python environment with the MCP and DSH dependencies. It prints the full path to the CLI. Use that path in place of `cloudmem` below if the environment is not active. [Installation options and a prompt for your AI assistant](docs/install.md).

1. Under **AI assistants**, select one client, review permissions and confirm. Restart it.
2. Say “Use CloudMem to remember I arrive Saturday at 9:40.”
3. In a new chat or another connected assistant, ask “Check CloudMem. When do I arrive?” Verify **9:40** against the saved note.

[Try a coding exercise](examples/agent-handoff/) · [Share your result](https://github.com/RandomLJ/cloudmem/issues/new?template=first-handoff.md)

For a source checkout, activate a Python 3.10+ virtual environment and run `python -m pip install ".[mcp,dsh]"`, then `cloudmem ui`. To preview client setup in the terminal run `cloudmem connect --dry-run`.

| Client | Install target | Integration |
| --- | --- | --- |
| CLI, local dashboard, Codex | `.` | Standard library only. Codex uses a CLI skill |
| DeepSeek Harness | `".[dsh]"` | Native turn plugin |
| Antigravity, Claude Code | `".[mcp]"` | Writable MCP tools and turn hooks |
| Cursor, Gemini CLI | `".[mcp]"` | Writable MCP tools, plus a rule file for Cursor |

The readiness check inspects local configuration and exercises the database and search. Host loading and model calls depend on the client. See [ChatGPT desktop](docs/chatgpt-desktop.md) or the [agent guide](docs/agents.md) for other integrations.

## Try a disposable library

Run `python -m cloudmem ui --demo` from the checkout with no extra dependencies or model account. Choose **EN** for English, open **Conflicts**, select **Resolve conflicts**, save a final schedule and inspect **All versions**. Ctrl+C stops the demo and clears its temporary data.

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
