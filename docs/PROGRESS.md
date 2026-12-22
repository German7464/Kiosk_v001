# SCREEN AXIS progress

[Acceptance plan](../PLANS.md) · [Resume and retry rules](CODEX_WORKFLOW.md#autonomous-development) · [Tests](TESTING.md#development-baseline) · [Devices](LAB.md#development-devices)

**Verified 2/23 checks. Completed 1/6 stages.** This measures the new plan. Historical .14 results remain in [release evidence](TESTING.md#release-evidence).

Read the current summary first. Start only the work assigned by the owner. Each table link opens the relevant acceptance criteria.

| Stage | Checks | Status | Verified | Passed IDs |
| --- | --- | --- | --- | --- |
| [A. Baseline](../PLANS.md#a-protect-existing-behavior) | 00–01 | Complete | 2/2 | 00, 01 |
| [B. Shared pages](../PLANS.md#b-change-the-interface-during-playback) | 02–04 | Not started | 0/3 | — |
| [C. Windows pair](../PLANS.md#c-keep-two-windows-screens-playing-offline) | 05–10 | Not started | 0/6 | — |
| [D. Android and publishing](../PLANS.md#d-publish-from-an-approved-computer-or-phone) | 11–13 | Not started | 0/3 | — |
| [E. Access and delivery](../PLANS.md#e-deliver-to-selected-screens-and-protect-management) | 14–18 | Not started | 0/5 | — |
| [F. Updates and recovery](../PLANS.md#f-update-a-site-and-recover-from-failure) | 19–22 | Not started | 0/4 | — |

## Resume here

- **Next action** — B / 02. Check web updates independently in the current poll before returning on unchanged content.
- **Last verified implementation** — A test checkpoint on `12e896794debb0a21f3c7fd7f6f631d0cc4fea2b`, runtime unchanged from published .14.
- **Partial work and evidence** — See 00 below. Preserve the owner-local changelog line and two untracked directories.
- **Open blockers and retry counts** — No source blocker. PC4 initially had disconnected links. Check the assigned guest interface and pinned SSH configuration before installation.
- **Decisions affecting later work** — The active plan groups the former 23 steps into six outcomes. Continue across verified stages during an end-to-end assignment. The release decision remains with the owner.

## Evidence history

Append a compact entry for a meaningful result, reopened check, blocker or handoff. Update the table and replace the resume details above in the same change. Keep raw logs, profiles, device identifiers, credentials and screenshots out of Git.

Use this entry format — date · stage and check IDs · tested revision or artifact · environment · observed result and evidence location · limits or recovery · next action. Use the [checkpoint rules](CODEX_WORKFLOW.md#record-progress) to avoid a commit just to record its own identifier.

### 2026-12-23 · A / 00 · 12e8967

- Assigned root and private Git directory verified. Fast-forwarded `kiosk-light-v1` from `56c46db` to the directly confirmed GitHub tip above. Empty index, one pre-existing audit line in CHANGELOG and two untracked owner folders unchanged after the checks. Both diff checks clean.
- Windows 11 Home 10.0.26300, CPython 3.15.2 with pinned dependencies, Node 26.13.1. [Baseline commands](TESTING.md#development-baseline) returned 0 for 122 Python tests in 52.991 s (no skips, a temporary file ResourceWarning) and each of the four Node suites. Logs in `%TEMP%/ScreenAxisChecks/*-BASE.log`. Flask 200 for kiosk, feed, TV, preview, login, version, display, events and tags. Admin 302 anonymous and 200 authenticated. Invalid credentials 401, missing CSRF 403, throttling 429.
- Chrome 158.0.8127.108 with the retained 3.14.5 build environment, isolated Waitress and fresh profiles. Smoke, admin, story and TV each exited 0 with passed, no forced termination, no remaining PIDs or ports. Receipts under `%TEMP%/ScreenAxisChecks/A00/*/run.json`. Story included preview, MP3 and publish. USB Samsung SM-A307FN, Android 11, Chrome and WebView 159.0.8154.107, ADB device state, Wi-Fi enabled. PC4 identified by inventory UUID, initially running with links down. No LAN result inferred.
- Compared the host's managed .14 active pointer (schema 1, build `b1694562338215c04d64066fb1a81f3998b39b0b`) with the release receipt. Verified package signature and all 1,127 program files in both seed and active slot against its manifest. ZIP and update hashes match `build/screen-axis14/github-release-verified.json`. No retained application launched. That update accepts only .13 schema 1.
- Source review: display polling skips unchanged content, staggers updates, aborts after five seconds and keeps the previous snapshot on failure. Editor IndexedDB retains dirty work, pending files and uncertain operations, with per-tab locking and server receipts. The permanent entry dispatches normal work to the active slot but owns repair. The current health probe compares the entire active projection, tags, story metadata, media and palette, requires login 200 and anonymous posts 302. Integrity, foreign keys, media and migrated records are checked separately. Schema 2/3 are fixtures. Preserve schema 1 and those routes through the bridge.

### 2026-12-23 · A / 01 · regression checkpoint

The [source suites](TESTING.md#running-checks) on 12e8967 with these tests passed compileall, 123 Python tests in 58.236 s (3.14.5, same temporary-file warning) and four Node suites, exit 0. Logs in `%TEMP%/ScreenAxisChecks/*-A01.log`. Existing post editor, event stories and smoke suites cover order, publication, drafts, media, screen selection and retry. Appearance, session, credential and request suites protect access and palette changes. Playback and polling suites cover controls, audio, caption timing and failures. Added RU/EN/DE label and author-text assertions and the exact 120 s warning, 30 s countdown, last-millisecond cancellation and single-item case.

The [recovery scenario](TESTING.md#publication-editor-and-preview) recovered text and a pending photo after an offline upload and reload. Dropping the successful publication response led to a receipt lookup (200), one POST, one matching item and one version increment. The first sandboxed Chrome process disconnected. The managed run outside the sandbox passed, including the final test revision under `build/axis-a01/story-27bda8fb4f9c47dd9c43f016e8271221`, no forced or residual processes or ports. Follow up in 13 on the redundant check after restoring a missing operation. No application edits in this checkpoint.
