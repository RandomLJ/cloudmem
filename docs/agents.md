# Agent setup and handoff

## Quick connect

Use [the installer](install.md) or a checkout. The dashboard's **AI assistants** dialog supports user-level connections. It previews the target files and requests confirmation before applying changes. The CLI also supports workspace and profile selection.

- `cloudmem activity` shows user-level configuration and the latest observed read and write per client. Activity stays in the local home. Timestamps are operational hints, not authenticated identities. Unlabelled MCP calls appear under Shared MCP.
- `cloudmem disconnect codex --dry-run` previews removal. Drop `--dry-run` to remove a matching user-level setup. Restart the client. Custom files, other installations and workspace settings may need manual changes. For DSH, specify `--profile NAME` to limit removal to one matching profile.
- Open a project to copy a handoff. Drafts are flagged and unresolved alternatives are omitted. Check the clipboard content before sharing. **Keep local only** applies to matching topics, including future records and pending changes. Existing shared copies persist.

In a Python 3.10+ virtual environment, install from the checkout and inspect the plan.

```sh
python -m pip install ".[mcp,dsh]"
cloudmem connect --dry-run
cloudmem connect
```

Select clients by name, for example `cloudmem connect claude cursor`. Restart clients after accepting the plan. The local checks verify configuration and exercise SQLite. They cannot verify that the model invoked a tool.

| Name | What connect configures |
| --- | --- |
| antigravity | Writable MCP and PreInvocation hook |
| dsh | Smart plugin for the selected DeepSeek Harness profile |
| claude | Writable MCP in `~/.claude.json` and UserPromptSubmit hook in `~/.claude/settings.json` |
| cursor | Writable MCP and `~/.cursor/rules/cloudmem.mdc` |
| gemini | Writable MCP in `~/.gemini/settings.json` |
| codex | CLI skill at `~/.codex/skills/cloudmem/SKILL.md` |

Only the first three use CloudMem turn hooks. Rules and skills depend on the client loading them. Existing memory policies and review queues are preserved.

### Local use and sharing

- In a new dashboard, choose the suggested assistant or open **Other options**. For Codex, the automatic option sets up the skill and both hooks together. Approve only the two CloudMem commands in Codex. Authorization and observed writes are separate. If the CLI is unavailable, the skill remains available on demand.
- Project names differing only in case share one view. A work folder inside a Git checkout uses the nearest repository root. Common suffixes such as “产品方向” and “阶段成果” can resolve to an existing project. For an unscoped note, one unambiguous project mention can supply the project. Open a project and choose **Organize** to merge it into another project locally. Unlink from the destination to restore the old grouping. New writes made under the main name stay there. Aliases do not rewrite the underlying history or synchronize to other machines.
- New libraries save model suggestions as drafts. Progress and summaries roll forward by topic. Other drafts roll forward by category, topic and title. Explicit decisions and preferences can be recorded directly.
- With smart hooks, “我们决定把重试间隔改为 23 秒，避免重复扣款。下一步验证断网重连。” uses the current folder name as the topic. In a fresh session in that folder, try “继续工作”. Use “关于 Aurora，最终决定…” to name a project explicitly. Folders with the same name can share a topic. A topic is a search aid, not an access boundary.
- Codex uses a CLI skill by default. Reconnect with `cloudmem connect codex --yes` to update a matching generated skill. The updated skill can check the project topic on resume and save distilled progress drafts with `cloudmem memory-suggest` after meaningful work, while explicit decisions still use `remember`.
- Optional Codex automation requires a client with [UserPromptSubmit and Stop hooks](https://developers.openai.com/codex/hooks). Preview with `cloudmem codex-hooks`, then use `cloudmem codex-hooks --yes` and review both commands in Codex `/hooks`. The configuration alone does not establish trust. Start a fresh session to test it. Run `cloudmem codex-hooks --remove --yes` to keep just the skill. Use the same CODEX_HOME for setup and removal.
- The input hook checks each prompt for decisions, preferences and context, and requests a concise draft only when progress capture is enabled and the turn is eligible. Pass the supplied `--turn-key` to `memory-suggest` so that an agent write suppresses fallback only for the matching session, turn and workspace. An unkeyed write cannot suppress another turn. If the agent does not save one during the turn, the Stop hook checks the full reply for opt-outs and secrets before filtering code blocks, quotes, table headers, links and example sections and extracts outcomes, decisions and next steps (or a privacy-checked work-outcome fallback draft). Both use local rules. Neither reads the transcript or calls a separate model. Saved notes follow the library's sharing policy and recalled text can reach the model.
- The input hook temporarily retains the project name, an optional follow-up sentence, a review flag and the agent write marker under `codex-turns` with normalized paths. The matching Stop consumes it and records non-content capture counts and skip reasons in `activity.json` (visible in `cloudmem activity`, `cloudmem doctor` and the dashboard's **AI assistants** dialog). Orphaned files expire after 24 hours. If the client sends no turn ID or the Stop hook is disabled, final-reply fallback capture cannot run.
- For new Chinese decisions about 重试间隔, 退避时间, 超时时间 or 轮询间隔, use a clear change such as “我们决定把重试间隔改为 45 秒，压测发现服务限流。” A single matching automatic decision with a stable title can become history. Ask “继续工作，上一版是多少？” to compare. Older free-form titles are not migrated. Manual entries, ambiguous conflicts and unrelated decisions are not silently replaced.
- Hooks process current input. They can inject matching records and up to three preferences into the model context. Say “这次聊天不要记录” to mute automatic memory for the entire library for two hours, or “恢复记录” to end the mute. For an indefinite pause use `cloudmem pause` and `cloudmem resume`.
- Say “这个项目不要同步” in the project directory to keep future records with that topic local. Topic matching is approximate. Existing shared copies remain. Use separate homes and stores for confidential work.
- `cloudmem connect --directory <dedicated-folder>` can join an existing CloudMem directory or create an empty one. Binding a default local library publishes eligible history and attachments after approval. Other storage changes require [migration](migration.md).
- Smart suggestions can include up to five output files from the client process working directory. Use `--artifact-directory` to restrict access to a dedicated folder. Files are copied when attached. No file watcher runs. Legacy review mode accepts text only.
- Deleting via a smart agent publishes a withdrawal when authorized auto-sync is active. Manual changes can pause automatic publication until you review the queue and sync.

### Manual MCP setup

Install from a checkout with `python -m pip install ".[mcp]"` (the older `desktop` extra is an alias for MCP). These user-level paths follow the [Antigravity](https://antigravity.google/docs/settings/), [Cursor](https://cursor.com/guides/coding-agent-mcp), and [Gemini CLI](https://geminicli.com/docs/tools/mcp-server/) configuration guides.

| Client | Run once | Configuration |
| --- | --- | --- |
| Antigravity | `cloudmem agent-install antigravity` | `~/.gemini/config/mcp_config.json` |
| Cursor | `cloudmem agent-install cursor` | `~/.cursor/mcp.json` |
| Gemini CLI | `cloudmem agent-install gemini` | `~/.gemini/settings.json` |

You can pass several client names in one command. All targets are checked for conflicts before writing; if a later I/O error occurs, fix the error and rerun the same command.

```sh
cloudmem agent-install cursor gemini --dry-run
cloudmem agent-install cursor gemini
cloudmem agent-status
cloudmem agent-status cursor --verify
```

- `--dry-run` previews target paths even before MCP is installed.
- `agent-status` inspects configuration without executing commands read from client files. `--verify` starts a fresh read-only stdio server with the current Python interpreter and checks its tool list (`recall`, `read_record`). A passing probe does not prove the host loaded the tools—restart the client and confirm inside it.
- Close the client before editing settings and back up custom settings privately. The installer formats strict JSON, preserves unrelated keys, refuses conflicting entries, and creates the default library on first install if needed.
- Use `cloudmem agent-uninstall cursor` to remove a matching entry. To change libraries or permissions, uninstall with the original Python, `--home`, and flags, then reinstall.
- `agent-install` is read-only by default. Adding `--writable` grants save, sync, **and deletion**. File access also requires `--artifact-directory <existing-dir>`.
- User-level settings apply to all workspaces. For project-specific use, copy the output of `cloudmem mcp-config` into private project settings and keep absolute paths out of Git.
- For [ChatGPT desktop Work](chatgpt-desktop.md), generate a local marketplace with `cloudmem chatgpt-plugin --out ./cloudmem-desktop` and approve it in the host.

## CLI-only use and open `SKILL.md` plugin

For agents with terminal access, `python -m pip install .` (standard library only), `cloudmem setup`, and `cloudmem doctor` are enough—no running Web UI or MCP server is required.

```sh
cloudmem --home ./b mcp-config
cloudmem --home ./b mcp-config --writable --artifact-directory ./artifacts
cloudmem --home ./b agent-plugin --out ./cloudmem-plugin
cloudmem --home ./b agent-plugin --out ./cloudmem-plugin-rw --writable --artifact-directory ./artifacts
cloudmem --home ./b agent-plugin --cli-only --out .agents/skills/cloudmem
```

Choose **one** output mode:

- **MCP-only hosts:** Merge `mcp-config` into the client's MCP configuration without replacing other entries.
- **Open plugin / skill hosts:** Point the host (such as `~/.gemini/config/plugins/cloudmem` or `.agents/skills/cloudmem/` for Claude Code, Codex, Cursor, or Gemini CLI) at an `agent-plugin` bundle. `--cli-only` writes only `SKILL.md` with absolute paths for the current machine; regenerate it after moving libraries or changing interpreters. Read-only skill instructions are guidance for the agent—shell permissions are enforced by the host.
- **Tools exposed:** Read-only MCP exposes `recall` and `read_record`. Writable MCP adds `remember`, `sync`, and `forget`, plus `download_attachment` when `--artifact-directory` is set.
- **Query tips:** Explicit `recall` returns up to 3 distinct matching decisions by default (`--limit 1..10` on CLI or `limit` in MCP/DSH tools). Use `cloudmem list [--topic Aurora]` to browse active decisions and topics when keywords miss. Pass `--refresh` (or `refresh: true`) when you need the latest shared record; if a refresh fails, cached records are marked accordingly. When a conflict is flagged, open `cloudmem ui` to compare versions before resolving.
- **Two machines:** Replace a local shared directory with the same dedicated [WebDAV collection](webdav-validation.md) and initialize separate local homes. Do not copy an index between devices.

## Manual controls and legacy compatibility

New users connecting with `cloudmem connect` do not need these commands. Keep them for manual control, troubleshooting, or existing libraries:

- **Pause or inspect per-library memory policy:** Use `cloudmem memory-settings` to inspect the current library's policy, or `cloudmem memory-settings --mode manual` to pause automatic turn handling while keeping explicit tools. Settings are per library (`memory.json`).
- **Existing legacy candidates:** Libraries created before the new default may still have local candidates in `candidates.db`. Review them in `cloudmem ui` or manage them with `cloudmem candidates`, `cloudmem approve ID`, and `cloudmem discard ID`. Candidate files stay local plaintext outside the shared index, automatic recall, copy operations, and mobile snapshots.
- **Manual Antigravity hook binding:** `cloudmem agent-install antigravity --writable --hooks` adds the `cloudmem` PreInvocation handler to `~/.gemini/config/hooks.json` (accessible via `python -I -m cloudmem`). Remove with `cloudmem agent-uninstall antigravity --writable --hooks`.
- **Manual DSH binding:** Use `cloudmem dsh-install --profile <name>` (default `web`, pass `--dsh-home` if custom, add `--smart` to use the library’s memory and sharing policy), `cloudmem dsh-uninstall --profile <name>`, or `cloudmem dsh-patch --out ./overlay.json` for a temporary overlay. Legacy DSH installations without `--smart` retain automatic publication.

## Manual two-client walkthrough (disposable homes)

Use a fresh directory outside the repository so you do not alter your daily library. Install from the checkout first with `python -m pip install ".[mcp,dsh]"` and make the same Python available to each client. Use absolute paths when agents work in different directories.

### 1. Seed a record from DSH

```sh
cloudmem --home ./a setup --directory ./shared
cloudmem --home ./b setup --directory ./shared
cloudmem --home ./a dsh-patch --out ./overlay.json
dsh headless --patch ./overlay.json "Use cloudmem_remember to save topic Aurora, title Launch plan, state confirmed, summary Build CM-826 at 19:42 UTC. Publish with cloudmem_sync."
```

The patch is temporary. Check that the CLI can see your configured DSH account, and only grant write access to a trusted agent.

### 2. Continue from Antigravity

Open a fresh conversation in the walkthrough directory and ask the agent to run:

```sh
python -m cloudmem --home ./b recall Aurora --refresh
```

Ask it to write `reply.json` as UTF-8 with topic `Aurora`, title `QA handoff`, state `confirmed`, source `Antigravity`, and a summary containing the retrieved build and time plus a QA code of its choice. Review the commands before approving them:

```sh
python -m cloudmem --home ./b remember --file reply.json
python -m cloudmem --home ./b sync
```

For [Antigravity CLI print mode](https://antigravity.google/docs/cli/headless/), use a dedicated directory and allow only the exact `recall`, `remember`, `sync` commands and `reply.json`. Inspect published records from a second home rather than relying on exit code alone, and ask the receiving agent to return literal `source`, `title`, and `summary` fields.

### 3. Verify in a fresh DSH session

Leave the expected QA code out of the prompt:

```sh
dsh headless --patch ./overlay.json "Only use cloudmem_recall with refresh true for QA handoff. Report the QA code, time, build and source."
cloudmem --home ./a ui
```

Inspect **当前记忆** in the UI. **刷新** reloads the local index; **同步资料库** publishes pending items and pulls remote changes. If either agent cannot run tools, diagnose with `cloudmem --home ./b doctor --check-sync`. A direct CLI call alone does not verify a host integration.

## Automatic recall

Records and preferences share a 1,600-character JSON budget per automatic hook. Instructions and status messages are additional. A project resume selects up to five groups of records. Conflicting versions can take extra space. Check the dashboard before resolving a disagreement.

CloudMem 1.2.0 applies these rules locally, without a summarization service or extra settings.

- Name the task in the opening sentence, using the words or ticket ID in the notes. “Resume export” selects matching current titles and summaries in the project. “Resume work” falls back to a project overview. Synonyms, missing labels or overly broad words can miss relevant notes. Use an explicit lookup to verify details.
- Standalone greetings, acknowledgements and simple arithmetic skip automatic search and sync. A request following a greeting still goes through normal processing.
- A project resume reserves space for progress, decisions and open tasks. Repeated status sentences from the same project, source and review state appear once. Long reports favor explicit markers such as “待办”, “下一步”, “TODO” and “Decision”. Unmarked work can be missed.
- Routine progress, summary and lesson drafts older than 30 days by record date drop out of ordinary automatic recall. Attachments and recognized task or decision markers protect a draft from this age filter. Confirmed and verified records never age out, though selection limits still apply.

No summary is written back and no history is deleted. For a particular task, ask for its original wording or run `cloudmem recall "specific term" --local`. Use the dashboard to review all current items and earlier versions. [Measurements and limits](validation.md)
