# CloudMem

[![Tests](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml) · [Latest release](https://github.com/RandomLJ/cloudmem/releases/latest) · Python 3.10+ · [MIT](LICENSE)

**Switch AI agents. Keep your work.** Save a project decision in one assistant and recall it in another. Review earlier versions and manage notes and files on your computer.

[Try the interactive demo](https://randomlj.github.io/cloudmem/) · [Install](#install-cloudmem) · [Watch the one-minute handoff (Chinese)](https://randomlj.github.io/cloudmem/#video) · [简体中文](README.zh-CN.md)

[![Simulated handoff of a retry delay from DeepSeek Harness to a fresh Antigravity chat](docs/handoff.gif)](https://randomlj.github.io/cloudmem/)

**Two decisions and three open tasks in about half the context.** In a project with repetitive daily reports, DeepSeek Harness listed all five items in both tests of the development build. Version 1.1.0 listed two. The CloudMem context dropped from 1,002 to 493–496 tokens. With 12 distinct items, both builds surfaced only five. [Results and reproducible examples](docs/validation.md)

**What if two assistants change the same plan?** One moves a podcast release to Saturday, the other to Sunday. After sync, CloudMem shows both answers. Once you confirm Sunday at 9 pm and the other copy syncs, an older form can no longer overwrite your decision. [Listed in Awesome Agent Memory](https://github.com/tfatykhov/awesome-agent-memory/pull/79).

<details>
<summary>Reproduce the conflict offline with Python 3.10+</summary>

From the repository root, run `python examples/demo.py --lang en`. The [example](examples/demo.py) uses two temporary stores and a shared folder on one computer. No model, account or extra packages required. To resolve a conflict yourself, [open the demo dashboard](#try-a-disposable-library).

</details>

## Install CloudMem

Start on one computer with Codex, Claude Code, Cursor, Gemini CLI, Antigravity or DeepSeek Harness. Local SQLite data is plaintext and recalled content may reach your model. Try fictional data first.

Download [install.py](https://github.com/RandomLJ/cloudmem/releases/latest/download/install.py) and run it with Python 3.10 or later.

```sh
python install.py --dashboard
```

The installer verifies the release wheel and creates a private Python environment with the MCP and DSH dependencies. It prints the full path to the CLI. Use that path in place of `cloudmem` below if the environment is not active. [Installation options and a prompt for your AI assistant](docs/install.md).

1. Under **AI assistants**, select one client, review permissions and confirm. Restart it.
2. Say “Use CloudMem to remember I arrive Saturday at 9:40.”
3. In a new chat or another connected assistant, ask “Check CloudMem. When do I arrive?” Verify **9:40** against the saved note.

[Try a coding exercise](examples/agent-handoff/) · [Share your result](https://github.com/RandomLJ/cloudmem/issues/new?template=first-handoff.md)

<details>
<summary>Install from source and compare client integrations</summary>

Activate a Python 3.10+ virtual environment and run `python -m pip install ".[mcp,dsh]"`, then `cloudmem ui`. Preview client setup with `cloudmem connect --dry-run`.

| Client | Install target | Integration |
| --- | --- | --- |
| CLI, local dashboard, Codex | `.` | Standard library only. Codex uses a CLI skill |
| DeepSeek Harness | `".[dsh]"` | Native turn plugin |
| Antigravity, Claude Code | `".[mcp]"` | Writable MCP tools and turn hooks |
| Cursor, Gemini CLI | `".[mcp]"` | Writable MCP tools, plus a rule file for Cursor |

The readiness check inspects local configuration and exercises the database and search. Host loading and model calls depend on the client. See [ChatGPT desktop](docs/chatgpt-desktop.md) or the [agent guide](docs/agents.md) for other integrations.

</details>

## Try a disposable library

Run `python -m cloudmem ui --demo` from the checkout with no extra dependencies or model account. Choose **EN** for English, open **Conflicts**, select **Resolve conflicts**, save a final schedule and inspect **All versions**. Ctrl+C stops the demo and clears its temporary data.

![Compare two versions of a podcast schedule in the local dashboard](docs/dashboard.png)

## Everyday use

Automatic hooks share a 1,600-character budget for records and preferences. On the development branch, repeated updates are condensed locally and older routine drafts fade from automatic recall. Ask for a specific decision or check the dashboard for the full record. [How recall works](docs/agents.md#automatic-recall)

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
