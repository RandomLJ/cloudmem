# CloudMem 1.2.0 · Resuming a named task

On 2026-12-29 we replayed three task prompts against the **same 12 records** in one fictional Delta project on Windows. Each task had two confirmed decisions and two draft checks. Billing was oldest, followed by export and notifications. Titles explicitly named each task. Each row measures the number of the four expected facts present in the hook output, then the token count of the full CloudMem hook string.

| Prompt | 1.1.0 | Before task selection ([c6c33bb](https://github.com/RandomLJ/cloudmem/commit/c6c33bb)) | 1.2.0 |
| --- | ---: | ---: | ---: |
| Billing (FOCUS in the script) | 0/4 · 468 | 0/4 · 471 | 4/4 · 419 |
| Resume export | 2/4 · 468 | 1/4 · 471 | 4/4 · 406 |
| 继续工作，处理通知问题 | 3/4 · 468 | 4/4 · 471 | 4/4 · 400 |
| Three separate prompts | 5/12 · 1,404 | 5/12 · 1,413 | 12/12 · 1,225 |

Across these prompts, 1.2.0 used 12.7% fewer tokens than 1.1.0 and 13.3% fewer than the preceding checkout. Both the five-group limit and the 1,600-character JSON budget stayed fixed. A generic “继续工作” returned five records at 471 tokens before and after task selection. The shorter “继续处理计费问题” went from 79 to 419 tokens because the previous code supplied instructions alone and missed all four facts. **Individual turns can cost more.**

We also ran DeepSeek Harness headless with the smart plugin in fresh workspaces and asked for billing decisions and draft tasks without tool calls. The preceding checkout supplied unrelated notes and the assistant correctly declined to guess. Both 1.2.0 candidate sessions listed the order lock, seven-day refund retention, duplicate charge review and reversal reconciliation. Both marked the checks as drafts. Matching hook replays used 487 tokens before and 419 and 420 after. These live sessions used separate libraries, so generated IDs differ from the shared-library comparison above.

Run [the measurement script](../examples/measure_context.py) using the commands below. The named-task results appear at the end. The script contains the exact prompt and data. This small, explicitly labelled fixture tests keyword matching. It does not establish recall on paraphrases, long-running real projects or overall model billing.

# What survives a shorter handoff?

On 2026-12-29 we compared 1.1.0 with the development checkout on one Windows PC. The fictional Aurora library included eight repetitive reports, a 100-day-old retry decision, an 80-day-old open task, two tasks at the end of a long update and a conflicting-looking value in another project.

| DeepSeek Harness session | CloudMem context tokens | Decisions listed | Tasks listed |
| --- | ---: | ---: | ---: |
| 1.1.0 | 1,002 | 1/2 | 1/3 |
| Development, run 1 | 493 | 2/2 | 3/3 |
| Development, run 2 | 496 | 2/2 | 3/3 |

We used a separate temporary library and a fresh headless session per run with the smart plugin. The same prompt specified the number of decisions and tasks, asked for unknowns and draft status, and prohibited tools or file reads. We checked the answers against the local queue, the 17-second retry, billing review, timeout tests and offline recovery. Both final answers identified all tasks as drafts. During development one answer mentioned offline recovery outside the task list. We then clarified how to report next steps and repeated the test twice.

Tokens count the matching local hook output replayed for each library with `o200k_base`. They exclude the rest of the conversation, model reasoning, tools and replies. These few sessions measure one deliberately repetitive case. They cannot establish general recall accuracy or billing savings.

## When less context misses things

With six distinct decisions and six open tasks, the five-slot resume returned one decision and four tasks in 1.1.0 and three decisions and two tasks in the development checkout. Neither saved meaningful context in this case (about 400 tokens each). All 12 direct lookups succeeded on both. Ask about a specific item when completeness matters. A separate run with 100 long decisions stayed near 920 tokens on both builds.

In the Codex hook replay, “谢谢！” and “2 + 3 = ?” each fell from 73 tokens to zero. A document request still received the Chinese-language preference and no unrelated project progress.

## Reproduce the local measurements

Use Python 3.10+ in a fresh virtual environment at the repository root. Run the same [measurement script](../examples/measure_context.py) with each build. The first tokenizer run may download vocabulary data.

```sh
python -m pip install tiktoken==0.13.0 https://github.com/RandomLJ/cloudmem/releases/download/v1.1.0/cloudmem-1.1.0-py3-none-any.whl
python examples/measure_context.py
python -m pip install --no-deps --force-reinstall .
python examples/measure_context.py
```

The script creates disposable stores and reports token counts and matching phrases. It does not invoke a model. Random record IDs and tied timestamps can vary the counts. For a live check, use `seed_handoff` with a disposable library, point a smart DeepSeek Harness plugin at it and send the script's `RESUME` prompt in a fresh Aurora workspace.

# CloudMem 1.1.0

On 2026-12-29, a Windows Python 3.10 synthetic replay compared the released 1.0.1 wheel with the 1.1.0 candidate. [Run the fixture](../examples/measure_context.py) with each version installed separately and tiktoken 0.13.0. The first run may download tokenizer data. Three long Chinese preferences accompany a growing set of long, similarly worded decisions. The prompt resumes the same project through the Codex hook path.

| Decisions | 1.0.1 tokens | 1.1.0 tokens |
| ---: | ---: | ---: |
| 1 | 1,031 | 663 |
| 10 | 2,227 | 921 |
| 100 | 2,227 | 920 |

These are counts for the entire returned hook string using o200k_base. Generated IDs and tied timestamps can change counts slightly. The JSON record array is limited to 1,600 characters. This is not a token ceiling or a measurement of total session cost, answer quality, model calls or disk usage. No live agent or cloud service was involved.

# CloudMem 1.0.1

On 2026-12-28 the installer loaded the 1.0.1 wheel with MCP and DSH dependencies in a dedicated Windows environment. DeepSeek Harness saved one fictional AtlasSeven decision. A new Antigravity CLI session received only the project name and requested fields, with read-only access to the same test library. It returned 17 seconds, avoiding duplicate billing, and the outstanding timeout tests. The library recorded a DSH write at 09:11:56 and an Antigravity read at 09:12:29 local time.

[One-minute replay](https://randomlj.github.io/cloudmem/#video) combines test logs and dashboard capture. Both prompts explicitly requested CloudMem on one PC. Automatic recall, other clients and cross-device delivery were outside this test. The [coding exercise](../examples/agent-handoff/) is a separate task you can try with your own values.

# CloudMem 1.0.0

On 2026-12-24 a Windows Python 3.10 run used the standalone installer with a local candidate wheel and the default MCP and DSH extras in a fresh, dedicated environment. In a disposable library, DeepSeek Harness headless saved a fictional JuniperOne field visit through its native tool. A new Antigravity CLI 1.6.3 session used a separate read-only workspace MCP registration for the same library. Its prompt included the project name and requested fields, without the answers. It returned Saturday, 09:40 and gate JF-3821. Local activity timestamps showed a DSH write and an Antigravity read.

Both clients were explicitly prompted to use the tools on one PC. This checks a real handoff. It does not establish unattended capture or delivery across physical machines. No other AI client was used for live model testing in this run.

Chrome checks used disposable data. They covered connecting and removing a Codex skill from an isolated profile, switching the dashboard language, setting project privacy, conflict resolution and a narrow viewport. Six user-level client configuration flows were exercised against temporary profiles. Observed activity is client-reported and may be missing for unlabelled calls.

See [CI results by commit](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml) for platform-specific checks. Earlier validation below describes earlier builds.

# 0.7 development checks

On 2026-12-23 the Windows checkout passed 112 Python tests, 8 Node tests, Chrome desktop and narrow-screen checks, and the loopback WebDAV suite. An offline wheel installation outside the checkout passed the CLI, packaged assets, upgrade, downgrade and mixed-version tests. Two isolated local homes exercised automatic publication, subsequent edits, withdrawals, and attachment retrieval after binding a default library to a shared directory.

A real DSH headless session used a temporary smart plugin overlay to save and recall a fictional multiline Juniper draft. The Antigravity hook received a simulated PreInvocation event, retrieved both details and processed a separate explicit decision. A fresh DSH session recovered the arrival time, checkpoint and hall without those values in its prompt, and distinguished the decision from the draft. Both sessions used one disposable local home. This did not exercise a live Antigravity client, model-initiated capture without a tool request, or a second physical device. Client configuration checks do not prove that each host loaded its integration.

Windows local verification used disposable data. The 0.6.0 wheel upgraded in place, preserving linked revisions, a pending attachment, a published attachment, a queued deletion and MCP configuration. After new writes and downgrade, a second 0.6.0 home pulled those changes. The tests exercise an injected migration failure and failed post-install health check. The shared store in this upgrade test is a local directory.

The CLI workflow checks an uninitialized home, multi-client previews, configuration conflicts, repeated installation, a local read-only MCP handshake and removal in a disposable user profile. The background dashboard check opens the same home twice, verifies the process is reused, stops it and checks that pending data remains.

# CloudMem 0.6.0 release checks

On 2026-12-22 the local Windows run passed 49 Python and 6 Node tests, the Chrome dashboard acceptance check, and the loopback WebDAV suite. The WebDAV test copied a library with a Unicode attachment to a directory, then into another WebDAV collection, repeated the copy and checked the file contents. Tests also cover refusals for pending entries, unrelated destinations and a damaged attachment.

A clean wheel passed offline installation outside the checkout. In a separate test with the desktop dependency available, the installed CLI previewed, installed and removed Antigravity, Cursor and Gemini CLI configurations in a disposable user profile. It copied a published DSH record to a new home and retrieved the original summary. Configuration tests alone do not prove the host invoked a tool. See [hosted runs](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml) for results by commit.

## Native DSH and Antigravity MCP with a desktop protocol client

The same PC hosted three disposable homes with one shared directory. DSH 0.3.0-rc.4 published a fictional Juniper dispatch containing 73194 and 21:15 UTC. Antigravity CLI 1.6.1 received only the project name, used a workspace MCP configuration for recall, remember and sync, and added QA-48291. A Python MCP client launched the server from the generated ChatGPT desktop plugin, read the receipt and published a review with CW-4892. A fresh DSH session returned the exact review, source and all three codes without seeing those values in its prompt. After pulling, each home had three records and zero pending.

This verifies the desktop plugin's stdio interface. No ChatGPT account or desktop UI was used. The agents were explicitly asked to use tools. The test did not change their global configuration.

## Earlier validation

Local Windows checks on 2026-12-21 used Python 3.10.8 and Node 24.19.0. All data below is fictional.

## China Mobile live transfer (0.5.1)

The official 2.0.4 component returned the generic host's dedicated root. With separate user approvals for directory creation and upload, CloudMem created its CloudMem subdirectory, uploaded an 884-byte Trial42 snapshot, and downloaded it into an empty second home. The original and restored record matched, including source, revision and ID. The original demo.txt and downloaded attachment were byte-identical. The receiving process inherited a different host setting and still used the connector's generic identity. No second agent-specific login was needed on this PC.

This was a real remote file transfer with two local indexes. It did not test two physical machines, automatic cloud sync, a dedicated CloudMem application identity or remote erasure. [Usage and limitations](china-mobile.md).

## Live agent round trip (0.5.0)

1. A DSH 0.3.0-rc.4 headless session loaded a temporary plugin overlay. The model invoked cloudmem_remember and cloudmem_sync for project Aurora, title Launch plan. The first publication returned one published record.
2. Antigravity desktop (Gemini Neon High) ran CloudMem through its terminal in a new conversation using a separate home. Its prompt contained the topic but neither the time nor the build. Recall with refresh found CM-826 at 19:42 UTC. Antigravity generated QA-5839 and published a QA handoff with those three values.
3. A fresh DSH headless session received only the query QA handoff and a request to refresh and return the fields. Its native recall tool returned QA-5839, CM-826, 19:42 UTC and Antigravity.

This used one physical computer and a directory backend. It validates explicit tools, not automatic context injection across hosts. Antigravity used the CLI, not a native extension. [Repeat with your own test library](agents.md).

## Installed package round trip

A second Windows run used a virtual environment outside the checkout, two fresh homes and a shared directory. The DSH overlay pointed at the installed plugin in site-packages. No development server was involved.

| Step | Independently observed result |
| --- | --- |
| DSH 0.3.0-rc.4 | Generated batch 604193 and colour cobalt blue. Published one confirmed Lumen / Delivery record through native tools. |
| Antigravity CLI 1.6.1 | Received only the project name, recalled the record with refresh, generated QA-7394-LM8 and published one Lumen / Receipt record using the installed CLI. |
| Fresh DSH session | Called cloudmem_recall for Lumen Receipt with refresh enabled. Both the raw tool result and final JSON contained the new QA code, batch, colour and Antigravity source. |
| Both indexes | Two records each, zero pending, zero available to pull. |

The first desktop test and this CLI test are distinct. The second run used [Antigravity print mode](https://antigravity.google/docs/cli/headless/) with session-specific [permissions](https://antigravity.google/docs/permissions/?tab=cli) for three CloudMem commands and one synthetic reply file. It did not require a native Antigravity plugin.

A separate DSH query for the original delivery described the origin as missing despite the tool returning source DSH. Asking for the exact source field returned it correctly. Check structured tool output for provenance-sensitive work. Source labels are supplied by writers and are not authenticated identities.

## Automated checks

- Python unittest suite, 40 passed. Includes independent homes, MCP stdio, read-only tool list, dashboard origin and key checks, path validation, conflicts, withdrawals, and offline refresh.
- Node native plugin suite, 6 passed. Includes automatic recall, file capture, native tools and merge behavior.
- Chrome via Playwright passed. Resolve a conflict, sync, download original bytes, add a record, search, revise, read Markdown, delete a revision, reload, and check a 390 px viewport. The README image is a screenshot of seeded demo data.
- WsgiDAV on loopback passed. Two indexes exchanged a record, downloaded an attachment with Unicode and spaces in its name, resolved competing offline revisions, and propagated a withdrawal. No external account or TLS endpoint was involved.
- The 0.5.0 installed distribution passed the original 33 Python tests outside the checkout. A clean offline wheel installation also passed checks for CLI startup, packaged UI assets, the DSH plugin, MCP configuration, paths with spaces, cross-client recall and withdrawal. The Chrome and WsgiDAV checks were repeated using installed code.

See [test commands](../CONTRIBUTING.md). The CI matrix is configuration, not evidence of completed hosted runs.

## Remaining coverage

## Smart memory on Windows

Antigravity CLI 1.6.2 loaded a workspace PreInvocation hook against a disposable library. A fictional decision entered the confirmed outbox. A fresh session received only the project name and a request for its queue and acceptance code, with tool use prohibited. It returned both the queue and CM-52741 from injected context. A separate troubleshooting example produced one local lesson via the workspace MCP suggestion tool. The library contained one pending decision and one candidate with no sync. A clean workspace using the global hook also returned the three smart categories and suggestion tool name. The new DSH mode has Node integration coverage using the Python CLI.

A DSH headless session with a smart patch pointing at the same disposable home returned the exact queue and CM-52741 when asked only for the project details using injected context. A fresh headless session captured a second explicit decision with QA-88293. The home then had two pending records and no last sync. This tests same-machine handoff without a server or shared drive sync.

Separate physical machines, vendor-hosted WebDAV endpoints, ChatGPT desktop account installation and live automatic capture in the Antigravity and DSH desktop apps have not been verified. This is an early single-user release. Keep backups and test using a dedicated collection before using important files.

## Automatic handoff in the development build

On Windows, a wheel was installed in a temporary Python 3.10 environment with MCP and PyYAML. The tests used Antigravity CLI 1.6.2 and DeepSeek Harness headless, with fictional event details. Neither AI was asked to save a memory. These tests used the same PC and existing client logins.

- In separate empty folders named CedarLab, Antigravity drafted an announcement. A fresh DSH session sharing its local library received a generic continuation request. It recalled ZP-6742, Sunday at 15:00, and the outstanding accessibility check. It produced a checklist without claiming to have inspected the venue.
- Two new homes were connected with `cloudmem connect` to the same dedicated directory, one using a workspace hook and one using an isolated headless profile patch. The test launcher applied the DSH patch as an overlay and used a distinct Antigravity workspace tool name with session-scoped tool permissions to avoid an existing global server. No manual review, push, pull or copied conversation was needed. DSH recovered MH-61387, the hall and Saturday 10:00 and calculated 09:40 for the volunteer notice.
- The notice alone did not create a new progress entry. After the user reported sending it and changing the meeting point, DSH recorded the north gate, RN-5294 and the next writing task. Antigravity pulled the update. Its first response attempted a command that headless permissions denied. A fresh, context-only request with tools and commands prohibited returned all three details.
- An earlier same-name workspace registration was shadowed by the global MCP server. The single fictional candidate was identified and discarded. Connect now checks for this collision before writing workspace configuration.

The directory test verifies two libraries on one computer. It does not measure cloud propagation or prove desktop startup, physical cross-device delivery, automatic attachment collection or capture on every turn. Progress is matched by project folder name. Use separate libraries across trust boundaries.
