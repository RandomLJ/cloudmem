# Changelog

## Unreleased

## 1.2.1 - 2026-12-30

- Codex can save a progress draft during eligible turns. Match the write to its session, turn and workspace so other sessions can still capture their own progress.
- Check the entire final reply for opt-outs before extracting a fallback draft. Skip example sections, quotations and table headers while preserving work described alongside links or code.
- Show capture counts and recent outcomes in the dashboard, `cloudmem activity` and `cloudmem doctor`. Reconnect a generated Codex skill with `cloudmem connect codex --yes` to enable turn matching.

## 1.2.0 - 2026-12-29

- Name the task when resuming work. CloudMem looks for the task in current titles and notes in the selected project before spending the existing five-slot budget. Related conflicts stay visible.
- Condense repeated progress updates locally and reserve room for decisions and open tasks on resume. Routine drafts older than 30 days fade from automatic recall. No records are deleted.
- Skip automatic searches and refreshes for standalone greetings, acknowledgements and simple arithmetic. Keep project progress out of unrelated preference matches.

## 1.1.0 - 2026-12-29

- Limit automatic hook records and preferences together to 1,600 serialized characters. Shorten long progress notes while retaining a marked next step when possible. Full records remain available on demand.

- Keep unsaved text in the editor when another revision arrives. Review the latest versions before saving again. Expand version history on demand.
- Run the offline conflict example in English with `python examples/demo.py --lang en` or in Chinese with `python examples/demo.py`. Both demonstrate rejection of an outdated save.

- Connect a detected assistant from the empty dashboard. On supported systems CloudMem opens Codex for approval and checks the two registrations against the local Codex report.
- Group project names regardless of case. Use the project overview to link and unlink local aliases without rewriting records or publishing changes.
- Add opt-in Codex UserPromptSubmit and Stop hooks via `cloudmem codex-hooks`. Pair prompts with final replies to capture project progress and outstanding work as drafts. The default Codex skill remains on demand.
- Link explicit changes to selected timing decisions to their previous version. Ordinary continuation uses current records.
- Smart hooks use the current folder for decisions without a named topic. They skip more tentative statements and recognize “先别记”. Resuming a project now discourages redundant searches.
- The Codex skill suggests checking current project records when resuming work with missing context. Explicit save permissions are unchanged.
- Start with one assistant. The empty dashboard keeps the terminal command under an expandable section.
- Reconnect an unmodified 0.7 Codex skill for the same Python and library without manually replacing the file. Custom skills still require review.

## 1.0.1 - 2026-12-28

- Restart an outdated dashboard worker when reopening CloudMem after an upgrade or switching installations. This keeps the page and its assets on the same version.
- Refresh the dashboard example and make the onboarding test read CLI errors consistently on Windows.

## 1.0.0 - 2026-12-24

### First session

- Install the release wheel with a standalone Python installer that checks its GitHub SHA-256 digest and uses a dedicated environment.
- Connect and disconnect user-level AI clients in the local dashboard. Preview permissions and inspect activity without retaining prompts in the activity log.
- Switch between Chinese and English. Open project details, review the timeline, copy current non-conflicting records for handoff, and restrict a project to local storage.
- Deduplicate repeated automatic suggestions, preserve reviewed corrections and prioritize relevant project progress on continuation requests.

### Added

- Start or reopen a background dashboard per home. Manage it from the dashboard or with `ui --status` and `ui --stop`. Use `ui --foreground` for the old terminal behavior. Demo sessions remain temporary.
- Check GitHub releases and update the application in dedicated environments, with digest checks, local backups, health checks and rollback. Automatic checks and installation at startup are opt-in.
- Generate a CLI-only Agent Skill, preview multiple MCP clients, report configuration mismatches and verify the read-only tool list over stdio.
- Diagnose a fresh environment without creating a library. Report the installation method and optionally restrict an update to a reviewed release with `--to`.
- Track SQLite schema versions, back up legacy indexes, add lookup indexes and reject unknown versions.
- Capture text and files with `remember` directly. Existing JSON and pipe inputs keep their defaults.
- Find records by filename or stem.
- Search across fields, copy a handoff, edit an existing conflict option and pull without publishing in the dashboard. Show pending withdrawals separately.

### Changed

- Keep the Web UI optional. Remove standalone desktop builds, tray dependencies and login startup. Use the `mcp` extra for agent integrations. The old `desktop` extra remains an alias.
- Fetch single records by primary key and skip decoding published payloads during sync. Render dashboard results in batches.
- Keep the default installation free of runtime dependencies. Install agent integrations separately as needed.

### Fixed

- Report conflict counts separately for each decision when multiple groups match.
- Refuse to automatically bind an existing index to a new directory when its configuration is missing.

## 0.6.0 - 2026-12-22

First public release.

- Install and remove a read-only MCP entry for Antigravity, Cursor or Gemini CLI. Use explicit flags for write and attachment access.
- Preview and verify cross-provider copies with `copy-to`. Preserve published revisions, files and withdrawals while keeping the original library.
- Generate portable skill bundles and use the running version in the desktop plugin. Mark MCP forget as destructive.
- Browse active records with `list`, return up to three matching decisions by default and support an explicit recall limit.

## 0.5.1 - 2026-12-21

- Use the official generic host scope for China Mobile transfers independently of the calling agent. Keep legacy host login available with --host-scope.
- Add explicit mobile init, push, confirm, list and pull commands for directory libraries. Verify snapshot and attachment integrity before merging.
- Test a confirmed upload and download through a live account and repeat the local WsgiDAV acceptance suite.

## 0.5.0 - 2026-12-21

- Add a local dashboard with a disposable demo, text and file search, revision history, conflict resolution, downloads and sync.
- Add idempotent setup and MCP configuration generation with a read-only default. Existing MCP launch commands remain writable.
- Keep superseded records out of current results and support corrections after a merge. Use matching topic and title for version links.
- Reject stale conflict resolutions if another client has added a version to the local index. Block environment override files from attachment capture.
- Limit remote cleanup to matching archive paths. Pull-only mode no longer removes remote files.
- Document a real DSH and Antigravity round trip. Add browser, loopback WebDAV and access boundary tests.

## 0.4.0 - 2026-12-15

- Surface conflicting current records in recall results with `conflict` and `conflict_count`.
- Add explicit `supersedes` links so a correction can replace multiple conflicting current versions.
- Expose `supersedes` in the MCP and DSH remember tools.
- Add a real WebDAV validation guide.

## 0.3.0 - 2026-12-15

- Add `cloudmem forget RECORD_ID` to remove a record locally and publish a cross-device tombstone.
- Add `cloudmem_forget` to the DSH plugin and `forget` to the MCP server.
- Add optional `remove(key)` support to the directory, WebDAV, and command adapters for physical cleanup.
- Add tests for cross-device withdrawal, pending-record withdrawal, adapter fallback, and version-chain behavior.
- Prevent saving identical content after it has been forgotten.
- Clients sharing a library must be upgraded to 0.3.0 to understand tombstone changes.

## 0.2.0 - 2026-12-15

- Add DSH native tools `cloudmem_recall`, `cloudmem_remember`, and `cloudmem_sync` for explicit user-requested recall, save, and synchronization.
- Reuse an automatic decision capture when the model saves the same content in the same turn.
- Add an explicit `cloudmem recall --refresh` CLI flag.
- Add `cloudmem dsh-uninstall` to remove the profile entry without deleting library data.
- Verify plugin loading, automatic recall injection, automatic archiving, and native tool registration on DSH 0.3.0-rc.2 (headless profile).
- Verify native tool calls end to end in a real DSH desktop session against a directory-backed library.
- Add plugin tests for native tools, attachment confinement, refresh, sync, and automatic-capture reuse.
- Ignore local evaluation and development directories in git.

## 0.1.2 - 2026-12-10

- Add `cloudmem login mobile --status` and `cloudmem doctor --check-sync`.
- Publish wheel and source packages for 0.1.2.
