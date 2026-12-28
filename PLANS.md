# SCREEN AXIS development plan

The target for `kiosk-light-v1` is one local Windows kiosk that can also serve the site. Staff publish once. Approved screens keep playing the last verified content when the network fails. No cloud account, separate server or internet connection is required to install and run the product.

This is the working specification for the SCREEN AXIS brief, revision 2. The six stages below replace the one-prompt-per-number instructions in the exported plan. Numbers 00–22 identify acceptance checks. Keep implementation steps inside the stage. Use [progress](docs/PROGRESS.md) to resume, the [workflow](docs/CODEX_WORKFLOW.md#autonomous-development) to decide when to continue and the [scenario map](docs/README.md#task-map) to locate existing code. The [.14 release](docs/TESTING.md#release-evidence) is the baseline. The targets below describe future work.

## A. Protect existing behavior

**Result.** A repeatable baseline distinguishes existing problems from regressions in the new work. Start in the [assigned checkout](AGENTS.md#assigned-working-copy). Use [isolated checks](docs/TESTING.md#development-baseline) and [the lab](docs/LAB.md#development-devices).

| ID | Evidence required |
| --- | --- |
| 00 | Before edits, record branch, source revision, existing edits, available device identities by role and observed test results. Compare the published version with any verifiable local installation. Record a missing target separately without delaying local tests. Run the Python suite, all four Node suites and isolated Chrome smoke, admin, story and TV scenarios. Record failures, skips and cleanup. Inspect display polling, unsaved work and the updater's entry, route and database checks. Distinguish a source review from an installed test. |
| 01 | Fill only demonstrated gaps in regression tests. Cover publication, media, ordering, drafts, retry without duplication, targeting, access, recovery, appearance, playback, languages and the inactivity timer. Review existing tests first. Show the prior behavior still holds and no passing check regressed. When existing coverage is sufficient, link the evidence. |

Observe 00 without editing the project. Capture that result first, then update progress and continue into 01 automatically. Keep application changes out of the baseline. Reproduce relevant pre-existing defects separately before repairing them. Do not silently adopt a defect as a requirement.

## B. Change the interface during playback

**Result.** On an open TV, a test button changes appearance without a new post, application install or server restart. Keep the existing editor and one shared player. Start at [version response](kiosk/features/api/routes.py), [polling](kiosk/static/js/display_poll.js), [story playback](kiosk/static/js/story_player.js) and [editor recovery](kiosk/static/js/admin_editor_recovery.js).

| ID | Evidence required |
| --- | --- |
| 02 | Add `web_version` to the existing `/api/version` response. Check it before returning on unchanged `content_version`. Verify neither, either and both versions changing, plus the old response with no new field. Preserve old clients, server identity checks, delay and retry behavior. No second poll or unconditional reload. |
| 03 | Separate authorized data from reusable pages, styles, translations and scripts. Run the TV first, then the kiosk, from the server and from a saved fixture without a live template request. Compare frame order, duration, captions, sound and appearance. Give each page version distinct resource addresses. |
| 04 | Switch two prepared page versions at a TV boundary or kiosk idle point. Verify empty, single, repeated and multiple posts, wake from sleep, interaction and an unsaved draft. Retain the current item, position where possible, sound and mode. Never discard work or mix versions. Interrupted downloads or a failed first render restore the prior pages without a reload loop. |

An already open .14 tab may need one initial refresh. Verify subsequent switches automatically. This stage uses test assets. Signed distribution follows in C and F.

## C. Keep two Windows screens playing offline

**Result.** Use PC4 on the [dedicated VM host](docs/LAB.md#development-devices) as server and display. Pair a second portable client on the development laptop. Publish a story using the existing editor and change only the pages. Disconnect the guest network and stop or isolate the test server too. PC4 can otherwise reach it by loopback. Restart both clients from cold and verify the same story and updated button offline. Restore the server and link, then check catch-up.

Apply the [client trust rules](#e-deliver-to-selected-screens-and-protect-management) from the first pairing. Verify signatures on downloaded pages before activation. Use the single staggered heartbeat and bounded downloads from [check 20](#f-update-a-site-and-recover-from-failure) from the first synchronization. The later stages exercise these mechanisms at site scale.

| ID | Evidence required |
| --- | --- |
| 05 | Extend the [existing installer](kiosk/updates/README.md) to inspect a signed file containing any compatible subset of pages, server, Windows client and Android client. Show contents, independent versions, dependencies and disk requirements before stopping anything. Reject damaged, unsigned or incompatible input. Keep the previous signed `.kiosk-update` format usable for the server. |
| 06 | Test a bridge from .14 using the previous format and preserving schema 1 and existing access. Verify which installer runs on the next launch, including the permanent entry point. Exercise a page-only update and recovery without a server restart. Record the exact source, package, trust environment and target. |
| 07 | On Windows 10 and 11 exercise offline installation with all prerequisites and bundled pages, server plus display, server only, client only and portable client. A second launch reopens the existing window. Preserve browser startup where supported. Test startup on sign-in, language, volume and mode. Moving a portable folder to another computer requires registration again. |
| 08 | Add device and permission storage only through a verified schema transition. Compare clean, populated, interrupted, retried and recovered installations. Preserve credentials, posts, drafts, settings, branding, media, sound and playback order. Apply these checks to each subsequent schema change. A page-only update never migrates storage. |
| 09 | Set the server name and initial administrator locally. Require existing owner credentials on an established installation. Approve local management without needing a previously paired device. A second screen manually selects the address and displays a six-character code (`XXX-XXX`). The administrator checks the device, names it and confirms. The code expires after five minutes, is single-use, cancellable and rate-limited. Store the approved server, language, volume and selected mode (kiosk, TV or management). Reject a different server. Pairing grants display access only. |
| 10 | Cache pages, settings, content and files. Download missing changes, resume interruptions and verify every file before switching the whole set. Keep the previous working set. Prove the two-screen scenario above, interrupted transfers, corrupt files, low space, cold restart and reconnect. Do not download unchanged images again. Enforce withdrawal and revocation as soon as contact resumes. Unpaired devices show connection setup. |

**Upgrade dependency.** The published .14 package accepts .13 with schema 1. Do not apply it to .14. The [existing installer probe](kiosk/updates/health.py) expects the old login, posts redirect, display data, tags and assets. Its [schema 2 and 3 transitions](kiosk/updates/migrations.py) are fixtures. Prepare the replacement checks in 06 before switching access or migrating real data. Validate storage internally and permitted responses separately. Never expose private content to satisfy an old probe. Use a matching test trust environment for development. Only an exact signed upgrade on the actual predecessor counts as release evidence in 21.

## D. Publish from an approved computer or phone

**Result.** A staff member can publish a story in one action from Windows or Android. A TV continues playback using the same web interface. Reuse the [editor and draft handling](kiosk/features/admin/README.md) and the pairing, storage and playback contracts from C.

| ID | Evidence required |
| --- | --- |
| 11 | Provide one Android installation package for phones, tablets, touch kiosks, Android TV and Google TV. Verify touch, remote navigation, focus, volume, offline launch and network permission denial and recovery. Record startup on boot and wake for each actual model. Offer a manual launch when required by the system. For laboratory acceptance the owner approved the designated Samsung and the existing Android TV emulator on 2026-12-23. Verify menu launch, remote focus, Back, fullscreen playback, sound and volume, network loss and return, sleep, boot, supported resolutions, application and page updates, and retained registration and content. Distinguish emulated evidence from phone evidence. Physical TV and hardware remote compatibility are future tests, outside this lab gate. |
| 12 | Discover servers, retry and support manual address with a prefilled port. Verify empty results, duplicate names and finding the same trusted server after its address changes. Support scanning the screen QR code with an approved device, typing its code, entering an administrator-issued invitation on the screen, and administrator login after comparing verification words. Apply the same expiry and attempt limits to invitations. Never save the password. Require administrator approval to change servers. |
| 13 | In approved apps, verify personal login, preview, settings, photo and story editing, local draft recovery and publication on desktop and phone. Drop the reply after a successful save. Show pending verification, check the original operation and offer retry only if needed. No duplicate or media reselection. Preserve current work while offline. Require a personal login and an approved app for the new management path. Check migration or completion of drafts held in the old browser profile before retiring it. |

**Compatibility.** Keep Russian, English and German controls, the author's original text, text or photo posts, crop, rotate, tags, frame captions, 1–20 photos per story and 1–60 seconds per frame. Preserve MP3 excerpt, delay and repeat. On kiosk, verify gestures, filters, pause, replay and the 120-second idle warning with a cancellable 30-second countdown leading to autoplay for multiple posts. TV playback loops fullscreen, respects reading time and story length, hides controls and shows venue name and a localized empty state without posts.

## E. Deliver to selected screens and protect management

**Result.** Staff can see which target screens applied a publication. Public browsers show only shared material. Prove recovery and approved administration before disabling the old entry point.

| ID | Evidence required |
| --- | --- |
| 14 | Change a password and verify personal sessions end without interrupting playback. Verify administrator-only kiosk exit online and offline without opening management or caching the password. Exercise automatic certificate renewal and planned key rotation. If the new key cannot be verified from the old one, suspend management and updates while keeping cached playback. Restore an encrypted backup on a separate installation with the old server off. Verify prior device trust and later revocations. |
| 15 | On isolated data, verify public, targeted, hidden and draft records by direct requests as well as through the interface. Check lists, individual items, tags, display filters, previews, originals, optimized media, thumbnails, sound and diagnostics. Enforce access on the server for every request. Test the installer with restricted visibility before enabling targeting. |
| 16 | Personal accounts default to the screens assigned by the administrator. Show recipient count and list before publishing. Allow one screen, a group or a device type within those rights. Staff edit, hide or delete their own records. Administrators manage all records and grants. Recheck rights at send time, retain recipients on edit and preserve both concurrent versions on a conflict. |
| 17 | Confirm storage once, then count only matching applied-version receipts from selected registered screens. Exclude browsers, views, duplicates and obsolete acknowledgments. Disconnect one screen before sending. Prove 1 of 2 then 2 of 2 after reconnect without republishing. Show device name, mode, current post, version, free space, connection, last contact, progress and actionable errors. Treat a receipt as application of the intended version, independent of how many people watched. Verify rename, mode change, retry and revocation. An offline client must stop playback on learning that it has been revoked. Immediately drop hidden and deleted posts on reconnect. |
| 18 | After 13–17, restrict ordinary HTTP browsers to shared display routes `/kiosk`, `/kiosk/feed` and `/tv` and their necessary data. Verify denied private links, old sessions, [kiosk login and exit requests](kiosk/static/js/kiosk_controls.js), management, protected preview and software downloads. No public admin password prompt. Retest authorized management and local recovery. |

**Access and recovery.** Use verified HTTPS for approved clients, per-installation keys and short-lived device-bound credentials. Use established libraries. Administrators never install certificates manually. Do not bind server identity to an IP address. Bind new keys through prior trust during planned renewal. Back up files, settings, records, permissions, approved and revoked devices and trust data on a schedule to another medium. Keep the backup password separately. Check the archive and reconcile rights since the backup before admitting devices. Missing or compromised trust keys require pairing again.

**Visibility.** New targeted posts require an explicit shared-display choice for browser publication. Preview the mapping for legacy records, retain proven public reach without expanding it, and keep ambiguous content private pending review. Use synthetic data for this transition. Never enable private targeting alongside unguarded legacy endpoints.

## F. Update a site and recover from failure

**Result.** An administrator selects a single file, reviews changes and starts installation. Verify the whole journey on the test site, then report readiness and unresolved checks.

| ID | Evidence required |
| --- | --- |
| 19 | Test each component and every compatible subset from local media, including one file containing the server, pages, Windows and Android apps. One administrator review and approval must survive the server restart. Verify the combined server and kiosk role, preserve subsequent writes and never require a second file selection or installer for the same operation. Send each client only its signed compatible parts over HTTPS. Verify again on the device. Install dependencies first. Only trusted pages may use device functions. Keep the compatible set until success. A page-only switch needs no operating-system approval. Respect required system prompts for application installs. Show the cause and next action on failure. Start with one available device per platform, then small groups. Pause a failing rollout. Resume after reconnection or server restart. Distinguish downloading, offline, approval needed, error and confirmed launch. |
| 20 | Measure simultaneous site load with actual device counts. An edited caption arrives on every connected target within 60 seconds with no image retransfers while the editor remains usable. Stagger 30-second client reports, return change information in that response, cap transfers and bandwidth and back off on disconnect. Mark offline after two minutes. Test up to three spaced server restarts after a crash, stopping on success. A deliberate stop stays stopped. Show the cause after exhaustion. |
| 21 | Rehearse clean installation, the exact signed upgrade chain from the verified installed version, restart, migration, power loss and recovery on PC4. Record checksums and test both running and stopped server states. Verify old drafts, posts, playback, settings, accounts and trust. Make a new post after switching, recover and prove it survives. Never overwrite later writes with an old backup. |
| 22 | Observe an unaided person publishing from computer and phone on the test site. Confirm intended recipients, disconnected catch-up and recovery. Summarize actual hardware, platform coverage, limitations, stop and recovery procedures and the release decision still needed. Automated walkthroughs and emulators are supporting evidence. Production deployment remains separate. |

**Reuse.** Adapt selection, staged delivery and launch acknowledgments from [the earlier distribution code](https://github.com/German7464/Kiosk_v001/blob/719a664c79fcb5728618b7cf462494e981ffab29/kiosk/maintenance/update_distribution.py), [rollout](https://github.com/German7464/Kiosk_v001/blob/719a664c79fcb5728618b7cf462494e981ffab29/kiosk/maintenance/update_rollout.py) and [client receipt](https://github.com/German7464/Kiosk_v001/blob/719a664c79fcb5728618b7cf462494e981ffab29/kiosk/display/software_update.py) where compatible. Keep the Light installer and independent page delivery. Do not merge the old branch wholesale.

## Original MVP development plan

This historical checklist records the original implementation order. Use the [current scenario map](docs/README.md) for active development.

1. Create initial project documentation.
2. Create the base Flask project structure without feature logic.
3. Add application configuration and local server startup.
4. Add SQLite schema and database access layer.
5. Implement content version tracking and `/api/version`.
6. Implement event CRUD.
7. Implement tag management.
8. Implement system title editing.
9. Implement icon editing.
10. Implement image upload and Pillow compression.
11. Implement kiosk mode at `/kiosk` and `/kiosk/feed`.
12. Implement TV mode at `/tv`.
13. Implement preview mode at `/preview`.
14. Implement admin panel at `/admin`.
15. Add interface translations.
16. Add random delay protection for client refresh.
17. Apply the visual style based on the prototype.
18. Add Waitress startup support.
19. Add PyInstaller EXE build.
20. Perform MVP verification and documentation cleanup.
