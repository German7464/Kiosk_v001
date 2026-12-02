# Kiosk_v001 agent instructions

Kiosk is one project on branch `MVP`. Start with the [documentation index](docs/README.md), [capability map](docs/MVP_CAPABILITIES.md) and [current MVP checkpoint](docs/MVP_PROGRESS.md). Check branch, HEAD, index and worktree. Before editing, identify the affected Kiosk capability and reuse the existing implementation and matching evidence. Preserve compatible behavior, local edits, data and recovery records.

The [approved specification](docs/TZ_RECONCILED.md) and recorded owner decisions govern requirements and stage boundaries. For selected work that affects Pages, layout profiles or shared WebView review, use the [WebView requirements](docs/TZ_RECONCILED.md#171-layout-profiles-and-webview) and the [common local review contract](docs/STAGE6_PAGE_RELEASE_CONTRACT.md#common-local-review-assets-implemented). Keep each acceptance claim tied to its feature, artifact and environment.

## Authority

Work on the owner-selected task and stage. ChatGPT Work coordinates scope, common documentation and formal acceptance. Primary Codex owns execution, evidence review and any explicitly authorized Git publication. Use `C:/Users/-/PycharmProjects/Kiosk_v001` on branch `MVP` as the sole active checkout and keep one writer per file. Creating, moving or switching the active checkout to another directory requires the owner's explicit approval. The [workstation workflow](docs/TWO_PC_WORKFLOW.md#ownership-and-working-copy) identifies recovery and lab roles. Requirements, source behavior, test evidence and release authorization have separate authorities.

## Execute and verify

- Primary Codex runs on OpenAI and assigns independent outcomes to built-in Codex subagents. MVP work uses OpenAI Codex exclusively. Do not start or resume external-model workers or kiosk-flash for MVP.
- Keep one writer per file and one operator per shared lab resource. Check for duplicate outcomes, overlapping writes and unfinished dependencies. Keep writes in the active checkout. Use separate Git worktrees only when the owner requests them for a specific task. Define each assignment's outcome, readable and writable paths, required checks and local evidence directory. Primary Codex owns integration, the matrix and shared lab operations.
- Each subagent returns a 5–10 line summary with results, changed paths, check statuses, blockers and evidence links. Keep corrections with the assigned subagent. Before taking over or reassigning stalled work, confirm the subagent has stopped. Keep full logs and private data local. Review access control, signing and migration changes, and open detailed output for failures, disagreements and missing evidence.
- Preserve Python/Flask/SQLite, HTML/CSS/JavaScript, Pillow, Waitress and PyInstaller. Reuse existing implementation and follow the [reuse and adoption criteria](docs/ARCHITECTURE.md#adoption-gate) before substantial new design. Preserve Events, Tags, images, routes, translations, polling, service behavior and trust custody within scope.
- Follow [lab policy](docs/TEST_LAB_POLICY.md#boundaries), strict TLS and SSH host-key checks. Use the [Windows GUI harness](docs/WINDOWS_GUI_HARNESS.md#setup-and-checks) and Chrome for applicable Windows acceptance. Use assigned fixtures and exact device identities. Preserve retained installations and original phone apps. Deployment, production and destructive operations need concrete authority.
- For documentation, verify references, facts and diffs. For source, run affected checks on the required platforms. Reuse matching evidence and distinguish synthetic receipts, native ready, physical display and reboot. Record limitations and blockers in the [MVP ledger](docs/MVP_PROGRESS.md). ChatGPT Work records formal acceptance.
- Use the [development check entry point](docs/TWO_PC_WORKFLOW.md#focused-development-checks) for a selected change and the read-only preflight before an assigned lab run.

## Git and reporting

Commit or push only on explicit authorization for the result. Use one reversible group and keep unrelated changes out. Prohibit reset, clean, force-push and broad staging. Check the worktree and staged diffs, inspect the full outgoing range before pushing, then verify the exact remote SHA. Use a normal revert for an authorized rollback.

Report in Russian with measured results and precise blockers. Use English for active documentation and commit messages. Preserve historical originals, secrets and detailed local evidence on their designated routes.

Use compaction and concise handoff when necessary. Do not estimate or invent context percentages. With reliable telemetry, hand off near 15% remaining and stop new tasks near 10%. If reliable telemetry is unavailable, disclose that. Record only unfinished state, evidence, retained processes and next action in the existing ledger. Do not create a separate active handoff diary.
