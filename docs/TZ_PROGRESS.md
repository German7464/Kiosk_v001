# Specification and verification history

For the active SCREEN AXIS plan, resume from [PROGRESS.md](PROGRESS.md). Keep this earlier record intact.

Entries record the versions, environments and decisions of their original runs. Use [release evidence](TESTING.md#release-evidence) for the current published artifacts and [the scenario map](README.md) for current implementation.

## SCREEN AXIS 1.0.0-light.14

- TZ 17. SCREEN AXIS is the built-in fallback palette for the web and the stopped launcher. The theme editor keeps explicit selections and the Classic reset. The app brand is separate from the configured venue name and logo.
- TZ 15–16 and 21. Managed 1.0.0-light.13, schema 1, is the source for exact artifact acceptance. The stable paths, package identity and release trust are unchanged. The operator guide covers the separate replacement of only the two starter EXEs and their rollback.

## Kiosk Light MVP acceptance follow-up

- TZ 18 and 21, F12. Managed Windows .11 and .12 returned HTTP 413 on headers with `Expect: 100-continue`. They reset the connection once the client started sending a 20 MiB + 1 byte body. The common Waitress channel now returns the rejection and half-closes the response before discarding a bounded amount of outstanding input. The request size and processing limits are unchanged.
- TZ 21, A18. The HTTP tests run shutdown on the Waitress loop, check that its sockets and worker threads exit and surface loop exceptions. Each body and headers-only case passed three times on Windows, followed by 121 Python tests and all four Node suites.
- TZ 8, 12 and 21, A17. Isolated Chrome reauthentication after a controlled 8-second rollback of the session signer restored unsaved text and the selected photo from IndexedDB. The existing server draft was available before recovery and the restored changes saved after login. The operating system clock and application session checks were unchanged.
- TZ 15–16 and 21. Managed .11 is the update source for the next candidate. Exact launcher-button updates, guest power-loss recovery and increased Windows scaling require separate acceptance. The pilot remains on the closed trusted Wi-Fi with its dedicated Windows operator account.

## Kiosk Light MVP cosmetic candidate

- TZ 9.3 and 17. Post preview announces loading and clears the status when the iframe loads or the dialog closes. The editor uses the shared photo preparation text for saved frames and cropping. The existing upload status covers adding media through the save response. The draft, publication and playback paths retain their existing behavior.
- TZ 17. Menus, dialogs and editor photos use short opacity transitions. Reduced motion also disables the existing shared screen entry and flash transitions. Isolated Chrome layout measurements used Russian text in Classic and German text in Dark, starting at 320 CSS pixels. A short credential dialog kept the main action accessible when scrolled into view.
- TZ 15–17 and 21. The candidate uses the `f92b673` live preview fix as the interface baseline. Managed .11 is the candidate update source. The raw Waitress test reproduced a Windows connection reset before these edits, while the managed HTTP 413 check passed. Run exact artifact acceptance separately and publish only after the release gate passes.

## Live appearance preview

- TZ 17. Home uses the live kiosk viewport and layout, scaled uniformly inside the editor. Chrome comparisons used the ordinary settings page at 1440 × 900, 390 × 844, 720 × 340 and 570 × 430. Long mobile text remained scrollable at 360 × 640.
- TZ 8, 17 and 18. Feed and TV preview the published screen assignments in display order. Isolated Chrome checks covered empty content, each single-screen assignment, shared content, a draft, a blocked photo and hiding the last post. The admin preview uses the existing account screen and blocks its controls. Server checks verified authorization, unchanged session records and preserved pending notifications.
- Preview tabs reflected unsaved palette edits and left the applied theme and browser audio settings in place. The existing apply regression kept Feed and TV MP3 playback active. Evidence covers source and Chrome emulation. Packaging, installation and physical device checks are outside this increment.
- The final targeted Python run passed all 46 tests, and all four Node suites passed. Full discovery passed 120 of 121 tests. The standalone Waitress upload-limit test encountered a Windows connection reset. The managed server's HTTP 413 check passed.

## First pilot release preparation

- TZ 8, 15–18. The pilot candidate is 1.0.0-light.11, with SQLite schema 1 and a single compatible update source, managed 1.0.0-light.9 with schema 1. It incorporates the account, menu, System, Home sample and persisted feed repeat changes listed below.
- The owner approved the existing HTTP listener for both display and administration on the closed pilot Wi-Fi. The acceptance record separates automated source checks, exact Windows artifacts, Chrome emulation and owner physical-device checks.
- Update preparation validates the graphical candidate and keeps the selected data pair across interrupted handoff and stable-entry repair. The local point is mandatory, and a private copy on another disk is optional. Actual power-loss acceptance requires an isolated VM run.

## Separate account forms, display navigation and feed repeat

- TZ 8 and 18. Account uses separate, CSRF-protected username and password changes. Both actions use the current administrator's credential budget and revoke previous web sessions after a successful change. The display exit dialog uses the protected logout and an exact list of three display routes. A maintenance status poll with stale credentials returns 401 without clearing a newer session.
- TZ 4.2 and 17. System settings precede Appearance and retain both anchors. Matched the Home sample and live kiosk geometry in Chrome at 360×640, 720×340, 570×430 and 1050×725. All four standard layouts fit without vertical scroll. Long custom text remains scrollable.
- TZ 15.4. The display dialog yields to maintenance. The write gate rejects late logout and account submissions with HTTP 503. Existing editor recovery and receipt checks remain in the verification set.
- TZ 17. Windows Chrome desktop and touch-emulated runs retained photo 1 and story 3 through clean browser restarts in the same disposable profile. A failed initial display fetch preserved the saved selection until a valid list arrived. Missing IDs and turning repeat off cleared the stored choice.
- These source changes were measured separately before the .11 pilot candidate. They were outside the signed .9 release and that earlier test did not cover the standalone Windows updater. Physical device verification is pending.

## Administration during offline updates

- Scope: §9.3 draft preservation and §15.3–15.4 preflight, quiescence and update outcome. The signed .7-to-.9 transition preserves SQLite schema 1.
- The fixed runtime adds path preflight, an operation-bound admin status, a bounded write gate, local browser checkpoints and transactional editor receipts. The .5/.7 long-path preflight remains a source-side limit.
- The final signed package installed through the real .7 launcher on Windows. The six-post fixture had 47 matching files and 5.787 seconds of measured server outage. Existing IDs and credentials survived, and post-update edits persisted across restart.
- The final .9 launcher installed a separate test .10 while mobile-size Chrome was editing. A previously admitted MP3 write was preserved, later requests received HTTP 503, and browser text and the selected file were restored. The cancellation regression was retested with the launcher pipe still open.
- Separate native .9 runs confirmed the deep-path refusal before stopping, the managed profile's graceful Chrome shutdown and local draft recovery, and preservation of the stopped server mode.
- A Chrome regression run confirmed that maintenance closes an unapplied crop and the preview, takes focus, and remains visible when Escape is pressed.
- The release matrix distinguishes native launcher input, packaged worker checks, Chrome emulation and pending physical-device coverage.

## Account form and system settings feedback

- TZ 8 and 18. The account page collapses the optional password fields, and the server requires explicit password-change intent. Chrome desktop and mobile emulation checked login-only changes with filled hidden fields, independent visibility, keyboard disclosure, field errors and session revocation.
- TZ 5 and 17. System settings return one inline confirmation by Save. Logo-processing errors focus the logo section and retain the saved logo. Repeated saves, invalid crop, cancel and original reuse passed.
- TZ 15–16. Installed signed 1.0.0-light.7 from 1.0.0-light.5 through the native Windows Updates tab with the server running and stopped. The published package retains schema 1. The six-publication run had a 5.222-second outage. The stopped-server run used 36 publications and about 51.2 MB including the Chrome profile, and completed in 13.924 seconds with the server still stopped. The snapshots agreed before new edits. Both fixtures supported old credentials, continued drafts, old-record edits and new publications.
- A separate test-key package exercised schema 1→2→3, candidate launch failure, process interruption, a retry, an occupied file, a separate-volume space refusal and recovery from an NTFS VHD. VM power loss, Samsung and a physical TV remain pending.
- The .5 launcher reproduced a blocking preflight failure in a deep managed path with an ordinary Chrome profile on Windows with long paths disabled. The original slot and server stayed available. The next update task needs a verified transition for installations whose .5 preflight fails on these paths. The current package is ready for controlled review on verified paths.

## Administrator identity, settings and live feed repeat

- TZ 8 and 18. The account form lives at `/admin#account`. Launcher, HTTP login and offline update authorization use the installation administrator's record. A credential change retains its ID and revokes authenticated web sessions. SQLite schema 1 remains compatible.
- TZ 4.2 and 17. Settings use the shared navigation and separate the theme editor from the system form. Live feed repeat follows the selected post ID and uses the existing story restart operation for both frames and soundtrack. The TV and post preview do not expose this control.
- TZ 15–16. Installed the release-key-signed 1.0.0-light.5 package through the Windows Updates tab from isolated copies of 1.0.0-light.2 and 1.0.0-light.3. Schema 1 and the full database projection matched. The observed loopback outages were 6.05 and 5.73 seconds respectively. The upgraded GUI renamed the administrator with the server stopped and reset its password. The installed web server revoked prior sessions and accepted the new credentials from the direct and feed login forms.
- A separate test-key launcher rejected a damaged signature, restored the previous slot and stopped-server mode after installer termination during preparation, and accepted a valid retry with the renamed administrator. Local Chrome checked desktop and emulated mobile layouts, three languages, logo cropping and two feed story cycles with real audio. The physical Samsung was absent from ADB.

## Offline Windows updates

- TZ 15–16. Implemented the offline package, migration registry, separate Windows installer process and durable activation pointer. Added recovery snapshots, one-time import and a local diagnostic report. Source checks cover concurrent access, the known legacy format, an additive two-step migration, bad packages and recovery selection. Actual EXE and VM verification is recorded separately as each case is exercised.
- A Windows host run copied the exact legacy EXE set and imported its isolated content into managed release 1.0.0-light.2. The importer refused both a running source and a second import into the populated target. A test-signed release 1.0.0-light.3 preserved schema 1 and resumed the running server after about 10.5 seconds. Release 1.0.0-light.4 advanced from schema 1 through schemas 2 and 3. It retained the stopped server mode. Login, publication IDs, the story presentation, logo, theme, media and an edit saved after the first activation were preserved. The external-copy round trip used a separate installation on the same host volume.
- An isolated Windows process-termination run interrupted preparation during the migration phase. The permanent entry resumed the previous version and opened its server with the edit saved after the first update. A signed retry installed schema 3. The unknown-schema and occupied-file checks also kept the previous pointer. Source and Windows EXE checks do not establish recovery from VM power loss.
- PC5 was available to start, but the available SSH identity did not authenticate and the follow-up connection timed out. The VM switching and power-off cases remain pending. The native EXE window rendered the Updates tab entry. Windows automation could capture the launcher but could not activate the test window for interactive input.
- The final Windows builds embed separate production and test public keys. The production package updated 1.0.0-light.2 to 1.0.0-light.3 on an isolated copy with schema 1 and an 8.21-second outage. The legacy transfer retargeted the exact Windows startup registration in a disposable registry entry. The final test-key build passed both forward transitions. Windows Firewall blocked Internet access for the exact test executables during both runs, and all temporary rules were removed.
- The release-key owner exported the password-protected PFX. The local verification loaded its key with `EphemeralKeySet` and signed a fresh challenge. The standalone compiled entry accepted the signature using its embedded public key and rejected a modified challenge. The original nonexportable certificate remains in the Windows store. A second signing computer is outside the current verification scope.

## Admin workspace and launcher startup page - 2026-12-06

- TZ 4.2, 4.3, 5.2, 5.3 and 17. Added a shared administration layout, independent password visibility toggles, settings logo cropping with original retention, short-viewport kiosk home sizing and a configurable launcher startup destination.
- Managed Chrome covered direct sign-in and return to an existing editor, independent password visibility, mismatch, crop gestures, cancellation, save and reopening the logo original. The mobile case used emulated touch and a shorter viewport for the keyboard layout. On Classic kiosk home at 1280 × 720, the feed button's bottom moved from about 981 to 559 CSS pixels. The stock button also fit 320 × 640, 740 × 360, 1366 × 768 and 1920 × 1080. Long branding remained scrollable. Captures used the same fixture in Classic for the protected screens and included Classic and Dark for the revised admin pages.
- Opened, edited and republished existing photo post 2 and three-frame story 1 on an isolated SQLite backup with their media. The editor reopened both IDs. The story retained frame timing and its audio settings. The running installation was left in service.
- The packaged launcher opened all three configured addresses in a real Windows Chrome session. Kiosk home and feed used native kiosk mode. TV opened in a regular Chrome window. The Chrome profile switching probe observed a single main window at each step and released its process tree. The countdown buttons, settings round trip and password masking have source-level coverage. Windows refused activation of the interactive test window, so pressing those controls in the packaged window remains pending. Physical Samsung verification also remains pending.
- TZ 5.3. Exposed the existing launcher delay as a seconds control. Automated tests cover recalculating the deadline from server readiness when a new delay is saved, starting immediately at zero and persisting the value in the compatible settings file.

## Installation appearance - 2026-12-06

- Removed Bright Orange from the built-in catalog and restored the previously verified Windows package. All 851 runtime files matched across the replacement.
- TZ 17. Added six built-in presets and grouped them separately from personal themes in the picker. All 18 appearance and request-security tests passed, including contrast against the page gradient, panels and button colors. Managed Chrome applied each preset, verified keyboard focus and the selected fonts, and captured the desktop home and mobile Orange preview. The Windows package applied all six on an isolated database, and its kiosk, feed, TV and preview routes returned HTTP 200. Updating the stopped local package preserved the hashes of all 851 runtime files. Physical display checks remain pending.
- Contrast guidance follow-up. Placing a new background under an existing palette could reject several unchanged colors and report the rejection as a connection failure. The editor now saves valid color values and reports contrast as a warning. Failed requests use their localized validation messages. The 17 appearance and request-security tests and the mobile managed Chrome run passed. The updated Windows package was installed and restarted with owner approval. All 726 runtime files matched across the program replacement, and the running server returned HTTP 200 for TV and the updated editor script.
- TZ 5.2, 16, 17 and 21.1. Added an additive theme catalog and an independent SQLite snapshot for the applied palette. Existing installations use Classic. Saves and previews preserve the displayed palette. Application and the fallback from deleting an active theme update the content version atomically.
- The 1280 × 900 Chrome captures of Classic kiosk home before and after the change have zero differing pixels with the same branding. Managed Windows Chrome and the 390 × 844 touch-emulated run exercised the theme editor, four previews, palette changes, cancellation, restore and active theme deletion. During theme application, the original MP3 elements on the feed and TV advanced without pausing or changing the displayed frame. Both runs released their owned Chrome and server. Physical Samsung and Xiaomi TV remain pending.
- All 88 Python tests passed, including authorization and compatibility with a database without a theme table. The story, TV, display diagnostics and kiosk request-security Node checks passed. [Appearance test commands](TESTING.md#managed-appearance-checks)
- Windows x64 build `b31808623ca9ff0ff977b16043e1973a91fd1488` was verified on isolated data. Its launcher showed Classic, Dark and a custom theme, reloaded the applied custom theme after restart and displayed it with the server stopped. The packaged kiosk, feed, TV, preview, admin settings, publication editor and diagnostics each returned HTTP 200. A copy of the pre-theme installation database opened with Classic and retained all 10 posts, two drafts and their related records. The local program update in `dist/Kiosk_v001` verified 1,123 program files and preserved the hashes of all 726 runtime files.

## TV story audio at cycle restart - 2026-12-06

- TZ 15.1, 17 and 21.1. Port 5000 was served by `dist/story-waveform/Kiosk_v001`, build `30f229875242a2327b8d25c1a654e8bcfe7e32e3`. Its HTTP player matched the current source by SHA-256. The inactive `dist/Kiosk_v001`, build `3da8c8c46b37ad33c55c35135efc09d5f87aa33c`, only reset the photo. The old packaged server and a Chrome tab that still held the old player showed frame one with the MP3 paused at about 18.51 seconds. Reopening the tab with the current player restored the audio restart.
- Refreshed the local `dist/Kiosk_v001` program from the verified build and retained an archive of the old program. The running service stayed online. All 726 data and configuration file hashes in the refreshed directory matched, including SQLite and uploads. On an isolated database, the refreshed `Kiosk_v001.exe` served `/tv` with HTTP 200. Its managed Chrome run completed three full ten-second cycles and returned to 8.5 seconds of the MP3 each time.
- Managed Chrome also checked a short repeating excerpt, silence after a one-shot excerpt, the two-second delay on each cycle, silence during the caption hold, and audio release on the next post. Chrome and the test servers exited with no remaining listeners. The actual previously opened TV tab and audible playback on the physical Xiaomi remain unverified. [Managed test and device verification](TESTING.md#managed-tv-story-cycles)

## Windows browser test lifecycle - 2026-12-06

- TZ 21.1 and 21.3. Replaced unmanaged local Chrome test startup with per-run profiles, verified Chrome and Waitress listener ownership, and process-tree cleanup under a Windows Job Object. Existing kiosk startup code remains outside the QA runner.
- The fresh inventory attributed 49 Chrome instances, 405 processes and 22 unique listening ports to completed tests in this checkout and the confirmed historical Kiosk checks. Cleanup reached zero for those processes and listeners. Profile files and SQLite data were retained.
- Ten sequential and two simultaneous runs passed with zero remaining processes and ports. The same baseline held after an intentional test error, timeout, cancellation, hard termination of the runner and a rejected foreign DevTools listener. A visible control Chrome kept the same window and endpoint.
- Fresh Windows Chrome runs repeated the story waveform upload, photo-row movement, 30-second excerpt in a 50-second story, publishing and reopening. The desktop and touch-emulated story runs, the photo editor and the TV/feed checks closed their owned Chrome and server. Physical Samsung verification remains pending.
- A separate production-launcher probe opened a fullscreen window with `--kiosk` and the isolated `instance/browser/chrome-<port>` profile. The retry allowed up to 20 seconds for Chrome to close and verified that the profile process and listener exited without forced cleanup.

## Story waveform editing - 2026-12-06

- TZ 9.1–9.3 and 17. An MP3 loads directly into the audio lane. The photo row can move against the source waveform while retaining contiguous frames. The excerpt follows the row or keeps a manually trimmed duration, and individual repeats are visible through the last photo. The existing per-post JSON retains compatible source bounds, loop and delay. The optional `fit` flag preserves automatic length.
- The 40 requested Python tests and both display Node suites passed. Chrome on Windows and mobile emulation covered MP3 upload, row placement at 1:10, frame resize, joint playback, draft previews, publication and reopen, and the 50-second example with a 30-second source passage, a 20-second repeat or silence, and seeking inside the repeat.
- The copied installed stories 6 and 1 retained their historical full loop and saved repeating excerpt through a caption edit and publication. Browser checks of the isolated demo's delayed story 3 retained its playback on a caption edit and its ID after audio replacement and removal. The installed SQLite file kept its original SHA-256. Samsung SM-A307FN was absent from ADB, so physical phone input and physical display checks remain pending.

## Story timeline - 2026-12-05

- TZ 9.1–9.3 and 17. The local story editor now has two aligned tracks, photo reordering and ripple resizing, a movable MP3 excerpt, and synchronized scrubbing and playback. The existing per-post JSON stores the optional sound offset in milliseconds. The local editor, authenticated preview and public screens share the soundtrack timing rules.
- The read-only snapshot of `dist/Kiosk_v001/instance/kiosk.sqlite` and its media supplied the historical examples. Story 6 had a full loop and story 1 had a saved repeating excerpt. Text-only edits retained their ordered images, frame timings and captions, sound and screen assignments. Trim, offset, replacement and reordering survived publication and reopen under the same IDs. The installed SQLite file retained its original SHA-256 and needed no reset.
- The 39 requested Python tests passed on rerun after an intermittent Windows Waitress connection abort. Both requested Node suites passed. Chrome 158 on Windows exercised mouse and keyboard and touch emulation at 411 × 757 and 813 × 331. Checks included a waveform, seek near a frame boundary, music drag and snap, frame resize and reordering, reload, protected kiosk and TV previews, delayed publication with duplicate-submit protection, rejected publication with the earlier snapshot preserved, retry, and publication with two photos and an MP3.
- Live Chrome playback of the 30-second control story on `/kiosk/feed` and `/tv` measured the soundtrack start, photo change and soundtrack end within 26 ms of the expected 5, 15 and 30 seconds in the recorded run. The Node clock also checks pause before audio starts, a short clip, repeat, a long TV caption and the next cycle.
- Five marked examples are seeded idempotently under `build/story-timeline-demo`. The Samsung SM-A307FN was absent from ADB. Physical touch, orientation, Android file selection and keyboard, and physical kiosk and TV checks remain pending.

## Shared photo editor - 2026-12-05

- TZ 9.1–9.3 and 17. The existing post editor shares a photo stage and a local Cropper.js tool across formats. Crops and quarter-turns work in ordinary posts and are retained when a story becomes a post. The existing draft and presentation tables store editor data. The live kiosk and TV players still render previews and published content.
- A read-only SQLite snapshot of the installed package and copies of 76 media files supplied compatibility data. Post 2 retained its ID through crop, rotation, draft recovery, publication, and a second crop. Its kiosk and TV preview files matched the published files byte for byte. Text-only edits of the older story 6 and the presentation-backed story 9 kept their ordered photos, MP3, timing, tags, and assignments. The installed database and application files stayed in place.
- The Flask regression uses a JPEG with EXIF orientation 6 and checks editable original bytes, saved frame parameters, preview and publication parity, and a fallback when the original is removed. Desktop Chrome exercised mouse, wheel and keyboard input. Chrome mobile emulation at 411 × 757 and 813 × 331 covered crop handles, a two-point pinch, viewport rotation, draft reload, publication and edits. The Samsung SM-A307FN was absent from the ADB device list. On-device file selection, camera photos, touch, the actual software keyboard and physical screen playback remain pending.

## Mobile publication editor - 2026-12-05

- Implemented the local draft, preview and publication workflow in TZ 9.1–9.3 for posts and stories. Publication targeting covers kiosk, TV and both. The legacy event tables and API remain the compatibility baseline. This increment does not implement device groups or delivery acknowledgements.
- The isolated Flask tests cover draft recovery after restart, authenticated previews and media ranges, failed image and MP3 uploads, invalid trim ranges, transactional rollback, stale drafts, all three screen assignments and migration from the earlier story schema. The Node tests cover custom frame timing, overlays, one-shot and looping audio, pauses, blocked playback and TV caption completion.
- Windows Chrome and the physical Samsung SM-A307FN published a single photo and a three-frame story using the local fixtures. Both rendered kiosk and TV previews, decoded a waveform and previewed a two-second clip. Windows Chrome retried a blocked upload. Samsung validated touch sorting and an actual soft keyboard in portrait and landscape. Test files were injected in the Samsung Chrome file input via DevTools. Android's system file picker and physical Xiaomi playback remain pending.

## Publication route checkpoint - 2026-12-05

- The `/admin/posts` list, create, edit, tag, status, order and deletion routes use the existing authentication and CSRF checks. Previous `/admin/events` URLs and mutations return 404 without a redirect.
- The route checkpoint leaves public display URLs and SQLite tables intact. Mobile draft editing and display targeting follow in the publication editor increment.

## TV post indicator - 2026-12-05

- TZ sections 17 and 19. The TV header shows the current position, active post count and persistent ID beside the content version. Node checks cover playback, playlist reordering, post removal and an empty playlist. [TV playback and captions](WEB.md#tv-playback-and-captions)
- The Windows package played an isolated set of 36 posts in Chrome. The label advanced from `1/36 · ID 40` to `3/36 · ID 42`. The indicator, version and fullscreen button fit without overlap at 1920 and 320 CSS pixels. Compilation, 16 Python smoke and story tests, and both display Node scripts passed. Physical TV verification remains pending.

## Adaptive TV and caption playback - 2026-12-05

- TZ sections 17 and 21. The TV uses a media-first split grid in landscape and separate rows in portrait. The caption scrolls inside its own clipped reading window. An empty caption frees the full content area for the image. [Implementation](WEB.md#tv-playback-and-captions) · [Verification](TESTING.md#tv-photos-and-caption-playback)
- Chrome on Windows checked Full HD, 4K, 1366 × 768, two tablet orientations and a short 780 × 300 viewport. A 100-word, three-paragraph story held the final photo after 15 seconds and changed posts after 51.2 seconds. Geometry samples through the scroll confirmed stationary media and controls and disjoint photo and text areas. Short text, an empty caption, a wrapped link and a missing middle story image were also checked. The caption and slide continued after resizing. A fresh profile blocked MP3 autoplay and continued the slideshow. A separate profile with autoplay enabled confirmed MP3 playback and no TV sound button. The kiosk speaker remained available.
- Samsung SM-A307FN used Chrome through a temporary USB reverse mapping. The 411 × 757 portrait and 813 × 331 landscape checks passed. Turning the phone or entering and leaving fullscreen retained the post, slide and reading progress. The original rotation settings were restored and temporary mappings removed.
- All 74 Python tests, three Node scripts and compilation passed. The Windows GUI EXE launched its isolated worker. The package served `/tv`, `/kiosk/feed`, `/api/display`, and the TV stylesheet and caption script with HTTP 200. The installed package verified 1,106 program files and preserved all 53 database, configuration, session and upload files in the manifest. The installed server restarted and served the updated TV and feed. GUI EXE SHA-256 `C061A6682644C5B53E0784D61638035BD971A28C052288F1A3EAFF468647FDD8`.
- Physical Xiaomi readability at viewing distance, scroll smoothness and audible MP3 playback remain pending. Chrome did not grant fullscreen in the automated Windows session; Android Chrome confirmed the same control entering and leaving fullscreen. Local layout comparisons, captions at three phases and browser evidence are under `build/tv-qa`.

## Feed inputs and playback information - 2026-12-05

- TZ sections 17 and 19. The feed shares pointer gestures across mouse and touch, accepts wheel and trackpad axes, and keeps each input burst to one change. Hold or Space pauses story progress and playing audio. The gear's Information dialog freezes and copies the active post, image, timing and audio details. [Behavior](WEB.md#playback-pause-and-information) · [Verification](TESTING.md#feed-playback-and-input)
- The 74 Python tests, three JavaScript checks and compilation passed. The focused set of 30 Python tests passed again after the short-screen dialog layout change. The final Windows EXE started a launcher window and an isolated worker. The package served `/kiosk`, `/kiosk/feed`, `/tv`, `/preview`, `/api/display` and the Information script with HTTP 200. The retired feed path returned 404.
- Headless Chrome 158 on the Windows laptop received injected mouse, wheel and keyboard input. It verified drag, tap, hold, Escape cancellation, dominant-axis behavior, the prepared canvas, wheel bursts, arrows, Tab, Space and the clipboard read-back. The dialog held the second photo and MP3 timing for over five seconds and continued on close. Ordinary, silent and muted posts also passed. The browser TV view advanced to photo two and the next post. The owner separately confirmed short click, hold, dragging, and both trackpad axes with the physical laptop controls and isolated data.
- Physical Samsung SM-A307FN with Chrome 158 used the isolated ADB reverse connection in portrait and landscape. An Android input hold and DevTools touch gestures confirmed frozen elapsed time, progress and MP3 position, resumption, navigation and cancel. The browser checked the snapshot and fallback copy payload in both orientations. The temporary USB mappings were removed and the original rotation settings restored.
- Physical Windows keyboard input, native Android clipboard read-back, audible output and a physical television remain pending. The GUI EXE SHA-256 is `7AAFA3299316646AE707FA816FC4B43AF74AC8D4B8A712B0EDAC1542914B0DD3`. Installation verified 1,104 packaged files and confirmed the hashes of all 53 database, configuration, session and upload files in the preservation check.
- Follow-up layout verification confirmed the three vertically stacked controls at the middle of the right edge, with the volume and settings panels within the viewport. The checks passed in packaged Windows Chrome and on the Samsung in both orientations. The rebuilt GUI EXE SHA-256 is `87C93CF4F4F21DE60963100434F74CB34FEB16472D475AC632297B9C7EC6DC69`.

## Display recovery and coherent snapshots - 2026-12-05

Audit A01 and A10, scoped to Kiosk Light v1. PC4 and PC5 passed the TV outage and timeout regression, kiosk credential JavaScript test, Flask route smoke test, and a concurrent SQLite write test for the display snapshot. This covers recovery in a loaded page with temporary connectivity loss. Persistent offline content and physical TV acceptance remain pending.

Source: [TZ.md](TZ.md). Updated: 2026-10-19. This ledger records evidence, not promises.

## Status rules

- **Not started**: no implementation of the required capability.
- **Partial**: only a subset exists or acceptance checks remain.
- **Implemented**: code or policy exists; relevant verification may remain.
- **Verified**: the specific stated scope passed the recorded checks, not every platform.

After every stage update requirement references, evidence, limitations, remaining decisions, and next work. Commit references may name an exact commit subject when documenting the commit itself.

## Requirement overview

| TZ section | Capability | Status | Evidence / limits |
| --- | --- | --- | --- |
| 1 | System purpose | Partial | Local MVP exists; distributed product remains planned. |
| 2 | Baseline and constraints | Partial | MVP tag retained; v2 branch; no stack replacement. |
| 3 | Platforms and capacity | Not started | No physical Android TV or 100-device acceptance. |
| 4 | Architecture | Partial | Existing modular Flask layout; no isolated module lifecycle. |
| 5 | Installation and launcher | Partial | CLI startup exists; wizard and launcher pending. |
| 6 | Groups and discovery | Not started | No pairing or group protocol. |
| 7 | Device roles | Not started | No standby or authority protocol. |
| 8 | Accounts and permissions | Partial | Single admin authentication and own-password change; two roles pending. |
| 9 | Content and publication | Partial | MVP events/tags/images; no explicit revision publication or video. |
| 10 | Synchronization | Not started | Version polling is not revision synchronization. |
| 11 | Offline display | Not started | No persistent complete client snapshot. |
| 12 | Persistence and recovery | Partial | SQLite transactions exist; no product backup or replication. |
| 13 | Server resilience | Not started | No failover implementation. |
| 14 | Module system | Not started | Feature folders are not isolated module processes. |
| 15 | Updates | Not started | No signed updater/recovery component. |
| 16 | Compatibility | Partial | Temporary database preservation test; supported upgrade matrix pending. |
| 17 | Display interface | Partial | Populated Chrome checks, 1366x768 desktop and emulated 768x1024 viewport; long content needs scrolling; physical-device/readability acceptance pending. |
| 18 | Security | Partial | Installation credentials, single-process throttling, and CSRF verified; LAN protection and other controls pending. |
| 19 | Diagnostics | Not started | No specified normal/safe/recovery modes. |
| 20 | Performance | Partial | Fixed local synthetic HTTP baseline in MVP_BASELINE.md; no UI/LAN/hardware/100-device acceptance. |
| 21 | Testing | Partial | 50 isolated Python tests, kiosk/TV JS checks, and populated Windows Chrome scenarios; hardware/failure matrix pending. |
| 22 | Development stages | Partial | Baseline and first security increment committed; stage 2 incomplete. |
| 23 | Acceptance | Partial | Local checks only; system acceptance not achieved. |
| 24 | Open decisions | Partial | See confirmed decisions below; hardware and limits remain unresolved. |
| 25 | Excluded features | Implemented | No optional content modules added by this work. |
| 26 | Development rules | Partial | Stage ledger and workflow established; maintain after every stage. |
| 27 | Final product | Not started | Version 2 is not a completed release. |

## Completed increments

| Requirement | Verified scope | Evidence | Limits |
| --- | --- | --- | --- |
| 2.1–2.2 | Baseline retained; work continues in v2 | Tag v1.0.0-mvp; baseline commit b657a7b | No new stable v2 release |
| 18.1, 18.3; part of 18.4 | Persistent random installation key, atomic creation, explicit errors, debug off | ff7793e; tests/test_session_security.py | Not completion of session/security requirements |
| 2.5; part of 16 | Disposable SQLite backup preserves users, hashes, events, tags, settings, image references | ff7793e; database-copy test | No general migration or physical storage guarantee |
| Part of 17 and 21 | Empty kiosk/events/TV, preview, login/admin/tags/settings; session survives restart; TV fullscreen | 552ea3f; Windows-MCP, Chrome, 1366x768 | No event cards, Android TV, clean installation, endurance or load acceptance |

## Credential increment — 2026-10-19

Requirement references: 18.2, parts of 18.4 and 8.6; initial-admin subset of 5.1. Status: **Verified** for the local Flask/CLI scope below. Commit subject: `fix: secure local administrator setup and revoke stale sessions`.

- Removed default account creation; transactional local setup creates admin only with an empty users table.
- Setup/reset use hidden confirmed terminal input, no password arguments or password output. Policy: 12–128 characters. Reset only updates an existing admin.
- Existing admin/admin login, fullscreen validation, and administrative sessions are blocked without startup hash replacement.
- Protected requests validate the current account and HMAC credential token. Password replacement/deletion revokes prior sessions; restart with unchanged credentials preserves a valid session. Older cookies require login again.
- Automatic evidence: tests/test_credentials.py, tests/test_session_security.py, and updated MVP smoke fixtures. 24 tests passed, including concurrent setup, cancellation/noninteractive input, storage rollback, legacy data preservation, and session revocation. Compilation and git diff --check passed for this increment.
- Practical terminal evidence: setup and reset completed in a real Windows PTY with hidden input; login succeeded after each operation and the earlier session was rejected after reset. Only a disposable installation was used.
- Flask: public pages/APIs and login page 200; unauthenticated admin 302; invalid/default login 401; valid login 302 then admin 200; stale session 302. Fullscreen response format remains unchanged.
- Windows-MCP + Google Chrome at 1366x768 on isolated loopback port 5002: setup-required notice, successful login after local setup, and revocation of that session with the default-credential-blocked notice. Browser password storage was dismissed. Working credentials/data were not changed.
- Remaining limitations: no physical Android TV, clean-machine EXE, LAN transport, endurance, or 100-device acceptance. Web password change was tested with Flask, not submitted through the browser. The original TZ has intentional Markdown hard-break spaces; the documentation checkpoint checked other whitespace with `git -c core.whitespace=-blank-at-eol diff --check` while preserving the source verbatim.

## Request-security increment — 2026-10-19

Requirement references: 18.6, the CSRF subset of 18.8, and part of 18.4. Status: **Verified** within the existing single-process application. Commit subject: `fix: protect admin writes and throttle password checks`.

- Every administrative unsafe request requires the current session CSRF token. All 14 POST routes were tested without a token: 403, no database changes. Rendered forms supply tokens; fullscreen JavaScript supplies the header. Login/logout rotate tokens through session clearing; stale or foreign tokens are rejected.
- Shared limits cover login, fullscreen checks, and current-password verification: 10 attempts per peer/username and 40 per peer in a sliding 60-second window. Atomic reservation prevents concurrent bypass; new cookies, forwarded headers, endpoint switching, and submitted usernames during password change do not bypass the tested limits.
- Counter storage is bounded to 2048 entries and uses monotonic time. Capacity exhaustion rejects new entries instead of evicting active limits. Counters reset on process restart and are not shared across processes. Reverse proxy/NAT peers share a budget; deployment behind a trusted proxy needs separate configuration/design.
- Responses: invalid CSRF 403; throttled authentication 429 with Retry-After; malformed fullscreen JSON 400. Normal fullscreen success/failure and public API JSON remain unchanged. HTML pages use no-store; cookies explicitly use HttpOnly and SameSite=Lax.
- Evidence: all 34 Python tests passed; `node tests/test_kiosk_request_security.js` passed; compileall and git diff --check passed. Coverage includes rendered forms, multipart image upload/readback, content-version advancement, all POST routes, token rotation/session binding, source/account limits, concurrency, expiry, capacity, and kiosk error behavior without unauthorized fullscreen exit.
- Flask public pages/APIs and login page: 200; admin before login: 302; wrong credentials with a valid token: 401; valid login: 302 then admin 200; persisted valid session after restart: 200.
- Automated tests use isolated databases and real rendered tokens, never a protection-disable flag. No browser inspection was needed for this increment: form behavior was tested through Flask and the kiosk request/error behavior through JavaScript. Working servers, credentials, and data were not modified.
- Remaining limitations: no persistent/distributed throttle, blanket denial-of-service guarantee, LAN encryption, group authorization, signed updates, or confirmed upload quotas. Section 18 as a whole remains Partial. Existing test-only long-term/hardware limitations remain unchanged.

## Confirmed decisions and specification differences

Earlier owner approvals in V2_REQUIREMENTS.md and commit 3c72e36 remain recorded separately from implementation. TZ.md is preserved verbatim.

- D09: own-password changes are approved; current implementation covers the existing admin, not the future user-role model.
- D06: allow local committed saves without standby with a warning; do not claim replicated protection. Detailed protocol remains open.
- Show persistence/protection independently of publication/distribution.
- Controlled handover must validate the replica and stop/fence old writes before new authority writes. No automatic timeout promotion is approved.
- Current stage decision: bootstrap through a local interactive command; block existing admin/admin until explicit local password replacement.

## Current stage and next work

The local credential and request-security increments of stage 2 are complete; stage 2 as a whole is not. Request/image limits, dependency installation, the local synthetic HTTP baseline, and bounded populated-screen Chrome checks are recorded below. Next address LAN transport protection design; long-content TV readability, video, and storage policy decisions remain unresolved. Physical-device checks remain pending. No later implementation stage is started automatically.

Remaining security includes deployment-wide authentication limits, total storage quotas, LAN transport protection, group permissions, and update verification. Launcher and later stages are not part of this increment.

## Upload-limit increment — 2026-10-19

Requirement: 18.9, limited to current image uploads and HTTP request bounds. Owner selected 20 MiB/request, 16 MiB/file, and 25 million pixels; configurable positive integers. Multipart parts: 100; text/form-memory bound: 256 KiB. This does not settle all D05 video/storage decisions.

Implemented bounded actual-stream copying, pre-decode pixel checks, full decoding, translated 413/400 application errors, and cleanup of current upload derivatives on processing failures. Both Waitress entrypoints use the body bound. Existing media and schema remain unchanged. Security overall remains Partial; LAN transport, storage quotas, and aggregate resource limits remain pending.

Evidence: the complete 40-test Python suite passed, followed by all 8 upload tests after adding two boundary/failure cases (42 distinct Python tests verified overall). JavaScript checks, compileall, and git diff --check passed. Flask public pages/APIs: 200; admin before login: 302; after login/restart: 200. Oversized request/file/pixels/field/parts: 413; invalid image: 400. Real isolated loopback Waitress: public API 200, oversized body 413; test server stopped. Both server entrypoints were checked for body-limit propagation. Failed processing preserved database dumps and old media byte-for-byte. Browser inspection was unnecessary; no working server, credentials, or runtime data was changed. Commit subject: `fix: bound requests and image uploads`.

## Dependency installation increment - 2026-10-19

Requirement references: stage 2 (section 22), technology/baseline preservation (section 2), and repeatable verification under section 26. Commit subject: `build: pin verified application and build dependencies`.

- Pinned all 16 required application/build packages, including their installed transitive dependencies, in requirements.txt. Package provenance was checked against installed distribution dependency metadata, not an unrestricted environment freeze. No new application dependency was introduced.
- Baseline: Windows x64, CPython 3.14.5, pip 26.1.1. pip is a separate bootstrap tool. README documents environment creation, installation, checks, and deliberate version updates. Other OS/Python/architecture combinations remain unverified.
- Validation uses a new temporary venv outside the working environment with system site packages disabled. Installation from pinned requirements succeeded using package-index/cached wheels; exact installed package membership/versions and package locations were checked. All 16 match, with pip separately matching 26.1.1. pip check found no broken requirements. PyInstaller --version returned 6.22.3; compilation passed.
- All 42 Python tests passed in the isolated environment (46.896 seconds), as did the kiosk JavaScript check and git diff --check. Flask public pages/APIs and login: 200; admin before login: 302, after login/restart: 200. Existing credential, CSRF, throttling, upload, and database preservation checks passed. The first successful suite exposed a teardown race in the temporary Waitress HTTP test; workers now stop before sockets, all channels close, and worker/event-loop completion is asserted. The full suite then passed without that background socket error. Existing working credentials, data, servers, and .venv were not modified. No runtime/database/route/API changes. Package versions are reproducible; package artifact hashes, byte-identical EXEs, clean-computer deployment, and platform support are not established by this check. Section 2 and stage 2 remain Partial.
- Normalized legacy Windows-encoded dash bytes in this ledger and changelog to valid UTF-8 while updating them.
- Next: LAN transport design decisions and realistic MVP baseline measurements; hardware, sustained operation, and clean-machine EXE acceptance remain pending.

## Independent verification checkpoint - 2026-10-19

- Re-ran all 42 Python tests in the isolated pinned environment: passed in 49.295 seconds. Compilation, pip check, kiosk JavaScript checks, and git diff --check passed.
- Independently exercised the application over real loopback HTTP using a disposable installation and Waitress: public pages/APIs returned 200; login and authenticated admin returned 200 after redirects; created an active event with a 1920x1080 PNG via multipart POST with a real session CSRF token; confirmed the event API fields, downloaded and decoded all three generated image variants, and confirmed content-version advancement. Kiosk events, TV, and preview pages still returned 200 afterward.
- Temporary server stopped and disposable data was removed. Two initial ad hoc harness errors (a duplicated static URL prefix and unsupported EnvironBuilder context-manager use) were corrected before the successful HTTP run; these were verification-script errors, not application failures. The final harness coordinates event-loop shutdown before closing sockets.
- Working data, accounts, application source, and existing servers were unchanged. No Chrome inspection was needed for these transport/data checks. Actual screen rendering, physical devices, packaged installation, and sustained/load operation remain unverified.

## Local MVP baseline increment - 2026-10-19

References: local subset of sections 20 and 21, stage 2 of section 22. Commit subject: `test: add repeatable MVP baseline measurements`.

- Added an opt-in fixed-profile developer command, isolated child Waitress process, bounded request/scenario timeouts, sanitized JSON diagnostics, queue-notification aggregation, Windows working-set sampling, and cleanup/error checks. No runtime feature, schema, public API, or dependency changes.
- Prepared and verified 100 events (80 public), 20 tags, 300 assignments, 10 deterministic PNG uploads, 30 decoded derivatives, and content version 1 -> 221 over real HTTP. Admin before login: 302; authenticated admin: 200.
- Two successful local measurement runs; the second aggregates queue notifications rather than printing them. Its retained checkpoint and limitations are in MVP_BASELINE.md: 350 sequential plus 1000 concurrent measured responses all 200, no request/sampling/queue errors; 10 client threads and four server workers. Queueing occurred and is explicitly recorded. Server stopped gracefully and disposable data was removed. These clients are not 100 registered devices or browser clients.
- All 50 Python tests passed in the isolated pinned environment (49.427 seconds). JavaScript checks, compileall for run.py/kiosk/tools, and git diff --check passed. Existing Flask checks still report public pages/APIs 200, admin 302 before login and 200 after login/restart. The new checks cover nearest-rank statistics, error retention, expired deadlines, forced/graceful shutdown, and queue diagnostics.
- No Chrome/hardware inspection for this HTTP measurement; populated layout, automatic client activation, fullscreen, LAN, clean-machine EXE, sustained resources, and 72-hour operation remain pending. Section 20 is Partial, not accepted against the proposed targets. Working servers, credentials, and data were not modified.
- Next: populated-screen/automatic-refresh Chrome checks and LAN transport design decisions; no later implementation stage starts automatically.

## Populated display verification and fixes - 2026-10-19

References: local subsets of sections 17 and 21, stage 2 of section 22. Commit subject: `fix: refresh TV cards and keep kiosk dialogs visible`. These sections and stage 2 remain Partial.

- Used the computer-use skill with Windows-MCP and Google Chrome. A disposable Waitress installation bound to a free loopback port had six active events, one hidden sentinel, three tags, landscape/portrait synthetic PNGs, long multilingual copy, an unbroken title, and absent/missing/corrupted image cases. Data preparation and subsequent edits used admin HTTP with real session CSRF tokens. Working data, credentials, servers, and the MVP tag were unchanged.
- Checked `/kiosk`, `/kiosk/events`, `/tv`, `/preview`, and both admin card-preview modal modes on the 1366x768 desktop. Chrome browser chrome/taskbar reduced the ordinary page viewport; fullscreen used the desktop dimensions. Kiosk navigation, next/previous cards, tag selection (six cards -> three), the all-tags dialog, placeholders, and admin-preview open/close worked. The hidden sentinel was excluded from the public API and the six-card public sequence.
- Checked the four public modes and the admin event-preview form in a Chrome DevTools responsive viewport set to 768x1024, shown at 50% preview scale. This is emulated layout coverage, not a physical portrait display or touch-device test. Chrome page zoom 125% was separately checked for kiosk cards and the corrected fullscreen-unlock panel; zoom and device emulation were reset afterward.
- EN/RU/DE browser spot checks showed translated controls and placeholders. Independent disposable Flask checks rendered all four public modes and authenticated admin pages in each language with HTTP 200 and the expected HTML language. Temporary translation fixtures verified English fallback for a missing German key and an unsupported language. Browser translation was not used.
- Real HTTP edits appeared without manually reloading the observed public page. First-observation upper bounds, including automation overhead: kiosk event title/image 45 seconds, kiosk home heading 21 seconds, preview version 25 seconds, corrected single-event TV title 30 seconds. These sparse observations are not activation acknowledgements, latency percentiles, or acceptance against section 20 targets.
- Reproduced a TV defect: with one active event, the displayed version advanced but the old title/image remained when observed about a minute after saving. Refresh had relied on a slideshow timer that is disabled for one event. TV now reapplies the updated current event, schedules the next slide when the list grows, and replaces a current event removed from the active list. Empty data still cancels the timer; later active data resumes display. Public APIs, schema, polling intervals, and random refresh delay are unchanged. Chrome also confirmed automatic rotation between the restored landscape and portrait cards.
- Added `tests/test_tv_updates.js`. It failed on the original code and passes after the fix; it covers single-event text/image edits, one-to-many slideshow startup, current-slide preservation after reordering, removal of the displayed event, empty-state timer cleanup, and recovery. Run `node tests/test_tv_updates.js` alongside the existing kiosk JS check.
- Reproduced clipped/displaced dialogs after page scrolling. The screen entrance animation no longer retains its final transform, so fixed tag/inactivity overlays are not anchored to the tall animated panel after entrance. The kiosk fullscreen-unlock overlay separately used absolute positioning; it now uses fixed positioning with a height-bounded, internally scrollable panel. Chrome confirmed the tag dialog stays centered while the background scrolls, and the complete German unlock panel is visible in fullscreen at 100% and 125% zoom. Inactivity-warning timing itself was not separately exercised in this checkpoint.
- TV fullscreen entry/exit passed. Kiosk fullscreen rejected an incorrect temporary password and accepted the correct one through its normal dialog. Chrome password-saving offers were declined. Browser/OS Escape can still exit fullscreen; no OS lockdown is claimed.
- Both TV and kiosk events automatically entered the empty state after all active records were hidden, then resumed showing cards after reactivation. Missing/corrupt images showed placeholders in kiosk and TV. The 768x1024 TV layout stacked image and text; long titles/descriptions wrapped and remained accessible by scrolling, but did not fit on one screen. Content-length policy and unattended readability remain unresolved; no truncation/redesign was introduced.
- Technical checks: the 50-test Python suite passed (latest full run 64.078 seconds); compilation, both JavaScript checks, independent multilingual Flask checks, and git diff whitespace checks passed. Public pages/APIs/login: 200; admin before login: 302; valid login: 302 then admin 200, including existing restart checks. The suite still rejects all 14 administrative POST routes without CSRF with 403 and verifies 429 authentication limits.
- Verification-harness correction: its initial empty toggle form lacked a generated Content-Type and stopped the temporary server before that request reached the application. The harness was corrected and the isolated scenario repeated on a new free port; this was not an application failure. The earlier separate dependency-check venv was inaccessible during this session, so checks used the existing working `.venv` with CPython 3.14.5 without modifying it or installing dependencies.
- Cleanup verified: closed the task's Chrome tab, stopped the isolated server gracefully with exit code 0, and confirmed its temporary runtime directories were removed. Its sanitized state reports zero HTTP preparation/control errors after the harness correction. Verification scripts/state under ignored `logs/` are not committed; no temporary credentials or runtime content are retained in the commit.
- Physical Android TV, physical touch/portrait devices, viewing-distance legibility, LAN transport, offline display, EXE installation, endurance, and 100-device acceptance remain pending. The HTTP baseline was not repeated. Next: agree the LAN transport protection deployment/trust design and retain the long-content readability decision for a bounded follow-up.

## Standalone Windows launcher - 2026-12-04

The `kiosk-light-v1` worktree starts from `6086b5d21c043f6c0a7f71e263953db1618d4f6e`. See the [launcher guide](LAUNCHER.md) for scenario entry points, implementation, build commands, isolated checks, and final package identity.

- PC4 and PC5 ran the same packaged Windows GUI and technical CLI. Both passed 53 Python tests, two JavaScript checks, interactive launcher behavior, and a fresh launcher process using saved settings.
- Windows startup registration was exercised independently of kiosk auto-open. A fresh sign-in on PC5 started the test EXE in the new interactive session and returned HTTP 200 on `/api/version`. A LAN connection from a separate device remains pending.

## Kiosk Light v1 audit fixes - 2026-12-05

References: audit A01, A02, A03, A04, A10 and terminal server status from A08. The baseline is the [published audit](CODE_AUDIT.md). The screen and launcher fixes already in progress were preserved when the logging phase was requested. The queue baseline was retested by running its original method with the same instrumented error handler.

| Scenario | Before | After and diagnostic evidence |
| --- | --- | --- |
| First display request fails | All four screens left their initial version unset after three successful polls in the audit. | All four client scripts recovered. Later fetch failure or timeout kept previously applied content. The server journal covers only requests that reached the server. |
| Card changes during load | Version and content came from separate requests. | The Flask regression commits a concurrent change after the version read and gets a complete old snapshot followed by a complete new snapshot. |
| Launcher callback raises | On PC5, the original queue method handled 0 terminal events, scheduled 0 polls and left 1 event pending. The diagnostic handler recorded `ui_callback_failed`. | With the same injected error, it handled 1 terminal event, scheduled 1 poll and left 0 pending. The log still recorded `ui_callback_failed`. Managed-process tests separately verify `server_stopped` and port release. |
| Pipe close fails | Earlier source could skip terminal notification after a close exception. | A simulated pipe close failure still delivers `stopped`. The real managed process checks cover successful stop, port reuse and unexpected exit. |
| Damaged saved settings | The original code fell back to automatic startup with all IPv4 interfaces. | The same invalid file is preserved. The safe draft uses loopback with auto-open off, and startup requires save followed by explicit Start. Log event `settings_read_failed` has reason `invalid`. |
| Delete or replace media | The deleted record returned 404 while its former image still returned 200. | The former image returns 404 after the last reference is removed. Shared refs still return 200. Failed event and icon updates preserve the previous image and discard new staged files. The legacy inventory lists a test orphan without touching it. |
| Port occupied or browser missing | The launcher showed an error in the original build. | The same conditions produce `server_start_failed` with `port_unavailable` and `browser_start_failed` with `browser_unavailable`. The port remains owned by the independent listener and a browser failure leaves the server usable. |

PC4 and PC5 passed 64 Python tests, both checked-in JavaScript tests and compilation on disposable copies. The Flask smoke checks returned HTTP 200 on display routes, login and public APIs including `/api/display`. Admin access returned 302 before login and 200 after login. The upload-limit HTTP test returned 413 on both VMs, including standalone checks. The reported `WinError 10054` did not recur in these runs, so its underlying cause remains unconfirmed.

Saved journals, per-file writer exclusivity, rotation, secret exclusion, log-unavailable and simulated disk-full behavior, and diagnostic copy with the server stopped were exercised on both VMs. The account and LAN transport decisions from A06, physical kiosks and Xiaomi TV remain pending.

- The diagnostic checkpoint EXE completed the full interactive diagnostic scenarios on PC5. The final Windows EXE SHA-256 is `6EC1DEC19AE2CD43C0F2C8CA0E2D98B51D677BD737739DA6035AF7709D24368D`. The final executable started and returned HTTP 200 on both VMs. Some final standalone GUI retries timed out on PC5, and the coordinate-based PC4 harness missed Stop. The journal showed no launcher stop request in that run.
- A separate PC4 run used the real Tk source window against the SHA-verified final EXE worker. After an injected callback exception, invocation of the Stop button released the port. Invoking Copy Diagnostics produced both `ui_callback_failed` and `server_stopped` in the same clipboard export. The fixture's exception text was absent.
- The read-only orphan report CLI listed one synthetic candidate on PC4 and left it present. A real installation inventory was outside the disposable-data check.

## Kiosk Light v1 event stories - 2026-12-05

- Event forms manage up to 20 ordered photos and one optional MP3. The first photo remains the legacy cover. SQLite adds two media tables and publishes their changes with the existing content version. The [event story guide](../kiosk/features/admin/README.md#publication-editor) describes the editor, storage, and device walkthrough. The [scenario map](README.md) links the form, API, and shared player to their checks.
- PC4 passed all 68 Python tests on a second full run. The first run passed 67 and reproduced the previously observed Windows connection reset in the Waitress oversized-request check. A separate 23-test run of `tests.test_mvp_smoke`, `tests.test_upload_limits`, and `tests.test_event_stories` returned HTTP 413 in that check and passed. Compilation and all three JavaScript checks passed on PC4. The new tests cover reordered media, rollback, migration from the older schema, five-second playback, missing photos, refreshes during playback, and audio release.
- The Windows x64 onedir package was built with CPython 3.14.5 and PyInstaller 6.22.3. GUI EXE SHA-256: `941A95CE36C8B2781B2C116D4A38EE94073782917F970B49047F4A97DF6C99AB`. PC4 started the matching executable without arguments. Its native window appeared and the isolated server returned HTTP 200 on `/api/version`, `/api/display`, `/kiosk/events`, `/tv`, `/preview`, `/admin/login`, and the packaged story script.
- Chrome on PC4 exercised the real editor, ordered photo uploads, individual replacement and removal, MP3 replacement, and an invalid photo that left the saved story intact. On the kiosk, the browser blocked autoplay, decoded the test MP3 after an explicit click, kept it playing through a slide change, and released it on card change. On TV, a deliberately blocked second photo displayed its placeholder. The captured sequence showed all three positions in order, the content version advancing with the story still playing, and the edited next card appearing with the original audio paused and released.
- Physical touchscreen and Xiaomi TV playback and audible output remain pending. The assigned Xiaomi was unavailable to the test session.

### First-slide progress and fullscreen investigation

- The kiosk started the story while its card was detached. Chrome therefore had no rendered zero-width progress state to animate from. Attach the card before starting the player. The existing five-second timer still drives slide changes. The regression check in `tests/test_story_player.js` failed with the earlier kiosk code and passed after the card was attached first.
- PC4 started both EXEs without arguments against separate copies of the same demo data. In Chrome, the original kiosk bar measured 100% on the first frame and about 750 ms later. The corrected build measured 0% and 15.3%. Both advanced to the second photo, where the bar started near 0%. The manual return to the first photo reset the bar. The TV control started near 0% and grew in both builds. The corrected EXE SHA-256 is `C0F390D9ECFC1BCB7CC1D95B665D509DBAFA52D5DBBC876B97A6F9E74A9DE115`. PC4 passed 15 smoke and story tests, all three JavaScript checks, and compilation. Physical display checks remain pending.
- On PC4, the original EXE automatically opened Chrome in native kiosk mode. Escape and F11 left the browser fullscreen. Alt+F4 closed its window and `/api/version` still returned HTTP 200. In a separate Chrome comparison with the same kiosk flag and an isolated admin account, the valid password exited DOM fullscreen while the browser stayed fullscreen. The regular-window control returned to windowed mode after the same validation. An incorrect password was rejected in both modes. The follow-up Edge run did not reach server readiness. See the [launcher guide](LAUNCHER.md#server-ownership-and-failures).

## Vertical post feed and root package - 2026-12-05

- The independent branch history moved from the audit checkout to the workspace root and the linked worktree was removed using Git. The source startup smoke suite passed from the root. Existing fixture assets, past verification reports, and the previous populated audit demo data were retained. The owner-approved old database at the root package path was removed before the verified package and clean sample data were placed there.
- The [web reference](WEB.md#moving-through-posts) records the scroll implementation. In Chrome on PC4 the initial Scroll Snap build moved through intermediate positions but a slow swipe of about 290 CSS pixels returned to the starting post. The final package uses a 56 CSS pixel intent threshold after the native drag and passed all ten swipes across two- and three-post selections, including both boundaries. Arrows, counts, tag reset, empty and single-post states, and 390 × 844 layout passed.
- PC4 Chrome 158 verified gesture-enabled MP3, continuity while switching photos, audio release on departure, ordinary DOM fullscreen with a wrong and a correct password, and separate admin login and editing. The TV screen advanced from the first story to the next post and rendered the updated post text. The standalone script tests exercised longer idle timers, dialog suspension, tag deletion, and content updates deterministically.
- An ordinary launcher start on Windows PC4 opened its dedicated native Chrome profile. The native exit probe rejected a wrong password and an invalid marker. Valid credentials closed the kiosk Chrome process while `/api/version` remained HTTP 200. This action did not create an administrative session. The same persistent profile retained 37% volume and mute after Chrome closed and reopened. Verification after a Windows reboot requires access to the restarted test VM.
- Samsung Galaxy A30s Chrome received the feed over the isolated USB connection. Injected touch gestures changed the counter from `1 / 6` to `2 / 6` and back to `1 / 6`. The physical kiosk panel and Xiaomi TV were unavailable for this checkpoint. The TV hardware and audible volume therefore remain pending.
- The versioned package includes the original CLI and its companion windowed EXE. Local checks and screenshots are retained under `build/post-qa`. The final `dist/Kiosk_v001` demo has seven posts, six published, seven tags, three stories and two MP3 tracks. Runtime data and passwords stay outside Git.

## Full-frame feed and display diagnostics - 2026-12-05

- The current entry point is `/kiosk/feed`. In Flask and in the Windows package it returned 200, and the retired `/kiosk/events` returned 404 without a redirect. The home button, preview and launcher address list use the new path. Display API URLs still resolve through the existing routes.
- The kiosk puts controls and text over the fitted image. The three-slot feed retains its native Scroll Snap motion, changes one post per vertical swipe and keeps the selected post when Chrome changes viewport size. Keyboard arrows and the idle timer use the same post selection. Horizontal gestures change the story slide and reset its five-second segment. The shared player shows equal progress segments and retains one audio element for the story.
- PC4 and the USB-connected Samsung SM-A307FN confirmed that both neighbor backgrounds were visible while dragging and that the promoted canvas was the same element. Canceling a drag preserved the current ID. Three further swipes in succession reached the expected posts. On Samsung, a three-photo story used three equal segments, and a one-photo story filled the progress line with one segment. The gallery generator uses no external runtime dependencies. [Implementation and fallback](WEB.md#fitted-photos-and-blur-fill)
- On the Samsung, Chrome preserved the selected post through a physical orientation change. The landscape keyboard left an 88 CSS pixel viewport. Search controls, results, credential fields and action buttons fit in that space. The administrator session opened after tapping the submit button on the handset. Entering and leaving fullscreen changed the available height from 331 to 387 and back to 331 CSS pixels. A square photo stayed square and the soft backdrop used a 20 × 20 canvas. The test only confirmed MP3 decoding and application volume control.
- Desktop Chrome on PC4 advanced the TV story on schedule and then showed the next post. An intercepted second photo on the kiosk produced a neutral background and the story continued. The journal recorded `display_image_failed` for post 1, position 1 of 6, slide 2 of 3. Physical TV and kiosk panel checks remain pending.
- On PC4 the launcher opened native fullscreen Chrome in the dedicated profile. The fullscreen validation closed that browser and left `/api/version` at 200. Starting Chrome again with the same profile recovered the 37% test volume.
- Automated verification passed all 74 Python tests and the story, TV and kiosk security JavaScript suites. The diagnostic test exercises rejected inputs, a successful current-view update, and copying a different failed-slide record with its original post and slide numbers. Compilation passed. The Windows build uses CPython 3.14.5 and PyInstaller 6.22.3. The GUI EXE SHA-256 is `2C15E353B4CF19520DA947358DFEAF604E4A42760CC5DE932D91B75FF23B8EC5`. The package installation verified 1103 files and preserved the existing database hash.

Automated source verification: 73 Python tests, three Node scripts, compilation and Git whitespace checks passed. The Python suite included the existing smoke, event stories, upload, launcher, credential, and request-security cases. The new security cases covered all six delay steps, the repeated 60-minute block, atomic concurrent checks, source isolation, and persistence when the app restarts.

## Local diagnostic review - 2026-12-05

- The diagnostic review uses the existing local journals and a separate bounded incident store. Error cases retain their timestamps, bounded preceding context and confirmed recovery. Display identities belong to browser profiles. The browser continues playback while diagnostic delivery retries independently.
- The Python suite and the display diagnostics, story player, TV updates and kiosk security Node scripts passed. Focused diagnostics checks covered a worker crash and occupied port, persisted reports after journal rotation, repeated and replayed occurrences, two TV IDs, the 30-day cutoff, authenticated downloads and secret exclusion.
- The isolated packaged launcher recorded Windows bind error 10048 and a terminated worker with exit code 37. Both reports remained visible after restarting and showed confirmed readiness. Two separate Windows Chrome profiles generated distinct TV identities and captured the missing second slide of post 4. With content polling and diagnostic delivery blocked, playback continued. Reconnecting and replaying the same outage yielded a single logged incident with the original browser time and a recovery timestamp.
- The Windows Tk launcher from source stopped the packaged worker and released its port. It showed the configured local login, opened the retained outage report, and wrote complete, filtered, selected-report and log archives with the server stopped. Samsung SM-A307FN Chrome, using Wi-Fi through the installation's LAN address, opened a report and received a valid ZIP. The report and download links required sign-in after logout. PC4, PC5 and physical TV hardware were outside this diagnostic verification pass.
- Moved the clipboard shortcut into Diagnostics. The 17 diagnostics and launcher tests passed. A native Tk check confirmed the brief summary and full ZIP controls fit at the minimum launcher size (655 × 595), and the summary includes the version and recent events with the server stopped.
