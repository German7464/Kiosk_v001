# SCREEN AXIS progress

[Acceptance plan](../PLANS.md) · [Resume and retry rules](CODEX_WORKFLOW.md#autonomous-development) · [Tests](TESTING.md#development-baseline) · [Devices](LAB.md#development-devices)

**Verified 6/23 checks. Completed 2/6 stages.** This measures the new plan. Historical .14 results remain in [release evidence](TESTING.md#release-evidence).

Read the current summary first. Start only the work assigned by the owner. Each table link opens the relevant acceptance criteria.

| Stage | Checks | Status | Verified | Passed IDs |
| --- | --- | --- | --- | --- |
| [A. Baseline](../PLANS.md#a-protect-existing-behavior) | 00–01 | Complete | 2/2 | 00, 01 |
| [B. Shared pages](../PLANS.md#b-change-the-interface-during-playback) | 02–04 | Complete | 3/3 | 02, 03, 04 |
| [C. Windows pair](../PLANS.md#c-keep-two-windows-screens-playing-offline) | 05–10 | In progress | 1/6 | 05 |
| [D. Android and publishing](../PLANS.md#d-publish-from-an-approved-computer-or-phone) | 11–13 | Not started | 0/3 | — |
| [E. Access and delivery](../PLANS.md#e-deliver-to-selected-screens-and-protect-management) | 14–18 | Not started | 0/5 | — |
| [F. Updates and recovery](../PLANS.md#f-update-a-site-and-recover-from-failure) | 19–22 | Not started | 0/4 | — |

## Resume here

- **Next action** — C / 06. Build this checkpoint with a lab trust root and exercise the schema-1 bridge on an isolated .14 runtime, then install and recover the compatible controls package on the same live server.
- **Last verified implementation** — Display and preflight checkpoint based on `2c0660f`. See the evidence below. Preserve the owner-local changelog line and two untracked directories.
- **Partial work and evidence** — PC4 Windows 10 Pro 19045 runs the isolated .14 starter. USB Samsung reached it over Wi-Fi. Test keys do not establish release compatibility.
- **Open blockers and retry counts** — No outstanding source failure from the baseline. The physical TV, unaided user and production signing are separate evidence. Use the private lab inventory for reconnects.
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

### 2026-12-23 · B / 02–04 and C / 05 · display and preflight checkpoint

- CPython 3.14.5, Chrome 158, Node 26 on Windows 11. In the first full run the added settings object broke the exact preview comparison. Made it opt-in and verified the original assertion unchanged. Compileall, all 131 checkpoint Python tests (57.201 s) and four Node suites passed, including old and simultaneous versions, local proof, cancellation, superseded downloads, sleep, corrupted resources and duplicate version protection. See `%TEMP%/ScreenAxisChecks/*-BC05fix.log`. Managed feed-repeat, tv-cycles, appearance and story passed with graceful cleanup in `%TEMP%/ScreenAxisChecks/B-regression`.
- In [the Chrome comparison](TESTING.md#managed-tv-story-cycles), TV then feed matched the saved documents and snapshots for decoded photo order, two 5 s frames, captions, palette and MP3 timing. Asset addresses identify each version. The live document, player and post survived .15 → .16 with content version 6. TV switched 0.9 ms into a new loop. The pinned kiosk waited for settings to close and input to stop. A failed TV render and interrupted kiosk transfer kept .16. See `build/axis-b/tv-cycles-05932e2c296545c591810988dc7df42e` for JSON and screenshots. Fixed fixture route ordering and CDP initialization before the passing run. This proves a compatible stylesheet switch, with identical scripts and markup. Media still used the lab server.
- [Preflight](../kiosk/updates/README.md#component-preflight) verified all 15 subsets with temporary CNG signatures and real archived pages, fixture server and client payloads, dependencies, cycles, tampering, unsigned input, nested server identity and low space. Hidden Tk panel at 655 × 595 showed details and disabled unsupported actions. Format 1 verified the original .14 package with .13 schema 1 (1,127 files, 54,903,391 bytes). Device delivery is outside preflight.
- The edge case waited for editor initialization after an early input race. Chrome then resumed a frozen tab after 11.002 s, switched at post 1 → 3, reverted while empty and resumed MP3 playback. The other tab retained unsaved text through both switches. Saving and reopening preserved it. Both page scenarios exited 0 with graceful cleanup. See `build/axis-b/tv-cycles-102ce90c909f4cb6bbda254bf37befca/display-transitions.json`. This was a browser freeze, not hardware sleep.
- PC4 identity and pinned SSH verified. Fresh isolated starter ZIP SHA-256 `5d46ac4197634338f38511ee9f9f2ad9d3464988aaaaaef67d650501ecd8e321` matched before and after transfer. Schema 1, build b169456, one draft, synthetic posts with sound. Guest loopback HTTP 200 on version, kiosk, feed, TV, preview and both display selections. Direct Samsung Wi-Fi HTTP 200 on all of those except preview (not queried), 4 kiosk posts and 5 TV posts at version 8. See `build/axis-lab/pc4-local.log` and `pc4-wifi.log`. No Android application acceptance inferred.

### 2026-12-23 · C / 06 · source checkpoint on 805a315

The [signed page installer](../kiosk/updates/README.md#live-display-control-updates) and recovery are connected. Windows 11 with CPython 3.14.5 passed 36 tests in 10.330 s (`tests.test_page_bundle tests.test_update_bundle tests.test_updates tests.test_update_maintenance tests.test_launcher tests.test_display_pages`). On one live Waitress connection, .15 → .16 → .15 returned 200 for version, TV, kiosk, feed and controls in every state, content version 1. SQLite and the server slot pointer were unchanged. Verified through a hidden Tk panel and rechecked dependencies against the effective version after rollback. The highest installed number is a downgrade guard only. The packaged predecessor and permanent entry remain unverified for this checkpoint. PC4 network settings were restored with no test rules or listeners remaining. See ignored `build/axis-lab/README.md` and `restored.log`.
