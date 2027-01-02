# Server and browser checks

## Daily source deployment

Use [DEV deployment](DEV_DEPLOYMENT.md) for the PC4 server and PC5 client. Check `dev.ps1 status` before development and follow the [mandatory deployment rule](../AGENTS.md#mandatory-daily-dev-deployment-for-every-codex-session). Keep installed LAB and release evidence separate.

## Group feed checks

Use a fresh temporary site and isolated clients. Capture the old assignment database separately. Run the following from the assigned checkout with the project Python environment.

```powershell
python -B -m unittest tests.test_content_panel tests.test_group_feeds tests.test_device_enrollment tests.test_exit_access tests.test_site_update tests.test_device_backup
node tests/test_admin_devices.js
node tests/test_tv_updates.js
python -B -m tools.browser_checks --scenario delivery
python -B -m tools.browser_checks --scenario delivery --case-arg groups
python -B -m tests.desktop_qt --source --software --posts --stall-photo
python -B -m tests.desktop_qt --source --software
```

The first delivery run protects legacy selection. The second uses TV and kiosk devices in one group, drives the production panel and checks an isolated third client. Require actual painted captions, media load, matching applied generations, 0 to 1 to 2 receipts and zero repeated media bytes on a caption edit. The grouped Python cases exercise the 15:00 copy, the 17:00 correction, loss of scope, conflicting work, browser approval and transition interruption. Verify all five new management POST routes reject missing CSRF tokens in the signed host. Keep time fixed only for database dump comparisons where a routine session touch would otherwise cross a second boundary.

For physical acceptance, record artifact hashes, accounts by role only, USB or network transport, first visible frame and audible result separately. Exercise cold offline recovery, camera permission denial, QR capture, file selection, remote revocation, switching users and a second real disconnected display. Use the [current evidence](PROGRESS.md#resume-here) for the limits of this run.

## Embedded Windows client

For a connection interruption run `node tests/test_admin_maintenance.js` and the managed `story` case in both widths. The browser test blocks the editor script once, uses the delayed reload link, then interrupts the status request while a tag field has focus. Confirm that the same field, value and photos survive reconnection without clicking a stale offline dialog. The Node cases cover an earlier reviewed update, lost authorization, a changed build, failed local retention and a real maintenance lock. On separate Windows systems keep a client playing, disconnect only the isolated guest, change the post on the server and compare the old frame, new frame and two delivery receipts after reconnect. Record each artifact separately.

Run `python -B -m unittest tests.test_first_playback_hint`, `node tests/test_admin_delivery.js`, `node tests/test_post_editor.js` and `node tests/test_story_player.js` before freezing a delivery. For the first interactive combined setup leave management open after publishing to its own TV. Confirm the explanation both in the editor and in the receipt view. Close management, wait for the real frame, then reopen the receipt view and check that the explanation has cleared.

Run `node tests/test_story_player.js`, `node tests/test_tv_updates.js` and `python -B -m tests.desktop_qt --source --posts --stall-photo --software` for delayed image delivery. The Qt check holds the first image response on a disposable TV, verifies the loading indicator, checks that the player has not confirmed the blank frame, then verifies a new request, the actual post ID and the rendered photo. The feed and TV must also work from the saved copy with the server stopped. Inspect the window captures under `build/qt-ui-checks` independently of the receipt.

Run `python -B -m unittest tests.test_desktop_core tests.test_qt_view tests.test_windows_setup` for launch, retry, stale close, first-load and maintenance boundaries. In a separate Windows profile, delay process creation beyond two polling intervals. Open the first publication during startup, verify a single login window, return to its existing draft and close it. Simulate an interrupted editor, reopen immediately and check that authentication is required. The server and image must remain available, with no background resubmission. When uninstalling from Windows Settings, check that the next confirmation is visible after Continue and that Cancel leaves the site running.

In the launcher lesson, check the arrow and the actual distance to the volume slider after scrolling and resizing. Change the mode, volume, scope and startup option. The final hint must repeat the selected values without the login or password and leave the submit button usable. Check the first form again with the welcome strip present. Verify that the installer can display or reveal a long destination and explains startup after reinstall.

For retained installations run `python -B -m unittest tests.test_retained_server tests.test_installed_version tests.test_site_update tests.test_windows_setup`. Exercise the normal setup user interface separately. Compare the registered version before confirmation, after a signed upgrade and after reinstalling from the original installer. Check one missing server record at a time on disposable data. Verify the selected server, page version, actual picture and receipt. An inconsistent plan must never select an unverified replacement. For the shared account and pairing forms run `node tests/test_admin_devices.js` and `node tests/test_password_fields.js`. Distinguish the adapter harness from testing an Android WebView.

In the first-run form, enter a short password and submit. Check focus and one localized message. Scroll to the bottom with End outside a field. The primary action must not move onto Quit. Try both Quit and the title-bar close button. Cancel should have focus, restore the form and leave masked input intact. Complete setup, then check that the title-bar button hides the configured launcher. Verify Portable checksums and access with an ordinary user token after the packaging process exits.

Use the [pinned Qt environment and clean LAB build](BUILD_AND_RELEASE.md). Keep all prior profiles and deliveries. Run with an unused lab name. The disposable setup and publication cases require a real desktop.

```powershell
python -B -m unittest tests.test_desktop_core tests.test_qt_view tests.test_qt_delivery tests.test_display_session tests.test_display_supervision
python -B -m tools.browser_checks --scenario smoke --script tests/desktop_ui.cjs
python -B -m tools.browser_checks --scenario delivery
node tests/test_admin_delivery.js
python -B -m tools.build_display_lab QtCheck1
python -B -m tests.desktop_qt QtCheck1
python -B -m tests.desktop_qt QtCheck1 --posts --software
```

The Chrome runner is a development check for the shared HTML. The Qt runner uses PySide6 directly, simulated clicks, a real management connection, generated media and fresh screen registrations. It writes local screenshots under `build/qt-ui-checks`. File input via DataTransfer tests the editor pipeline. Check the native picker separately. The clean LAB build tests the frozen program with laboratory trust. For a deep-path check use a disposable installation whose private editor profile would exceed 128 UTF-16 code units. Verify local IndexedDB storage and a real server draft, then close management. Verify a fresh browser entry reuses the active login only on the same private device. Sign out and confirm that another session requires authentication.

For the Windows pairing and playback review, expire a synthetic request on an isolated site. Renew on the display, compare all six groups, reveal and mask the code and approve once. Check automatic enrollment, cancel the countdown, save a new delay and start immediately. Verify protected exit on the empty feed and with a published post. Reopen the private editor, assign an existing publication to the new screen and verify the original recipients still receive it. A slow static file must leave the status check responsive. Interrupt the connection briefly and verify recovery without resubmitting the form.

For the first-use review, run `python -B -m tools.browser_checks --scenario story` and repeat with `--case-arg mobile`. Confirm that pressing Enter in tag search leaves the draft unpublished, two creation attempts select one tag, and the selection survives publishing. Cancel removal of a post and tag using the focused Cancel button before confirming on disposable records. `tests.test_mvp_smoke` and `tests.test_recipients` cover changed content, a newer draft, staff permissions and identical tag retries. In the packaged program use actual Windows file selection, crop, rotate, MP3, six seconds, preview, draft and reopening before publishing. Check the visible caption at the destination separately from the transfer and receipt.

In the delivery scenario, open an active post after both recipients confirmed it. Edit its caption, wait for autosave, reload the form and check that all three states identify the unpublished change. Publish and start the next edit between receipts one and two. The second receipt must update the previous revision only, without clearing the input or replacing the draft warning.

For an EXE test, supervise only the isolated process tree. Check the launcher and renderer before interacting. Count the complete Job Object and keep trial data separate from owner kits. Verify that close hides only configured launchers. Reopen three times, confirm one display, stop its own helper, then its view, and finally its controller. Compare the applied generation, device, publication and version after reconnection. Stop a test listener with a verified cache, restart the TV, check the cached image and status, then reconnect and deliver a different image. Use only a disposable copy to corrupt `screen.json` or omit a Qt file. Never transfer registrations or profile data between PCs. Record physical machine results separately from source, hidden desktop and VM tests. See [the complete matrix](LAUNCHER_PLAN.md).

Set `KIOSK_BROWSER_PYTHON` to the absolute path of the project interpreter if Node cannot start the Python fixture. On a two-screen post keep the editor visible, change the text and wait for each authorized screen to acknowledge. Check the original page instance, preserved edit and count from the server at each step. Hide or change the same post in another window and expect guidance to review its current version. Never count a download alone. Test wrong-password recovery in a non-English session, with the password cleared and hidden. On Android check the first and last controls while scrolling with system bars and keyboard, then restart without a server before checking reconnection. Keep synthetic codes, faces and passwords out of review evidence.

## Guided practice

For a clean launcher check, run `python -B -m tests.desktop_qt --source` and `python -B -m tests.desktop_qt --source --software --posts` in the pinned Qt environment. Exercise the actual Qt views, including setup validation and locked background, pause, resize and appearance changes. This fixture uses Qt Test, DOM probes and prepared inputs. It does not replace Windows Settings removal, native file dialogs or a two-computer publication. Check `test_lesson_storage`, `test_training_progress`, `test_password_fields` and the matching Node tests for interrupted writes, stale tabs, accessible labels and clearing secrets. Keep content, credentials and pairing identities synthetic. Do not copy real credentials into images or logs.

In a normal LAB installation open **Training** in authorized management. Check the dismissible invitation, catalogue and one complete post using a built-in sample. Without a practice site, delivery remains unverified. Restart with the same account and approved device to confirm style and cursor persistence. Repeat on another approved device to distinguish shared achievements from per-device settings. Keep the ordinary editor open with unsaved text during the exercise. Do not use the owner's existing history as a test fixture.

For the dedicated station use **Start** or **Start over** for a fresh run. The old reading totals remain in the history disclosure. In the first chapter select Training and the introduction, then open **More → Training settings**. Try a change and cancel or save. Both paths return to the lesson. In a separate run test zero dimming with the ring off, reduced motion, idle guidance, crop and preview dialogs, Back, cancel and repeat. If the player blocks sound after a volume change, enable it explicitly. Require actual playback at the selected level before continuing. The early-receipt browser scenario simulates this denial in the exercise frame and restores the native player for the confirmation. In the final summary inspect each outcome, replay a topic or return to management. Filter the journal by run to distinguish UI observations, a successful save, applied receipts and demonstrations.

Use `StartTraining.bat` in the project root under the regular Windows account. The separate [LAB build](BUILD_AND_RELEASE.md#training-station) opens management in a private Chrome or Edge profile. Allow the initial local setup to finish. Keep the station window open, choose **Training** and select **My first publication**, or start at the introduction. Enter a caption, choose the provided example, save, preview, select the two screens and publish once. The control screen retains its own post. There is no need to change a VM or enter commands. The gallery plays its previous cached picture while disconnected and joins about ten seconds after the first receipt. Open each screen by name to check the picture and caption separately. After 2/2 the gallery stays connected for that session. Restart the station before a second demonstration of delayed delivery.

Use **Exit and continue later** to pause. When a development host already uses the local alternate ADB daemon on 5041 for its designated handset, an empty ignored file `build/axis-training/use-adb-5041.local` selects that endpoint only for this launcher process. Leave it absent on a regular 5037 host. Choose the daemon before launch and keep it for the session. The launcher's stop action closes the dedicated profiles and removes its own connected USB mapping. On restart choose to continue. For the phone, connect the unlocked designated Samsung with USB debugging approved, choose **Connect Samsung via USB**, wait for the dedicated management screen and reveal the temporary login locally with the station button. Use the same account. **Continue** on another device can start the current topic but will not move local drafts, pending operations or device grants. Select the publication chapter for a new mobile exercise. Do not select personal photos. A known prior training build can be upgraded in place. An unknown APK, a reverse-port collision or an ambiguous device must stop setup.

An administrator can open the run link on the contents page or **Diagnostics → Training** and select a run. Inspect the filtered log export for attempts, outcome, confirmation source, post ID, version and receipts. Check unique publish/result references after a lost response. A receipt proves application by the device. Inspect each player for visible playback. No separate form is needed. A guided owner run is outside unaided observation and cannot close check 22.

Developer checks use disposable stations only.

- Run `python -B -m unittest discover -s tests` on Windows and the four existing Node suites. The training fixtures check version migration, account and device scope, CSRF, recipient restrictions, session invalidation, private media, delivery versions, journal redaction and filtered exports.
- Run `python -B -m tools.browser_checks --scenario smoke --script tests/training_spotlight.cjs` for keyboard, touch emulation, dialogs, cancellation and fallback isolation. Repeat with `tests/training_settings.cjs` for the responsive style fixture, preset previews and gesture demonstrations. Run `python -B -m tests.training_recovery` with the LAB resources prepared for the parallel working tab, interrupted save and lost publication response on a site without assigned displays.
- From a separate shell launch the compiled station with `--check ExampleRun --port 18326` using an unused name and free port. Never use Owner. Set `KIOSK_TRAINING_STATE` to that station's `ready.json` path and `KIOSK_BROWSER_WS` to the loopback WebSocket origin with its admin port. Run `node tools/browser_checks/training.cjs full` for the whole course. Use `early` for leaving the first receipt screen at 1/2 and completing its pending result through the next exercise for the same version. The `pause` and `resume` phases allow a cold restart in between. Stop the debug instance by creating an empty `stop` file in its own directory. Keep all profiles, markers, credentials and logs local.
- With a different empty debug station and the same two variables set for its own ports, run `node tools/browser_checks/training_offline.cjs`. This interrupts only the debug server, checks recovery at 125% scale and publishes a synthetic **ordinary** post in that disposable installation. The `kiosk` argument checks that already published post in the live kiosk feed after restart. Never point either check at a working installation.
- Use `node tools/browser_checks/training.cjs slow-save` on a fresh debug station to hold the successful caption autosave reply until the learner has already requested the sample. The editor must accept exactly one image after that reply, then complete the same delivery, preview, visibility and cleanup checks as `full`.
- Use `node tools/browser_checks/training.cjs revisit` with a fresh check profile to go back from Save through Photo to the caption. First leave the caption unchanged and verify the same draft revision and one original image. Repeat with an edited caption and hold the successful save reply. The editor must stay blocked until acknowledgement. Check the same image, the new revision and one publication through both receipts.
- For a physical phone check, use a separate LAB registration. Pause the introduction on the desktop and verify credit on the phone. Start a mobile publication with a distinct synthetic image in a dedicated folder. Cancel and reopen the system picker, verify the draft after leaving management, and test Back, the keyboard, the preview and both recipients. Break only the disposable USB mapping before confirming a save. Restore that mapping and use Retry. Check portrait, landscape and the actual crop dialog. Compare the version in the journal to the two players and check the archive and public feed separately. A direct Wi-Fi test requires no reverse rule and a verified request from the phone's WLAN interface.

## Release evidence

The published managed Windows x64 release is **SCREEN AXIS 1.0.0-light.14**, runtime commit `b1694562338215c04d64066fb1a81f3998b39b0b` and SQLite schema 1. Its signed package accepts only managed **1.0.0-light.13, schema 1**. The official assets and hashes are on the [release page](https://github.com/German7464/Kiosk_v001/releases/tag/v1.0.0-light.14). The local acceptance receipt is `build/screen-axis14/ACCEPTANCE.md`. `release-final.log` records CPython 3.14.5 and PyInstaller 6.22.3. `github-release-verified.json` records downloaded asset hashes.

| Evidence level | .14 result |
| --- | --- |
| Source and Flask | 122 Python tests and all four Node suites passed at the release commit. Public screens returned HTTP 200, anonymous Admin 302, and signed-in Admin 200. |
| Exact Windows artifacts | The clean starter initialized its database. The test created a disposable account using the fixture and verified it with the running .14 EXE. The .13 launcher installed the signed update on populated data and preserved posts, drafts, venue branding and a custom palette. The separate permanent EXE refresh preserved the active data and saved startup path. |
| Chrome desktop and touch emulation | Admin, editor, appearance previews and story playback were exercised. The final appearance cadence run observed uninterrupted MP3. Another run reported a pause. Some Chrome jobs required process cleanup. |
| Physical and separate-device LAN | Samsung, Xiaomi, Fully Kiosk TV playback and independent LAN acceptance were outside the .14 run. Use the [owner device checks](LAB.md#pilot-acceptance-on-owner-devices). |

Older evidence is version-specific. The .9 Windows receipt `build/u9/VERIFICATION.md` and matrix `build/u9/MATRIX.md` cover the signed .7 → .9 upgrade and the .9 → test .10 maintenance scenario. The .10 fixture used a laboratory key. See the [verification history](TZ_PROGRESS.md) for environments and results.

## Development baseline

Use this once for check 00 on the Windows development computer. Start a private PowerShell session in the [assigned checkout](../AGENTS.md#assigned-working-copy). Verify the Git root, common metadata directory, upstream, starting revision and both sets of edits. Read the actual remote tip. A missing remote result stays unverified. Run in the [project environment](../README.md#environment) with [disposable data](#isolated-data).

```powershell
git rev-parse --show-toplevel
git rev-parse --path-format=absolute --git-common-dir
git status --short --branch
git rev-parse HEAD
git diff --stat
git diff --cached --stat
git ls-remote --exit-code origin refs/heads/kiosk-light-v1
```

Check each result before proceeding. Resolve a wrong root or branch before testing. Preserve all unrelated changes. Record the observed exit code of each test separately. Run the existing [Python and four Node suites](#running-checks) first. During 00 omit `compileall` to avoid writing bytecode. Use the existing `-B` flag and set `$env:PYTHONDONTWRITEBYTECODE = '1'` in this session. For browser tests use the following isolated runs.

```powershell
$python = '.\.venv\Scripts\python.exe'
$runRoot = Join-Path $env:TEMP 'ScreenAxisChecks'
foreach ($case in 'smoke', 'admin', 'story', 'tv') {
    & $python -B -m tools.browser_checks --scenario $case --runs-dir $runRoot
    $result = $LASTEXITCODE
    Write-Output "$case exit code $result"
}
```

Inspect each new `run.json`. A clean pass requires exit zero, `outcome` equal to `passed`, `forced` equal to `false` and empty `remaining_pids` and `remaining_ports`. See [managed checks](#managed-windows-browser-checks) for ownership and cleanup. Do not count the smoke run as an editor, audio or hardware test.

Compare the starting status, revision and tracked edits again before recording 00. Run `git diff --check` and `git diff --cached --check`. Report missing tools and prior defects separately. Resolve routine test setup independently in an isolated environment, then rerun the affected check. Avoid touching a working installation or generating new application code to make the baseline pass.

## Stage verification

Use targeted checks after a local change. At a stage boundary run the [full source checks](#running-checks), changed user journeys and applicable [device tests](LAB.md#test-sequence). A passing suite at a different commit cannot establish the new result. Reuse valid evidence for an unchanged candidate instead of repeating it for a documentation-only checkpoint.

| Stage | Additional evidence |
| --- | --- |
| [A](../PLANS.md#a-protect-existing-behavior) | Compare [route expectations](../tests/test_mvp_smoke.py) and [installer probes](../kiosk/updates/health.py) on the original version. Include an open draft and a published story. Separate expectations from measured responses. |
| [B](../PLANS.md#b-change-the-interface-during-playback) | Record page and content versions, before and after visuals, an uninterrupted story, failed switch and draft survival. Run `feed-repeat`, `tv-cycles` and the affected appearance and editor cases. |
| [C](../PLANS.md#c-keep-two-windows-screens-playing-offline) | Check the [launcher](LAUNCHER.md#isolated-verification), [offline update](#offline-update-checks) and two real Windows processes on separate machines. Prove a cold start on both without even a local server. |
| [D](../PLANS.md#d-publish-from-an-approved-computer-or-phone) | Verify phone touch, keyboard, authentication and publish retry with the Android package. Record Android TV emulator resolution, remote, updates and startup independently of the physical Samsung. See the [owner-approved lab scope](LAB.md#test-sequence). Keep browser and native app evidence separate. |
| [E](../PLANS.md#e-deliver-to-selected-screens-and-protect-management) | Use private and public fixtures on the same server. Verify browser denials, personal permissions, reconnect receipts and recovery. Keep the prior login expectations for the bridge build and test restricted mode separately. |
| [F](../PLANS.md#f-update-a-site-and-recover-from-failure) | Rehearse the signed chain, interruption and recovery with a post written after the switch. Measure all assigned targets and actual transferred bytes. Separate supported devices, untested combinations and user observations. |

Save local evidence under an ignored run directory. Record the tested identity, scope, command, concise result and remaining conditions in [progress](PROGRESS.md). If a check fails, follow the [retry policy](CODEX_WORKFLOW.md#stop-repeating-failed-work). Never translate unavailable hardware into a pass.

## Two-backup wizard

Run `python -B -m unittest tests.test_backup_check` on Windows with the [build environment](BUILD_AND_RELEASE.md#independent-backup-check). Include the existing offline recovery and release boundary tests below. The native harness creates disposable certificates in memory, checks a temporary encrypted pair and removes only its own files. The Python suite checks discovery, size, protocol interruption, replacement, privacy, missing references and retry after a failed write. No owner key is needed.

For a GUI exercise run `python -B -m tests.backup_check_fixtures` separately. It creates a clearly labelled LAB ZIP and a separate disposable fixture archive under ignored build output. Use only these fixtures on PC4. Retain the matching pair of archives for the duration of this run. Use a new ordinary local profile, disconnected adapters, no shared folders, clipboard, drag and drop or real media. Exercise a path with spaces and Cyrillic. Leave the independent-PC confirmation off. Verify one empty masked field, one submission, two valid identities, the separately encrypted file, damaged bytes, selection ambiguity, cancellation, interruption, a retry of the failed role only and refusal of both identities by the actual owner build. Change the source after selection to exercise snapshot retention. Compare the personal certificate store and original bytes before and after. Compare paired reports beside the executable and inspect them for secrets, paths and unexpected IDs. Confirm no private material or test driver enters the owner kit. Record physical media, manual checks and simulated failures separately.

## Offline key recovery checks

Run `python -B -m unittest tests.test_recovery_kit tests.test_build_completion.Completion.test_release_review_never_calls_private_operations` on Windows with the [build prerequisites](BUILD_AND_RELEASE.md#build-workstation-and-runtime-prerequisites), the approved public Android receipt and the reviewed JDK. Missing public inputs cannot establish owner trust. The fixture uses an anonymous pipe, the existing Java generator and a separate, temporary profile directory. Check an unchanged encrypted file, new markers, inherited ACLs and a successful Java reread via the existing initialization path with creation disabled. The same certificate under another alias must fail. Exercise inventory mismatch after rewriting the local sums and unexpected files.

For PC4 use only a verified [tool ZIP](BUILD_AND_RELEASE.md#offline-recovery-kit) and the separate [LAB harness](../tests/RecoveryLab.cs) compiled with `tests.test_recovery_kit.lab(new_directory)` on the build host. Use a new disposable ordinary PC4 account matching `AxRec` plus twelve lowercase hex digits. Verify both file hashes before execution. Disconnect both adapters, removable media, shared folders, clipboard and drag and drop. Extract to a path including spaces and Cyrillic. Run `RecoveryLab.exe` with the extracted Recovery directory as its only argument. Require exit zero. The harness pins its own generated public references in memory, separately tests the actual owner executable's inventory and rejection of both test identities, and attempts persistent Windows recovery only in that disposable PC4 account. Test cancellation, bad passwords, damaged and foreign files, a changed source after verification, interrupted staging, stale markers, occupied destinations, second attempts and source preservation. Remove only the test task, profile and working area. Verify cleanup and network state. Keep real media away from PC4. This does not count as an independent recovery of the owner's real key.

## Running checks

For [build automation](BUILD_AND_RELEASE.md), run `python -B -m unittest tests.test_build_runner tests.test_clean_delivery tests.test_android_build tests.test_prepare_bridge`. Use Windows for CNG, DPAPI, actual BAT exit codes and desktop checks. In a separate fresh run inspect the LAB installer on both Windows versions, verify the signed update against that same installation and keep RELEASE PREPARE inputs off devices. Read each run's `report.json` and compare every listed digest before approval. See [the build receipts](PROGRESS.md#current-preparation-outputs) for the exact tested inputs.

Use `python -B -m unittest tests.test_android_custody tests.test_build_steps tests.test_build_completion` for the [completion workflow](BUILD_AND_RELEASE.md#check-and-finish-a-build). The tests use random temporary data only. Check exclusive creation, cancellation simulated with KeyboardInterrupt before generation, interruption, a second attempt, changed source, damaged copy, hard links and cleanup. Deny reads of the original while opening the temporary copy through Java. Keep a real owner backup and a recovery test on a separate approved workstation as distinct results. Never sign a sample to test a production key.

The 15-combination matrix uses fixture binaries with real format 2 manifests, LAB signatures and site inspection. For actual delivery, run a separate Web-only trial and an all-component trial against the same original versions in different temporary sites. Test `--prepare-only` and `--until-outer`, explicit IDs, an interrupted final step, wrong base, altered reports, modified hashes and stale acknowledgment. Require a verified launch on each updated device after restart. Never report an approval request as activation. The end-to-end private-operation guard test uses a Web-only update. Separate component tests reject release signers and verify the four-part preparation boundary. For RELEASE, expect a successful preparation and an explicit waiting result from completion, with no private key access, signed APK, installer, final package or automatic authorization.

Run `python -B -m tests.check_release_boundary INSTALL_ID UPDATE_ID` as a separate process on a prepared RELEASE installation and its matching update. The Python audit hook blocks signing file opens and signing commands in the runner, including any apksigner invocation. The isolated renderer can create and read its own temporary Flask session keys. The build hashes the public script source without running it. The hook cannot inspect arbitrary child-process internals. Check the real archive inventory and unsigned APK independently as well.

For the negative BAT check, pass `--batch --parts web --mode lab --base <release-id>` to `Build_Update.bat`, then use `--mode release` and the LAB ID instead. Require exit 1, a failed report with the required base type and no new delivery in either case. For a live LAB check, publish to an approved display before staging the all-component package. Confirm that the installed server and Web versions advance after restart and the display receives only its own client bytes. Add a second targeted post and restart again. Verify both posts, the original approvals and any pending system confirmation. Record component activation separately from download.

For admin layout, password controls, logo cropping and kiosk home fit, run the managed Chrome case twice.

```powershell
python -m tools.browser_checks --scenario admin
python -m tools.browser_checks --scenario admin --mobile
```

The case uses disposable credentials, posts and branding. It covers both account forms, the three translated display shortcuts with both session choices, fresh credentials from the feed, the maintenance write gate, the settings anchors, logo cropping and diagnostics export. The mobile case emulates a touch viewport and a shorter viewport representing the space above a keyboard. A physical phone check is separate.

Run the live feed repeat check with Chrome audio enabled. It observes two full story cycles and the start of the third using an actual MP3. The runner closes Chrome cleanly and starts it again in the same isolated profile for a pinned photo and then for a pinned story. The case checks restoration after a failed first poll, stored off state, an unavailable ID and storage errors.

```powershell
python -m tools.browser_checks --scenario feed-repeat --autoplay --close-timeout 15
python -m tools.browser_checks --scenario feed-repeat --autoplay --mobile --close-timeout 15
```

From the workspace root with the [local environment](../README.md#environment), run the Python suite and the standalone Node scripts.

```powershell
.\.venv\Scripts\python.exe -m compileall run.py serve.py update_entry.py kiosk
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
node tests/test_kiosk_request_security.js
node tests/test_tv_updates.js
node tests/test_story_player.js
node tests/test_display_diagnostics.js
```

For a focused run, give unittest qualified test names. In a Git checkout, apply `git diff --check` to the files in scope.

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_mvp_smoke tests.test_upload_limits
```

| Area | Focused checks |
| --- | --- |
| Startup, routes, cards, tags, settings | `tests.test_mvp_smoke` |
| Appearance, old database, saved and applied palettes, offline launcher | `tests.test_appearance`, [managed appearance checks](#managed-appearance-checks) |
| Account setup, rename, password recovery and session revocation | `tests.test_credentials`, `tests.test_session_security` |
| CSRF, throttling and kiosk unlock | `tests.test_request_security`, `test_kiosk_request_security.js` |
| File, image, form and request limits | `tests.test_upload_limits` |
| Draft recovery, publication, screen targeting and authenticated preview | `tests.test_post_editor`, [publication walkthrough](#publication-editor-and-preview) |
| Feed gestures, timer, filters, pause and playback information | `test_story_player.js`, [feed walkthrough](#feed-playback-and-input) |
| Slideshow changes, hiding posts and empty-state recovery | `test_tv_updates.js` |
| TV caption timing, resize, both completion orders and blocked story audio | `test_story_player.js`, [TV walkthrough](#tv-photos-and-caption-playback) |
| TV story restarts, actual MP3 position, and stale tabs | [Managed TV cycles](#managed-tv-story-cycles) |
| Benchmark reporting and cleanup | `tests.test_baseline_measurement` |

## Managed Windows browser checks

Run the current story editor in a fresh Chrome profile and against isolated fixtures:

```powershell
python -m tools.browser_checks --scenario story
```

Use `--mobile` for Chrome touch emulation and `--visible` for a visible test window. The same command accepts `--scenario photo`, `tv`, `playback` or `smoke`. For playback, `--case-arg repeat-kiosk` selects the kiosk with a repeating excerpt and `--case-arg once` plays the one-shot version on TV. The optional `--chrome` and `--node` arguments select executables. Local PowerShell shims use the project environment by default or `KIOSK_BROWSER_PYTHON` when set.

The runner assigns each process to a Windows Job Object during process creation. The job handle is excluded from inherited handles, so an abrupt runner exit terminates its whole tree. Each run uses a unique profile and Waitress directory, with ports chosen by the OS. Readiness requires the expected process owner and per-run server identity or Chrome WebSocket path. If Chrome times out during the version probe, the runner rechecks ownership and endpoint identity within the original startup deadline. An HTTP response from another listener is insufficient. [Windows process attributes](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute) · [Windows Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)

The runner requests `Browser.close`, waits for the browser tree, then shuts down its server. The Job Object terminates any remaining children after the grace period. A normal passing check requires graceful cleanup, `remaining_pids: []` and `remaining_ports: []` in the run's `run.json`. Inspect the test, browser and server logs in that directory if any stage fails. Use Ctrl+C or the run's `cancel` marker to request cleanup. The runner leaves profiles and databases available for inspection. [Chrome DevTools Browser.close](https://chromedevtools.github.io/devtools-protocol/tot/Browser/#method-close)

`python -m tools.browser_checks.lifecycle` runs the Windows lifecycle matrix. It checks ten consecutive and two overlapping runs, an assertion error, timeout, cancellation, runner termination and a foreign DevTools listener. It also checks that a separate visible control browser keeps the same window and endpoint. `python -m tools.browser_checks.launcher` checks the production fullscreen launcher with its own `instance/browser/chrome-<port>` profile.

### Managed TV story cycles

For versioned pages, use `python -m tools.browser_checks --scenario tv-cycles --autoplay --case-arg pages --script tools/browser_checks/display-pages.cjs --close-timeout 15 --timeout 180`. The test serves static localized HTML and assets from the archive and compares them with live playback. It blocks live page and display requests during the saved-page comparison. The story media still comes from the isolated server. The test switches prepared control styles using files in the private run directory, checks a rejected render and an interrupted download, and writes screenshots and `display-pages.json`. This is separate from signed activation or a disconnected cold start.

Append `--case-arg edge` for a frozen and resumed tab, multiple posts, an empty screen, restored playback and a separate editor with a blocked draft save.

```powershell
python -m tools.browser_checks --scenario tv-cycles
```

The default case measures native MP3 playback and slide changes on `/tv` over three complete cycles. The isolated story has two five-second photos and an excerpt from 8.5 to 18.5 seconds of the MP3. Use `--case-arg repeat`, `once`, `delay`, `caption` or `transition` to check a three-second excerpt, delayed sound, extended caption reading or release of audio when a second post takes over. The results are in `tv-cycles.json` beside the cleanup record in `run.json`.

To reproduce a version mismatch, supply the saved `story_player.js` from the affected Windows package with `--case-arg compare --case-arg $legacyPlayer`. This case swaps the player response on the isolated server and checks the old tab before reopening it. For an installed TV, identify the process listening on the serving port and compare the SHA-256 of its `/static/js/story_player.js` response with the expected package. Reopen `/tv` and check three cycles on the actual device to verify audible playback.

### Managed appearance checks

```powershell
python -m unittest tests.test_appearance tests.test_request_security tests.test_launcher
python -m tools.browser_checks --scenario appearance
python -m tools.browser_checks --scenario appearance --mobile
```

The managed scenario opens Home, Feed, TV, Admin and authenticated settings in separate tabs on one isolated server. It checks unsaved colors across all four previews, read-only admin navigation and account controls, and screen assignments with an empty database, single-screen posts, a shared post, a draft, a blocked photo and a hidden last post. It applies themes during MP3 playback and checks cancellation, saved edits, restoration and deletion. It leaves screenshots, measured audio positions and the cleanup receipt in the run directory. The mobile case uses a 390 × 844 Chrome viewport with touch input for theme actions. Verify the native color picker and physical phone or TV separately when available.

For a Classic regression image, compare `/kiosk` in the same Chromium version, viewport, display scale and branding, after the entry animation. For the EXE test, open a copy of the packaged launcher with an isolated database and loopback port. Apply themes, stop the worker and confirm the launcher retains and reloads the applied palette from SQLite.

`python -m tools.browser_checks --scenario appearance --script tools/browser_checks/home-preview.cjs` compares the unmodified settings page's Home iframe with the live kiosk at matching viewport sizes. It captures desktop 1440 × 900, mobile 390 × 844 and short landscape 720 × 340 and 570 × 430 views. It also checks vertical scrolling to the action with long custom text at 360 × 640.

## Isolated data

Reuse the temporary app configuration in [test_mvp_smoke.py](../tests/test_mvp_smoke.py). Put the database, private and public uploads, and instance directory under a disposable root. `BASE_DIR` and `STATIC_FOLDER` must match the test files' layout. [BrowserClient](../tests/browser_client.py) reads a rendered session token for normal Flask test submissions. Use a raw test client to check that a missing token is rejected.

Use synthetic JPG or PNG photos. Wide, tall and square patterns help check image scaling. If present, `upload-test-data` is an optional untracked fixture library. Managed browser checks generate their own disposable images.

## Browser walkthrough

These walkthroughs describe the existing browser release. During the transition, run them against the applicable compatibility build. Verify the approved clients and public-only browser behavior against the [new access checks](../PLANS.md#e-deliver-to-selected-screens-and-protect-management) before switching. Keep the two sets of evidence separate.

PC4 and PC5 run on the dedicated VM host. From the development laptop, [verify the assigned guest over SSH](LAB.md#connect-with-ssh) before a Windows test. For Android, [identify the dedicated Samsung phone over USB](LAB.md#samsung-by-usb-with-adb). Check direct Wi-Fi delivery separately from ADB forwarding.

Run `python -m tools.browser_checks --scenario admin` and repeat with `--mobile` for the Account and System settings forms. Check that Cancel clears entries and returns focus, that changing either credential keeps the other one, and that validation reopens the appropriate form at the affected field. For System settings, save twice, crop and cancel a logo, then submit an invalid selection. Verify focus reaches the inline result, the saved logo remains published after an error, and the settings confirmation appears once beside Save.

1. Start a disposable server and open the kiosk cards and TV pages before editing.
2. In Posts, save a draft with an image and a tag. Confirm preview shows the image and the public API omits the draft.
3. Publish it for both screens. Observe a new version, the public card and its image, then verify both open pages update without manual reload.
4. Add a second card for slideshow work. Check one transition, then hide a card and verify the corresponding display change.
5. Check the targeted error or empty state and record the result with the viewport and browser used.

Report what each check established. Keep source/Flask, identified packaged Windows, desktop/mobile Chrome emulation and owner physical-device results separate. Record the runtime build ID, archive and package SHA-256, source release and schema in the release acceptance matrix. For documentation-only changes verify links, routes, symbols and commands. [Task map](README.md#task-map)

For unchanged-photo recovery, interrupt the active image request in an isolated browser, restore it at the same URL and verify it becomes visible on both `/kiosk/feed` and `/tv` without changing the content version, document, active card or soundtrack. Keep a photo unavailable long enough to observe backoff. Repeat for a pinned card, two publications and a story. Check the operator upload-limit message in Chrome and run the separate Windows HTTP 413 check.

### Publication editor and preview

Run `python -m tools.browser_checks --scenario story --script tools/browser_checks/editor-recovery.cjs --close-timeout 15` for offline IndexedDB recovery with an unsent image, followed by a lost successful publication response. It checks the original operation receipt, one publication request, one post and one version increment.

1. Follow the Posts link and sign in from a direct editor URL. Check 404 for the old prefix, including edit and delete. Upload a test photo, enter a caption and publish to the kiosk. Verify the TV snapshot contains no reference to that post.
2. Open a story on a phone. Choose several photos. Drag the handles and try the move buttons and keyboard. Rotate and crop one photo, set a custom duration and add its overlay. Use a separate long post caption. Add MP3 on the audio lane, move the photo row along its waveform, and check a 30-second excerpt repeated through a 50-second story in the joint preview.
3. Reload and verify the draft fields and files. Try an invalid or interrupted upload and verify retry and the old published data. Compare the two previews with the actual kiosk and TV after publishing. Preview pages and media require sign-in and do not increment the public version or report a display ID.
4. Change an existing post between kiosk, TV and both. Confirm the active displays keep other current posts and advance to a remaining post if the current one loses its target. Check an empty display when no matching posts remain.
5. Test a one-shot and looping segment. In the kiosk, swipe and use hold and Space while audio is playing. On TV, use a caption that runs longer than the story. Test a blocked-autoplay profile independently of the permitted playback. Repeat a legacy full-track story after opening a previous database.
6. On the assigned phone, open the editor with the [USB lab procedure](LAB.md#samsung-by-usb-with-adb). Check portrait, landscape and the actual soft keyboard. Record physical Xiaomi playback and audibility separately from Chrome.

### Feed playback and input

1. On a story with MP3, start sound with the speaker and advance to photo two. Click or tap the open frame briefly, then hold for more than 300 ms. Observe the segment and audio stop during the hold and continue on release. Repeat with audio at zero and with a silent story.
2. Drag or swipe in both axes. Inspect the prepared neighbor fill midway through a vertical drag. Cancel with Escape or a canceled touch and check that the current post stays in view. Try a diagonal and confirm it performs one action.
3. Use the wheel or a vertical trackpad gesture for posts and a horizontal trackpad gesture for photos. Keep scrolling through a gesture's momentum and check that it advances once. Verify arrows and Tab, then focus the feed and toggle pause and resume with Space. Test controls and long-caption scrolling separately.
4. Open **Information** on photo two, compare the ID, image and playback times to the active media, wait more than five seconds and copy the details. Confirm the snapshot is stable, then close and compare the resumed positions. Repeat with an ordinary post, a silent story and muted audio.
5. Repeat touch and Information in both phone orientations. Record hardware input, injected browser input, browser audio state and audible playback separately. On a TV client verify that the story reaches its next photo and post on schedule.

### TV photos and caption playback

1. Publish a wide photo with a short caption, a portrait photo without a caption, and a three-photo story with MP3 and a 100-word caption in several paragraphs. Also try a long URL and a story with a missing middle image. Keep the test data isolated.
2. Open `/tv`. At Full HD, 4K, laptop, tablet and phone sizes, confirm that the photo fits, the fill stays within the photo area, and the caption, version and fullscreen button stay visible. A caption-free photo uses the full grid.
3. Use a timer and capture the beginning, a point during scrolling, and the final held lines of the 100-word post. Check the same image, caption and header bounds at each phase. Expect about 51 seconds. The final photo holds after the story ends. Repeat with a short caption and confirm the last photo gets its full interval.
4. While the text is moving, resize or enter fullscreen. On the assigned USB phone, use the [ADB lab procedure](LAB.md#samsung-by-usb-with-adb) and check both orientations. Confirm the same post and slide stay active, and that reading continues near the same place. Publish a change to another post and verify that the current caption and audio continue.
5. In a clean Chrome profile, confirm that rejected autoplay leaves a silent TV story which advances. With playback allowed, check audio progress and the absence of sound controls. On the Xiaomi, separately check audibility, remote volume, scroll smoothness, and text legibility from the usual viewing distance. On `/kiosk/feed`, verify the speaker is still available.

## Diagnostics and recovery

1. Prepare an isolated launcher package with a disposable administrator and a three-slide published story. Reserve its port in a separate process, open the launcher and locate the resulting bind error. Release the port, start the worker, then end only that worker and check the unexpected-exit report. Restart it and check the recovery time.
2. Open TV in two separate browser profiles. Interrupt the second slide's image request in one profile and verify the corresponding screen ID, post ID and slide. Interrupt content polling and diagnostic delivery for at least three polls. Restore connectivity and verify the original occurrence time, confirmed recovery and one stored case when the same delivery is retried.
3. Use **Diagnostics** in the launcher with the worker stopped. Select **Copy brief summary** and check the version and recent events in the clipboard. Open a journal entry and a report. Save **All logs**, **All reports**, **Current filter**, a report and **Collect everything**. Inspect the files and summary for correct filter results, read errors and the absence of seeded test secrets. Repeat review and downloads through `/admin/diagnostics` on an isolated LAN connection and check that direct links require sign-in after logout.
4. Run `python -m unittest tests.test_diagnostics tests.test_launcher tests.test_request_security` and `node tests/test_display_diagnostics.js`. Controlled tests cover archived logs, reports after rotation and restart, inclusive dates, duplicate delivery, retained recovery, sanitization and expiration after 30 days.

## Offline update checks

Run `python -m unittest tests.test_updates tests.test_update_maintenance tests.test_post_editor` for transaction and editor behavior. For exact delivery acceptance, install the signed target through the verified predecessor's packaged **Updates** tab on isolated populated data. To verify the target's updater behavior, use the target launcher with a separately signed successor fixture in the lab. Keep an editor open, hold a write across admission, verify HTTP 503 for a late request, and restore IndexedDB work using the same profile and origin.

Use the [full check commands](#running-checks) before packaging.

Use [PC4 on the dedicated VM host](LAB.md#development-devices). Transfer the exact legacy onedir build into an empty managed installation with disposable credentials and documented copies of its data. Record the version route and running process identity before the update. Install a signed build with the same schema and then a separately signed fixture build targeting schema 3 from schema 1. Observe both intermediate steps. Exercise the **Updates** tab and the optional external copy. Confirm access to the guest console before disconnecting PC4 from the Internet for the application test.

Preserve a verified copy outside of the VM before injecting failures. After a failed authentication, altered package, incompatible source, unknown schema, insufficient disk space or file lock, compare the active record and content. For a failed migration, candidate-process failure or cancellation, verify the old server mode and inspect the report even with the server stopped. Interrupt migration on PC4 and power off only that guest during switching. On the next boot compare the active pointer, schema, post IDs, media and story presentation, retry and then write a new post after success. Confirm later boots retain it. Test restoring an external copy into a separate empty installation.

Use the incoming Windows launcher to test a feature release. Publish the fixture through its editor routes and save both a new draft and an edit draft. Record the relational projection, media hashes, active theme, account ID, settings and server mode before installing. Compare the records before editing anything in the new version. Finish the two drafts, edit an existing story and create new posts. Restart and check that all edits remain visible on their assigned displays. Repeat from the same source build with the server stopped. Keep migration-failure injection and alternative signing keys in a separate lab installation.

## SCREEN AXIS readiness and observation

This is a test-site procedure for [check 22](../PLANS.md#f-update-a-site-and-recover-from-failure). Keep the [published pilot](PILOT_OPERATOR.md) separate. See [current evidence](PROGRESS.md#resume-here) for the actual builds, trial identities and unresolved dependencies. Do not deploy the disposable signing keys or use the isolated test database for real posts.

| Test surface | What the evidence supports | Limits |
| --- | --- | --- |
| Windows 11 build 26300, ordinary and elevated sessions | Server and desktop roles, full-screen Chrome, approved editor, signed delivery, receipt verification, local recovery | Isolated profiles. A simulated registry check cannot prove an actual sign-in. |
| PC4, Windows 10 Pro build 19045 in VirtualBox | Separate guest, real sign-in, cold offline pair with Windows 11, role setup, Portable round trip and recovery of a post written after a lab upgrade. The same data survived adoption and cold restart on server and Web .17. | Guest clock pauses affected early timings. The final .17 trial measured HTTPS receipts in a noninteractive session. The release signature is still required. |
| Samsung SM-A307FN, Android 11, WebView 159 | Touch, protected exit, native editor, offline file recovery and direct Wi-Fi discovery, pairing and two applied versions from PC4 | The offline frame returned after stopping PC4 and after sleep and owner unlock. Post-reboot verification requires another unlock. |
| Samsung post-reboot follow-up, Android 11 build 10 | After owner unlock the notification body reopened the offline TV poster without enrollment. The 720 × 1560 frame matched the pre-sleep reference. The reminder was restored to off. | This completes the preceding Samsung check. The phone required an explicit tap. Android TV used the Apps menu after reboot. |
| Android 16 AOSP API 36 phone emulator, WebView 133 | HTTPS download, system installer confirmation, installed APK hash and confirmed launch. A separate clean installation showed an empty server field and kept its new registration and empty publication across both app restarts. | AOSP approval does not establish acceptance on devices using Play Protect. |
| Android API 37 phone emulator | Permission denial and recovery, boot reminder, update prompts and recovery after a lost response | ADB replacement is separate from completing the system approval dialog. |
| Android TV 16 API 36 emulator, 1920 × 1080, WebView 143 | Launcher entry, remote focus, pairing, 720p and 1080p playback, sleep, wake, manual cold start after reboot, APK installation, hot page switch, digital mixer output and volume changes | Remote key injection and cached images cannot establish hardware remote behavior, physical TV sound or unaided usability. |

### Unaided publication

**Prepared local station.** Use the [current station record](PROGRESS.md#offline-recovery-and-observation-preparation) in the original ordinary desktop account. The local launcher and the three printable Russian materials are intentionally outside Git. Keep the local files together, including the print stylesheet next to the materials folder. Never run the generic build or rehearsal commands below on Trial22Desk.

1. Connect the assigned unlocked Samsung over USB. Use the existing project ADB server (5041 or the standard 5037) and keep phone port 18222 free for the reverse rule. Keep the earlier LAB app and profile intact. The observation client is **SCREEN AXIS TEST**, with a separate application ID, matching Verified17 page trust and management approval. No Wi-Fi claim follows from this route.
2. Run `.\build\axis-observation\Start22.bat` from the checkout. For a preflight that exits before handoff use `--check` instead. Keep the two display windows in the foreground in turn. Use **S** in the private console to compare the latest reports, two accounts, two grants, four registered screens and content version 3. Confirm the control portrait and hall flower, gallery offline and no active user sessions. Use Enter after each console command. Do not rely on accumulated historical receipts. A background display can omit its post ID. The phone's display heartbeat can expire during management. Verify its approved login page separately and keep the phone outside the staff grants.
3. Give only the task card from `build/axis-observation/Materials22` to the participant. Disable print headers and footers. The observer uses the guide and blank record separately. Expose only the computer photo in the adjacent `Photo22` directory and the phone photo in its dedicated Downloads subfolder. At handoff only, use `tools.prepare_observation Trial22Desk --show staff` with the project Python. Show no other account, technical window or report.
4. For each new post use **S**, record the ID and revision and check one current receipt. **G** starts the second recipient. Observe both receipts for that same publication without resubmitting. Record actual caption playback separately. Both task images already occur in the initial examples. Distinguish the new text and event IDs. Check the excluded control plus **P** for an anonymous read-only local browser view using the installation resources. This view is a test adapter, separate from the protected device transport. Before the phone task use **D** to quit the gallery and wait until the server reports it offline. Follow the [independent observation protocol](#participant-session), including interrupted editing. Never assist or prefill the record.
5. Sign out on both devices, close the editors, then use **Q**. Confirm that only the session's connections, processes and reverse rule are gone. Preserve any subsequent work separately. The baseline preflight intentionally stops if posts or drafts changed. If interrupted after authentication, preserve work, close both editors and follow the observer prompt. Never clear a session by directly changing the database.

**Generic preparation for a fresh stand**

The observer prepares the following Windows lab **before** the participant arrives. Use an ordinary interactive Windows account, Chrome, Node.js, the [clean lab builder](../kiosk/windows_client/README.md#clean-laboratory-build), and the two existing flower and portrait fixtures from `upload-test-data/images/webp`. The [preparation tool](../tools/prepare_observation.py) accepts a fresh stand name and a verified local build name. Use the [current progress record](PROGRESS.md#resume-here) for a prepared stand. Skip preparation and rehearsal on that stand. Keep all steps in the same ordinary Windows desktop account. A stand prepared in a restricted runner may have a different file owner and protected credentials. Prepare a separate stand in the intended desktop account if necessary. Preserve the existing access controls.

```powershell
python -B -m tools.prepare_observation TrialName --build CleanBuildName
python -B -m tools.prepare_observation TrialName --rehearse
python -B -m tools.prepare_observation TrialName --status
```

Preparation creates independent installations under `build/axis-observation/TrialName`. It publishes two private examples through the approved management client. Rehearsal starts the installed server and connects each registered profile in sequence through the Windows client code. It checks signed content, playback in three separate headless Chrome profiles and actual receipts at one of two and two of two. It closes the server and verifies a fresh encrypted backup by restoring it in a temporary directory. The backup in `backup/` and the digest in `recovery.json` are local lab evidence. Keep them separate from any later work. Use [the recovery guide](../kiosk/device_transport/README.md#transfer-with-the-original-windows-installation-available) for a new recovery point after later changes.

1. In that same account run `python -B -m tools.prepare_observation TrialName --show owner` privately to read the observer login. Use `--show staff` for the participant login and `--show backup` only for recovery. Each local window closes after 45 seconds. The stand uses randomly generated, trial-specific accounts. The access file uses Windows DPAPI. Do not copy the profile, photograph credentials or include them in notes. Retire trial access after the session.
2. Open `server/ScreenAxis.exe` first. Leave `gallery/ScreenAxis.exe` closed. Open `control/ScreenAxis.exe` (Архив) and `hall/ScreenAxis.exe` (Фойе). Keep each display in the foreground until its photo is visible and the server has received a fresh report. Use Alt+Tab on a shared monitor. Hidden Chrome pages pause playback reports. Allow two minutes since the last rehearsal for Галерея to show offline. Run `--status` for the loopback HTTPS port, publication version, screens and per-post totals. The observer should confirm two users, two grants and one existing post for each audience. Keep the report out of the participant's view. Return to the server and open **Publications**.
3. Before testing the phone, use the [assigned USB procedure](LAB.md#samsung-by-usb-with-adb) and the [matching lab APK](../android/README.md#build-and-test) from the same clean build. Use a fresh lab app profile or the approved server-change flow. Set up an unused ADB reverse port to the stand's HTTPS port. Connect the Android app to `localhost` and the phone-side port, compare the code and verification groups and approve the phone as a separate display. Grant [management](../android/README.md#management) after comparing all five words. Leave this extra display outside the two staff grants. Place only `phone.webp` in the phone's test image folder. Remove the trial reverse rule after use. This setup tests local use over USB, separately from independent Wi-Fi.
4. Sign out of any observer session and leave the participant with the approved applications, their own staff login, the photos `computer.webp` and `phone.webp`, and the target names Фойе and Галерея. Provide a different short caption for each run. After each publication the observer should bring Фойе to the foreground to check playback. Bring `gallery/ScreenAxis.exe` online only at the reconnect step below. To exercise a separate disconnected run on the phone, quit Галерея and wait for offline status again. Keep the Архив display online as a control. Use **Quit** on each dedicated display and stop the server last.

#### Participant session

1. Set up synthetic content, two named recipients, a third unassigned screen, a limited staff account and a verified recovery point. Check the approved Windows and phone applications. Disconnect one intended recipient before the task. Record application version, device models, number of connected screens, starting publication version and whether audio was audible.
2. Give the participant a photo, short caption and the intended screen names. Ask them to publish once from the computer, determine who received it, then repeat with different content from the phone. Do not indicate which controls to use. Record errors, hesitations, assistance, unexpected access, abandoned actions and elapsed time separately for each run. Keep passwords and private material out of observations.
3. Restore the disconnected screen. Ask the participant to determine whether the post is current. Check the original operation, a single stored post, progress from one to two matching receipts, and no content at the unassigned display or public browser. Record the time until visible playback independently of receipt time. Observe recovery of an interrupted edit and verify no repeated upload or duplicate post.
4. Stop the exercise on unintended disclosure, data loss, conflicting recipients, failed verification or a request for help. Record where help became necessary. A coached run cannot count as unaided. Preserve the affected data and logs. Start a fresh observation only after the relevant failure is understood.

### Stop and recovery

Pause an affected [screen update](../kiosk/windows_client/README.md#screen-updates). Confirm any protected kiosk exit with the administrator. Save current work before using **Quit** on the test server. Confirm the listener remains down and check each cached screen. An unconfirmed Windows application launch returns to the last verified installation. For server interruption, reopen the permanent entry point and verify its selected release, records, account access, grants and subsequent writes before resuming. Keep the failed slot for diagnosis. Use a new destination for [encrypted recovery](../kiosk/device_transport/README.md), verify the original is stopped, and reconcile revocations before admitting clients. Never replace a newer database with an old recovery copy.

The release decision remains with the owner after the approved lab coverage, unaided use and an exact predecessor-to-candidate rehearsal with release trust. Record the approved package hashes and rollback point before any separate deployment decision.
