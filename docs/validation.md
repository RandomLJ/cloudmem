# CloudMem 0.5.1 release checks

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

Separate physical machines, vendor-hosted WebDAV endpoints, ChatGPT desktop account installation, and automatic capture in Antigravity have not been verified. This is an early single-user release. Keep backups and test using a dedicated collection before using important files.
