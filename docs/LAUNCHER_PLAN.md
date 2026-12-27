# Windows application modernization

[Progress](PROGRESS.md#resume-here) · [Windows guide](../kiosk/windows_client/README.md#desktop-host) · [Verification](TESTING.md#embedded-windows-client) · [Delivery](BUILD_AND_RELEASE.md)

## 2026-12-27 | First-use review

Start at `481aab59`, installer `20261226-201945-38a0133c` below. The owner assigned PC5 as the isolated server for this review and the development computer as its client. Keep release acceptance 21/23 and the 115 previous LAB cases separate. P0 protects data, access and recovery. P1 blocks use, P2 causes confusion and P3 is cosmetic. Commit references below identify the implementation or test checkpoint.

| Phase | Problem, cause and priority | Change and acceptance | Evidence, state and next check |
| --- | --- | --- | --- |
| U1 | P1. Setup only extracts files. Launching again requests another directory. P2. Login and role settings are split. Most lessons hide the actual app | Walk the frozen product with a new profile before changing it | `ebba4615` Windows 11 isolated desktop at 125%, zero Start and Installed Apps entries, setup and local owner, lesson, draft, preview, publication and second edit observed. Local screenshots in `build/ux-lab/Before`. Continue media, pairing and removal on the corrected build |
| U2 | P0. Nested installations and locked files can cause data loss. P1. No maintenance entry | Per-user Inno registration, validated app markers, graceful stop, explicit removal scope, repair, retained data and separate Portable | `ebba4615`, `a4c893e`, `86ed81f` in progress. The installation checkpoint passed 67 tests, a pinned compiler probe and preflight package inventory. Windows 11 isolated desktop EXE `de72d596dbf2` verified Start, registration, cancellation, keep, reinstall and full removal. Evidence under `build/ux-lab/Installer`. The .19 trial retained a site, approved screen, signed Web, editor crop, draft and selection across removal and reinstall. Repeat from Windows Settings with the final build and paired data |
| U3 | P2. Account split across basic and advanced controls. Network ambiguity. Reveal missing in setup and confirmations | Group dependent fields and use shared password controls with reset and validation | `65d7c52` Source checks cover account grouping, setup validation, password reset and an authenticated local-to-LAN switch with rollback. PC5 created a site with LAN and startup enabled. A focus target partly under the sticky action bar led to the scroll correction in `86ed81f`. Recheck at small height |
| U4 | P1. An isolated sample card replaces the actual task. A second tab can report the wrong run | Reuse setup, pairing and home with safe state and Driver.js. Keep device and account results separate | `65d7c52` 26 actions on five full launcher topics, 58 account steps. Source Qt exercised pause/reload and publication. All 58 account tasks completed with a separate browser profile. Windows .19 resumed at action 7 of 12 and exercised a signed extra practice action. Verify final keyboard and editor continuity |
| U5 | P2. A first-post shortcut opens another list. Empty targets show an error before interaction | Verify the primary route, errors, focus, previews, drafts and recovery at different sizes | `65d7c52` Source Qt + browser feedback fixed the text-only preview, early target error, autosave and repeated publishing. `86ed81f` corrects a reproducible Qt crash with the MP3 picker, mode previews, upload retry and the empty TV covering navigation. Source picked audio after 110 s. Verify the picker again in the final EXE |
| U6 | P1. LAN and system installation lack a complete two-machine trial | PC5 server to a dedicated Windows 11 client, then Portable | Snapshot verified, Windows 10 build 19045 with a read-only input share. Combined installed by mouse, Start launched, window moved and corner resized, test site started. Windows asks for private LAN access. Direct host LAN route selects a tunnel. Require native input, network evidence and the rendered photo after an edit and reconnect |
| U7 | P1. Limited live Web contract, expired requests and loss of service | Fail closed on incompatible changes, verify recovery with the selected site and cache intact | `65d7c52` Contract 2 rejects unknown operations. LAB .19 rejected a signed higher dependency and applied compatible Web .19 over .18. Verify fault recovery, persistence, soak and the remaining L7 cases in a new freeze |
| U8 | P1. Earlier evidence spans several builds | Independent review, focused and full regressions, one identified clean LAB and owner screenshots | Independent first-use agent published text to a local TV. Reviewers found retained data, stale lesson, playback and damaged selection risks. Confirm checksums, remaining limits, disk use, source and remote branch |

Review criteria include [Windows forms](https://learn.microsoft.com/en-us/windows/apps/develop/ui/controls/forms), [Fluent field feedback](https://fluent2.microsoft.design/components/web/react/core/field/usage), [Windows removal metadata](https://learn.microsoft.com/en-us/windows/win32/msi/uninstall-registry-key), [wizard navigation](https://learn.microsoft.com/en-us/windows/win32/uxguide/win-wizards), [Qt WebEngine](https://doc.qt.io/qtforpython-6/PySide6/QtWebEngineWidgets/QWebEngineView.html), [Driver.js](https://driverjs.com/docs/configuration), [WCAG 2.2](https://www.w3.org/TR/WCAG22/) and [usability heuristics](https://www.nngroup.com/articles/ten-usability-heuristics/). Check role-specific choices, reversible steps, field-level help and keyboard focus that remains visible beside the target.

## 2026-12-26 | Embedded Windows LAB

Baseline `175a34a5`. The modernization uses a separate acceptance matrix. The product stays at 21/23. No change to release authorization or the independent participant requirement. Keep the existing training profile, owner results, original participant site and previously verified kits intact.

| Phase | Goal and implementation | Acceptance and observed results | State, remaining check and code |
| --- | --- | --- | --- |
| L1 | Audit startup, lock Python and Qt, inventory Chromium and freeze real pages | Baseline 438 tests. Windows 11 and an offline Windows 10 guest rendered the new launcher | Initial compatibility passed on a development build before `2032dc9`. Repeat the final artifact on a stable guest |
| L2 | Move tray, service supervision, sync timers and updates off the GUI loop | Closing a configured launcher keeps service and display active. Tested renderer, view, standalone controller and combined process loss. Deliberate exit stays stopped | Core recovery verified on `2032dc9`, `83a3df9` and `45aa866`. Test real power transitions and GPU faults |
| L3 | Recover ordinary settings, wait for the selected network and distinguish receipts from sync | A cold TV restored its cached picture and damaged settings without the server. Confirmed two deliveries across reconnects. Authenticated relocation and address uniqueness checked with fixtures | Partial `83a3df9`, `45aa866`. Repeat with delayed and changing LAN interfaces |
| L4 | Carry installer choices into setup, hide browser and port choices, simplify enrollment | All four fresh installs, protected owner approval, manual pairing and discovery checked. Default loopback and opt-in LAN. No external runtime download | LAB installation passed `45aa866`. Test actual sign-in, tray and portable movement |
| L5 | Use isolated Qt views for launcher, editor, kiosk and TV with a separate rescue path | Checked offline views, real editing, multiple sizes, editor storage, protected exit, Windows migration, Web appearance and rollback | Partial `2032dc9` through `45aa866`. Wider independent Web updates and native input checks remain |
| L6 | Extend Driver.js to setup before a site exists | Five topics, 14 role-filtered actions. Real appearance and window state, 12 safe demonstrations. Exercise account publication through authorized management | Partial `2032dc9`, `83a3df9`. Local and account cursors stay separate. Verify a continuous frozen journey |
| L7 | Build clean LAB media, review, measure and verify the full matrix | Packaged installer, extracted Portable, update and fault trials, independent UI, packaging, security and VM reviews | LAB available at `45aa866`. Complete outstanding scenarios below before product acceptance |

Tk timers previously drove window events, service restarts, software trials and approvals. The new controller runs its own Win32 scheduler. A failed callback leaves the next operation intact. Separate WebEngine processes bound the cost of a view failure and let the launcher release its renderer when hidden. This costs more memory and disk than using an already installed browser. The installer uses native Qt Widgets. Tk remains available to rescue a missing Qt installation. Previous launch paths remain for compatibility.

## LAB artifacts

The ready-to-open extraction is `dist/portable/Ready-20261226-201945-38a0133c/ScreenAxisPortable/ScreenAxis.exe`. Its complete tree matched the verified ZIP and the current user has direct access. The protected build workspace copy remains untouched. Use fresh data and separate directories. Do not apply a package from a different LAB identity. Choose **Server and display** for local setup, then **Training**. For a portable display extract the whole ZIP to a writable folder and run `ScreenAxis.exe`. [Portable profile rules](../kiosk/windows_client/README.md) still require approval on each PC.

| Artifact under the checkout | Bytes | SHA-256 |
| --- | ---: | --- |
| `dist/lab/20261226-201945-38a0133c/ScreenAxisSetup.exe` | 227735686 | `c9770c13f70473d914c7950263d991b2c45e0b56f9d5c7a1321cc10f2896ba66` |
| `dist/portable/20261226-201945-38a0133c/ScreenAxisPortable.zip` | 200559623 | `9c6e5f5b7641eebb1105793b862ab8e24be6eaf23038d9c87b919b5adc487c14` |
| Extracted `ScreenAxisPortable/ScreenAxis.exe` | 8128001 | `8cb279f18566b7aebef2b2b807beaaaa08f6a91cc89e65fa68514cf58299f7c1` |

`Build_Lab.bat` used application commit `45aa866dc6e978c146b3336e54a371a10ab295f2`. Build source digest `cf0cd475c1f7f411f0016ad79e746a6135a310560f218846b19d980e43f9539f`. Clean inventory and LAB signatures passed. Checked fresh launch and exit for combined, server, display and portable. Packaged server resumed with discovery, registration and signed empty content intact. A separate extraction of the exact ZIP started the Russian setup and closed with all 1474 hashes unchanged. The delivery contains no preconfigured site. The separate earlier teaching station remains on its original runtime.

## L7 scenario matrix

[===============-----] 89/115 passed (77%). 25 blocked, 1 not applicable. The separately reproduced MP3 selection crash requires a packaged retest. IDs use the owner's A–G numbering. Prefix each two-digit number with the row letter. A pass records the observed LAB scenario across the identified builds. It does not certify every OS, input method or the final binary for all 115 scenarios. Source-only evidence is distinguished below.

| Group | Passed | PASS | FAIL | BLOCKED | NOT APPLICABLE |
| --- | ---: | --- | --- | --- | --- |
| A | 14/15 | 01 02 03 04 05 06 07 08 09 10 11 12 13 14 | - | 15 | - |
| B | 12/15 | 02 03 05 06 08 09 10 11 12 13 14 15 | - | 01 04 07 | - |
| C | 12/20 | 01 02 03 04 06 07 13 16 17 18 19 20 | - | 05 08 09 10 11 12 14 15 | - |
| D | 10/15 | 03 05 06 07 09 10 12 13 14 15 | - | 01 02 04 08 11 | - |
| E | 17/20 | 01 02 03 04 05 06 07 09 10 11 12 13 14 16 17 18 19 | - | 08 15 20 | - |
| F | 13/15 | 01 02 03 04 06 07 09 10 11 12 13 14 15 | - | 05 08 | - |
| G | 11/15 | 01 02 03 05 06 07 08 09 11 13 15 | - | 10 12 14 | 04 |

| Group | Interpretation and reason for each gap |
| --- | --- |
| A · Installation | 15 needs a second stable PC to move the clean Portable kit and reapprove. |
| B · Daily use | 01 sign-in and 04 Explorer tray activation need an interactive Windows session with an isolated account. 07 still needs foreground switching with both views. |
| C · Recovery | 05 needs a real GPU fault. 08–09 transfer interruption and constrained disk need controlled storage or network faults in a guest. 10–12 restart, power loss and sleep need a stable disposable PC. 14 callback isolation was tested at source level. 15 authorized Web rollback was verified, automatic recovery from damaged active Web assets remains open. |
| D · Network | 01–02 require delayed and disconnected network interfaces. 03 used a restarted local endpoint. 04 and 11 moved identity and impostor tests used fixtures. 06–07 used loopback. 08 requires two discoverable LAN sites. 15 covers successful offline operation, without an external traffic audit. |
| E · Interface | 08 publication handoff needs one complete frozen run. 11–14 cover inspected language variants and layouts. 15 physical touch and 20 multiple monitors still require physical input or suitable hardware. |
| F · Updates | 05 interrupted updates were covered in the regression suite only. 08 needs the physical phone. 09–10 use build checks and unchanged trust pins. 14 covers the supported presentation contract. |
| G · Media | 04 has no video feature to exercise. 10 lacks hardware telemetry. 12 and 14 need prolonged playback and memory sampling beyond this bounded run. |

## Evidence and limits

### Frozen trials

- 2026-12-27 LAB `20261227-010951-7ea2b8f9` on `a4c893e`, installer SHA-256 `673e97c915200841716d9ba5cf7aabc4a5ef6174e2ea0525ff0f827f78280638`. PC5 Windows 10 19045 preflight found no installed Python or Qt or corresponding commands. The packaged launcher opened from Start, moved, resized from 1056×752 to 869×623 by corner drag and initialized a site. See local `build/ux-lab/probe` for A10–11 and E18.
- The same setup on an isolated Windows 11 desktop exercised native photo cancel, reselect, zoom and rotation. A draft recovered after closing, Web update and reinstall. A rapid double publish created one story. After editing and hiding a different post, the local 1920×1080 TV showed the new room and rotated crop. See `build/ux-lab/Novice` for B14–15 and G07. A genuine signed dependency on server .21 was refused on .19 (F04). The compatible signed Web package changed the accent, button order, instructions, resume navigation and an extra safe exercise without changing the executable.
- The following entries describe earlier migration trials.

- Windows 11 x64 build 26300. Packaged tests used disposable profiles, job-scoped processes and separate desktops. A clean kit opened all four roles. The installed browser profiles were never imported. A minimal PATH with only System32 was used for the media helper. The runtime carried Python, PySide6, Qt and the Chromium resources. The observed managed windows ran ScreenAxis and QtWebEngineProcess. No Chrome, Edge, WebView2 or standalone updater was needed. No proof of a machine entirely free of Python or Qt. Portable was checked on one PC.
- Windows 10 PC4 build 19045.5737, 4 GiB, four vCPUs, 3D disabled, offline. `AxisQtProbe2` setup SHA-256 `0ca04e3b801fe9dc808b9972ff7107ff6f79b522233eb8a39907b7831ee720eb`. The combined installation took 18 s, 1473 files, 439295413 bytes. Confirmed first rendered setup at 125%. Guest stalls and a VBoxHeadless memory error prevented a reliable extended run. The original guest snapshot and network state were restored. Do not extrapolate this result to the final installer.
- On `83a3df9`, a standalone TV with invalid ordinary settings and an intentionally stopped test server restored its options, kept the photograph and replaced a terminated Chromium renderer. Reconnecting gave a matching delivery, stopping and restarting the server gave a second distinct delivery. Terminating the standalone controller restored its windows. Restarting a combined controller also restored its embedded server. This tests the server in the controller's process. It does not simulate a separate Windows service.
- Frozen launcher checks covered both appearance entry points, yellow and 66% dimming across restart, resume, menu and skip-all, repeated shortcut activation, diagnostics, hidden operation, explicit exit and no surviving job processes. The final deep installation kept IndexedDB short, wrote local edits, saved the server draft and restored its text. Invalid and valid disposable exit codes respectively preserved and closed the kiosk. After the valid code the launcher correctly reported unconfirmed playback.
- A separate build from `45aa866` used disposable `QtSkin45` trust. Standard server APIs upgraded Web .15 to signed .16 and rolled back to .15. The frozen launcher used the same EXE `bafe87140527f8827d7b455484fbbaeb278fea3037750717b90aad45f894132e` for all three launches. Rendered green pixels on the main button went from 0 to 17745 to 0. Visually inspected actual frames at 1280×720, 1366×768, 1600×900, 1920×1080 and 2560×1440 at 125% scale. These are window dimensions on one desktop. Restricted colors, width, radius and plain existing hints can travel through Web contract 1. Arbitrary launcher pages, JS, new native commands and new lesson structures still need the paired Windows or server component.
- Format 2 LAB `20261226-200418-396836af` with code `83a3df9` targeted only the earlier `20261223-215500-38f511d6` lab. Confirmed a real predecessor starter, site and Web .17 with preserved registration, one selected post, excluded control and Windows and Android offers. A separate .16 to .17 Windows trial confirmed Qt playback and rejected a damaged V8 snapshot on restart, selecting .16. No production trust or signature. The Android offer used a simulated identity. ADB listed no phone in this run.
- JPEG, PNG and WebP decoded at 4200×3600 in the final playback helper in default and software modes. The bundled MP3 reached its end at 4.075 s. Element volume changed from 0.125 to 0.625 with output muted. No acoustic or system volume test. H.264 and AAC had no supported result. No video publishing workflow or extra codecs.

- With port 5443 held by a disposable loopback socket, setup proposed a different port. The frozen server actually bound the proposed port with the original socket intact. No LAN or autostart selection. The server warned before explicit shutdown.
- On a disposable copy of the final EXE an empty launcher script prevented readiness. After the test restored the file, the view recovered without changing process. The first harness waited for a second startup record, although recovery emits a distinct event. The corrected visual check confirmed the rendered page. Killing four successive launcher view processes produced three reopens at 6.65, 11.17 and 19.41 seconds, then one independent rescue window. The controller PID remained stable with no further restart during a 20 s observation. Separate tests with missing QtWebEngineProcess, a Chromium resource or the desktop template displayed one rescue window without Qt.

### Source, automation and review

- Python regression 438 before, 459 after integration, 464 after review, 466 on `45aa866` in 357.504 s. compileall, py_compile, pip check, four JSON files, 656 common translation keys per language, 80 Node syntax checks, four Node suites and Git whitespace checks passed. Managed Chrome smoke, admin, training settings and desktop checks passed with isolated test data. These are development tools.
- HTTP 200 on `/kiosk`, `/kiosk/feed`, `/tv`, `/preview`, `/admin/login`, `/api/version`, `/api/events` and `/api/tags`. The test management entry returned 302 before login and 200 with authorization. Normal management goes through the authorized client.
- Source Qt rendered effective 100%, 125% and 150% layouts. Nine first-publication actions completed in practice with no claimed hardware delivery. An ordinary generated WebP passed the real editor, crop, rotation and publication flow with two isolated approved players. Verified receipt and visible content separately on kiosk and TV before and after offline restoration. DataTransfer supplied the image. Native file selection still needs a manual check.
- Review identified unconfigured shutdown during discovery, stale child events, approval state, protected exit messaging and excessive Chromium profile length. Corrected and retested the affected paths. The final editor test used a 91-character installation path. The short profile retained its local draft database. Logs and screenshots are local. `build/qt-lab/OwnerReview` includes the installer, launcher, training, draft, recovery and signed Web comparison. Images 06 and 09–12 use real source Qt. Image 14 shows the earlier PC4 build. The remaining captures show Windows LAB executables at the respective checkpoints.

### Resource measurements

| Bytes | Earlier .16 LAB | Embedded LAB |
| --- | ---: | ---: |
| Setup | 44655413 | 227735686 |
| Runtime | 64095813 | 439303181 |
| Portable directory | 64095898 | 439303266 |

The previous sizes exclude the installed browser. The legacy Chrome comparison could not access its disposable playback profile. There was no matching receipt. Discard its CPU, memory and timing comparison. The error dialog referred to the legacy harness. No changes were made to system browser policies or personal profiles.

On Windows 11 `83a3df9`, combined kiosk under concurrent build load reached two windows in 24.94 s and the observed receipt in 37.1 s. Hidden playback after three shortcut cycles used four processes. Summed working sets went from 570.6 to 559.6 MiB over 20 six-second intervals. View and controller fault to window times were 4.12 and 7.77 s. The earlier unloaded TV probe took 7.66 s for both windows. Workloads differ. These figures do not establish a performance improvement.

The final combined TV run opened both windows in 3.54 s. First sample with the launcher visible recorded six processes, 1004.6 MiB total working sets and 2.821% of system CPU. Observed the first receipt by 21.2 s with the launcher closed. Reopened and hid it three times while retaining the same display. All 100 six-second intervals retained four processes and the receipt. Summed working sets decreased from 571.5 to 514.4 MiB over ten minutes. Median CPU share was 0.065%, maximum 0.499%. The view returned in 10.15 s after process termination and both windows in 7.47 s after controller loss. Local log files measured 464 bytes at the end. Summed working sets include shared pages multiple times. Recovery timings refer to window appearance. Content confirmation is a separate measurement. No comparable traffic or multi-hour stability measurement.

### Resume

Preserve the clean delivery and its trust boundary. Use a new isolated profile on a stable Windows 10 guest to verify the final installer, then run the remaining storage, network and lifecycle tests. Recheck Android on the designated physical device when available. Do not retry the same VM failure without new evidence. Review full transitive notices, corresponding source availability, library replacement rights and Microsoft runtime redistribution before any external distribution. No clearance for production.

Qt 6.11.3 uses the [Windows support matrix](https://doc.qt.io/qt-6.11/supported-platforms.html) and [WebEngine requirements](https://doc.qt.io/qt-6/qtwebengine-platform-notes.html). Recheck the Windows 10 floor, security patches, [WebEngine licenses](https://doc.qt.io/qt-6/qtwebengine-licensing.html) and [PyInstaller deployment](https://doc.qt.io/qtforpython-6/deployment/deployment-pyinstaller.html) before changing the lock. No optional proprietary codec build.
