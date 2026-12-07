# Historical Kiosk Light v1 code audit

The findings below apply to the revisions stated in the original review. Read source paths at the reviewed revision when reproducing a finding. For current behavior and release evidence, use the [scenario map](README.md) and [release verification](TESTING.md#release-evidence).

Reviewed `kiosk-light-v1` at `e52a2623859e1e6e028e072fa4f056febaf2233e`. The last application change was `4abb41485f57f46c0153698cff09d74fa7992fbd`. The review followed the Windows entry points into the launcher, browser processes and Waitress, then covered Flask routes, authentication, SQLite, uploads and display refresh. Build and delivery checks focused on the Windows package. This report records proposed changes.

**Priority** · P1 deserves attention before unattended operation, or before shared-LAN deployment where noted. P2 is a reliability, compatibility or support improvement. P3 is consolidation after behavior is covered. No P0 finding was confirmed. **Evidence** · Reproduced means an isolated check exhibited the behavior on the named VM or VMs. Code review means the source supports the finding and the named acceptance check is pending.

## P1 · Fix first

### A01 · Display refresh never recovers from a failed first request

**Reproduced.** A transient failure during initial loading leaves the version at `null`. The polling functions then accept changes only when a previous version exists. Three successful subsequent polls left all four screens uninitialized in controlled JavaScript runs on both VMs. The effect includes empty TV and event screens during an otherwise recoverable server interruption. [Kiosk home](../kiosk/static/js/kiosk_home.js#L178-L205) · [Kiosk events](../kiosk/static/js/kiosk_events.js#L229-L303) · [TV](../kiosk/static/js/tv.js#L211-L268) · [Preview](../kiosk/static/js/preview.js#L7-L49)

**Change.** Make the first successful poll initialize the display. Allow one request sequence at a time, validate HTTP status and response shape, and use a request deadline with bounded retry intervals. Retain the last valid cards after a later refresh failure. **Acceptance.** Exercise failed initial load, recovery without a reload, a stalled request, and several subsequent updates on all four pages.

### A02 · One UI callback failure can strand a running server behind a stale window

**Reproduced.** `Launcher.poll` schedules the next queue drain only after every callback succeeds. Tk invokes the exception handler, which displays a message, but the queue stays unattended. A subsequent worker exit or successful stop can therefore leave stale status, and a pending exit may never finish. An isolated callback failure left no next `after` registration on both VMs. [Queue and error handler](../kiosk/launcher/window.py#L427-L464) · [Terminal notices](../kiosk/launcher/window.py#L228-L258)

**Change.** Contain errors from each event and reschedule the drain while the root is alive. Give stop and exit notices the same guaranteed delivery path as startup. **Acceptance.** Inject a failing callback, then deliver `stopped` and verify the status, port release and exit handling.

### A03 · A damaged preferences file can silently widen the network binding

**Code review.** A load failure replaces all preferences with the ordinary defaults, including `0.0.0.0` and automatic kiosk opening. The initial warning is displayed, then automatic `start_server` clears the dashboard warning. For example, an installation previously configured for loopback can start on all interfaces after a damaged or incompatible file. The settings tab keeps the error text. [Startup and initial warning](../kiosk/launcher/window.py#L83-L112) · [Automatic startup](../kiosk/launcher/window.py#L211-L220) · [Preferences defaults and parsing](../kiosk/launcher/settings.py#L25-L59)

**Change.** Distinguish a missing file from an unreadable or invalid file. Preserve the existing file. With invalid saved settings, use a validated last-known-good copy or require explicit recovery before starting. Keep the error visible until recovery. Version the file format and define how older builds handle unknown fields. **Acceptance.** Corrupt a loopback installation's test preferences and verify that it remains local or stopped, with recovery available and no automatic kiosk opening.

### A04 · Replacing or deleting event media leaves files behind

**Reproduced for deletion.** A regular event delete removed the API item, but the original remained on disk and the generated image still returned HTTP 200 at its previous URL. Replacements also create new files with no retirement of the old set. A database write failure after successful image processing can strand the newly generated files. The icon path has the same lifecycle split. Accumulation can fill the disk on a long-running installation, and the previous image can remain available after removal. [Image generation and local cleanup](../kiosk/core/images.py#L42-L66) · [Settings save](../kiosk/features/admin/routes.py#L199-L226) · [Event image replacement](../kiosk/features/admin/routes.py#L399-L435) · [Event deletion](../kiosk/features/admin/routes.py#L487-L496) · [Public media route](../kiosk/app.py#L36-L41)

**Change.** Give the upload service and database operation a common lifecycle. Clean up newly staged files when a database write fails. Retire only confirmed unreferenced files after commit, accounting for shared references and existing installations. Define whether hiding an event should also withdraw its media. Reconcile existing orphans in a dry run before deleting any stored file. **Acceptance.** Check replacement, removal, rollback and old-database compatibility. Confirm current references still work and retired images follow the agreed retention policy.

### A05 · The console launcher can open a display without a ready Kiosk server

**Reproduced for startup timeout.** The legacy CLI still requests display launch after an unsuccessful readiness wait. It also checks loopback regardless of `--host`, and considers HTTP 200 at the version path sufficient to reuse a listener. The graphical launcher verifies its own child, so the two entry points give different guarantees. Errors in the background server thread are not turned into a reliable command exit status. [CLI dispatch](../serve.py#L48-L68) · [Legacy readiness probe](../kiosk/server.py#L139-L163) · [Legacy start and launch](../kiosk/server.py#L349-L385) · [Managed worker probe](../kiosk/launcher/service.py#L94-L103)

**Change.** Reuse the managed bind and readiness logic while preserving CLI flags. Launch the display only after an owned server is ready or a supported existing Kiosk instance is positively identified. Return a clear nonzero status on bind or startup failure. **Acceptance.** Cover loopback, a specific LAN address, timeout, an unrelated listener, an existing Kiosk instance, and `--no-client`.

### A06 · Administrative traffic shares the public HTTP listener

**Code review.** The default launcher binds all IPv4 interfaces. The launcher lists admin login among the LAN links, the Flask application registers the same admin blueprint for every interface, and links use plain HTTP. Login, password changes and credential validation for exiting browser fullscreen share this listener. CSRF, password hashing and `HttpOnly` protect specific parts of authentication. Credentials and browser session cookies still travel without transport encryption on LAN access. This matters before deployment on a shared network. [Defaults](../kiosk/launcher/settings.py#L25-L31) · [LAN link list](../kiosk/launcher/window.py#L261-L280) · [Application routes](../kiosk/app.py#L29-L36) · [Admin login and validation](../kiosk/features/admin/routes.py#L570-L594) · [Flask cookie configuration](https://flask.palletsprojects.com/en/stable/config/#SESSION_COOKIE_SECURE)

**Change.** Decide whether remote administration and credential-based release of fullscreen on remote displays are required. If administration is local, enforce that policy on the server and omit unusable remote admin links. Provide a separate authorized maintenance flow for remote displays if needed. If remote administration is supported, use authenticated HTTPS with `Secure` cookies and an explicit proxy and origin policy. Keep public display routes compatible. **Acceptance.** Check the selected access policy between PC4 and PC5. Verify LAN display routes, supported admin access, credential submission and the remote fullscreen maintenance flow.

## P2 · Improve reliability and support

### A07 · Browser launches can outlive the server run that requested them

**Code review.** Stop clears the countdown, but an opening browser already runs as an independent background task. It still checks for a window for up to 40 seconds. Its completion can update the UI after the server stops or restarts, and a stale failure can bring the window to the foreground. An older asynchronous LAN lookup can also be accepted after a quick restart on the same port. [Stop and notices](../kiosk/launcher/window.py#L222-L258) · [Browser callbacks](../kiosk/launcher/window.py#L313-L348) · [Browser start loop](../kiosk/launcher/browser.py#L28-L64) · [Asynchronous LAN lookup](../kiosk/launcher/service.py#L190-L202)

**Change.** Associate browser and LAN results with a server-run identifier. Cancel a browser launch that is still in progress when its run ends, and ignore stale results. Define what happens to an already-open kiosk window after stopping the server. Keep actions limited to launcher-owned browser processes or profiles. **Acceptance.** Stop during a slow launch, restart on the same port, and verify that late results cannot alter the new run.

### A08 · Shutdown and runtime failures need durable, actionable diagnostics

**Code review.** The child readiness report carries a stage, an exception name and a numeric code. The parent discards stderr and reads only one JSON line. After readiness it observes process exit, so an alive worker that stops answering HTTP can still appear as running. `release` closes streams again in `finally`. An exception there can prevent `supervise` from publishing its terminal notice. Generic database messages also conflate inaccessible storage, a locked database and a malformed session key. [Child report](../kiosk/launcher/service.py#L58-L91) · [Parent protocol and shutdown](../kiosk/launcher/service.py#L137-L221) · [Session key error](../kiosk/core/security.py#L33-L44)

**Change.** Ensure a terminal status is published even when stream cleanup fails. Carry typed, sanitized stage and failure information. Add a bounded health check and show an unresponsive worker without relinquishing process ownership. Persist a small rotating diagnostic log with no credentials, cookie values, request bodies or probe tokens. **Acceptance.** Simulate a stalled worker, repeated stop, failed pipe cleanup, unreadable storage and a failed session-key check. Verify the UI, diagnostics and the retry or exit path.

### A09 · Fullscreen detection and browser profile ownership need tighter boundaries

**Code review.** The launcher identifies the browser window by Chromium window class names and dimensions. The fallback uses `NtQueryInformationProcess` and a numeric information class, which adds Windows and browser compatibility risk. Successful launches leave daemon cleanup threads responsible for profile removal, so terminating the launcher before a browser exits can strand its temporary profile. During a timeout the code terminates its original process, which can differ from the browser process associated with the profile. A window that fills the monitor establishes visual fullscreen only. [Profile and process lifecycle](../kiosk/launcher/browser.py#L15-L71) · [Windows process and window probes](../kiosk/launcher/windows.py#L235-L348) · [Microsoft guidance on the native process API](https://learn.microsoft.com/en-us/windows/win32/api/winternl/nf-winternl-ntqueryinformationprocess)

**Change.** Record separately the launched process and the verified profile owner. Prefer documented probes where they meet the requirement and treat native probes as fallbacks. Clean up only launcher-owned, inactive profiles using a bounded startup sweep or a managed profile directory. Document display fullscreen and Windows-lockdown capabilities separately. **Acceptance.** Test Chrome and Edge with an existing browser, launcher exit before browser exit, multi-monitor DPI differences, and an unavailable native probe.

### A10 · Version, cards and tags can represent different database snapshots

**Code review.** Display clients fetch version, events and tags in parallel. A commit between those reads can pair a newer version with older data, leaving an older card set labelled current until another edit. On the server, the event list also runs one tag query per event. That adds database work with each card and can read relationships separately from the event rows. [TV loading](../kiosk/static/js/tv.js#L183-L220) · [Kiosk loading](../kiosk/static/js/kiosk_events.js#L229-L254) · [Version and event queries](../kiosk/features/api/routes.py#L9-L85)

**Change.** Let the display retrieve one versioned snapshot in one explicit read transaction. Keep the existing endpoints for compatible clients. Fetch tag relationships in bulk, and measure query counts and timing with a populated database. **Acceptance.** Force a concurrent edit while loading and verify that rendered data matches the returned version. Compare query counts against the existing API.

### A11 · Event ordering and form errors need server-side rules

**Code review.** Move Up and Move Down adjust the numeric order by one. With gaps they may leave visible order unchanged, and ties have different ordering rules in the admin list and public API. The move then reports success. There is also no upper or lower bound on parsed order before SQLite writes, and selected tag IDs are converted during insertion. Stale tags or invalid values can produce a generic server error. [Sort input](../kiosk/features/admin/routes.py#L97-L118) · [Admin ordering](../kiosk/features/admin/routes.py#L327-L339) · [Tag assignment](../kiosk/features/admin/routes.py#L464-L484) · [Move action](../kiosk/features/admin/routes.py#L520-L549) · [Public ordering](../kiosk/features/api/routes.py#L70-L85)

**Change.** Define one stable display order and implement moves against the actual neighboring row in a transaction. Validate order ranges and tag IDs before mutation. Show clear messages for conflicting or stale edits. **Acceptance.** Cover gaps, ties, extreme supported values, stale tag selections, and simultaneous edits on isolated data. Confirm the affected list and content version update together.

### A12 · LAN links are a startup snapshot derived from hostname resolution

**Code review.** The launcher builds LAN links from IPv4 results for the machine hostname and FQDN. It does this once per wildcard bind. VPN changes, DHCP address changes and interfaces absent from those results can make displayed links stale or incomplete. No successful connection from a separate device was recorded during the original launcher checks. [Address discovery](../kiosk/server.py#L80-L113) · [When discovery runs](../kiosk/launcher/service.py#L190-L202) · [Original verification](LAUNCHER.md#verification-status)

**Change.** Enumerate usable addresses on active adapters and offer refresh or respond to network changes. Label the adapter where helpful. Distinguish addresses the listener can use from end-to-end reachability. **Acceptance.** Verify that a second VM can open the advertised address and that the list changes after the test adapter's address changes.

### A13 · Portable packaging assumes a writable installation and derives EXE mode from its filename

**Code review.** Renaming the GUI executable changes its no-argument dispatch. The source of that decision is the filename, although the build already defines separate GUI and console targets. Runtime data and startup identity also depend on the resolved install directory. First-run key creation uses a hard link, and `chmod` on Windows does not set a private ACL. A read-only folder or a filesystem without hard links can block first startup, and sharing the install directory can expose data according to its inherited Windows permissions. [Dispatch](../serve.py#L28-L46) · [Separate build targets](../Kiosk_v001.spec#L36-L72) · [Storage locations](../kiosk/config.py#L12-L29) · [Session key creation](../kiosk/core/security.py#L17-L38) · [Python `chmod` on Windows](https://docs.python.org/3/library/os.html#os.chmod)

**Change.** Give the GUI and CLI stable entry points that preserve behavior after renaming. Validate runtime-directory capabilities before starting. Document supported portable locations and check the Windows permissions required for the session key and database. Preserve existing installs and key files if a new data location is ever introduced. **Acceptance.** Try a renamed EXE, a read-only folder, another user, and the filesystems declared supported. Verify migration from an existing portable copy without discarding data or resetting its signing key.

### A14 · First-run and settings feedback leave room for accidental actions

**Code review.** The default timer can take over the screen before the first-time administrator completes setup. Delay changes are stored for a future start and the success message mentions the timing of a bind change only. A missing default browser is saved as an empty selection. An existing installation can report the startup registry value is present without knowing whether Windows has suppressed it. [Default settings](../kiosk/launcher/settings.py#L25-L59) · [Setup hint and timer](../kiosk/launcher/window.py#L140-L156) · [Settings feedback](../kiosk/launcher/panels.py#L62-L103) · [Registry check](../kiosk/launcher/windows.py#L102-L131)

**Change.** Agree on whether to hold first-run kiosk opening during setup or make the countdown and skip action more prominent. Explain when each changed preference takes effect and make the no-browser state explicit. Label the Windows toggle as registration if the implementation checks only the registry entry. **Acceptance.** Walk through a first installation with and without a browser, a delayed start, changed settings while running, and Windows sign-in with kiosk auto-open disabled.

### A15 · Default-password detection repeats a password hash on ordinary page loads

**Code review.** Default-password detection verifies a known candidate against the stored hash. It runs each time the public login page is rendered and each time an authenticated admin route checks the principal. Password verification belongs in authentication and recovery checks. Repeating it on subsequent requests adds CPU and memory cost to simple page loads. [Legacy credential check](../kiosk/core/credentials.py#L15-L21) · [Admin guard](../kiosk/features/admin/routes.py#L18-L29) · [Login page](../kiosk/features/admin/routes.py#L552-L577)

**Change.** Preserve legacy default-account blocking using a bounded, process-local check keyed to the current stored hash or an explicit credential state recorded on migration and replacement. Retain the normal password verification on login and the existing per-request session-token revocation check. **Acceptance.** Run credential and session tests with both legacy and modern databases. Count default-password verification calls during repeated page views and verify that changing the stored hash invalidates any cached decision.

### A16 · Legacy client discovery includes the current working directory

**Code review.** The technical entry point can automatically execute `ClientKiosk.exe` found in the working directory when the installation has no bundled client. The working directory can depend on the terminal, shortcut or publishing script. It also picks the first browser-looking candidate before confirming the file is present, so a valid later candidate can be skipped. [Client search and launch](../kiosk/server.py#L61-L77) · [Browser fallback](../kiosk/server.py#L166-L224) · [Automatic startup](../kiosk/server.py#L283-L311)

**Change.** Discover an adjacent installed client by default, with an explicit configured path for supported standalone setups. Resolve existing browser executables before selecting a candidate, and report when fullscreen cannot be confirmed on the legacy path. **Acceptance.** Preserve the nearby client use case, exercise an alternate configured location, and verify fallback with only one supported installed browser.

### A17 · Clock rollback interrupts administrator sessions

**Reproduced on PC5.** Windows logged backward system clock adjustments of roughly five to eight seconds during the test window. The full suites showed unexpected session or CSRF failures on different requests. A controlled eight-second rollback of the session signer's clock in the test process produced a CSRF 403 and redirected the authenticated request to login. The signer derives cookie age from wall time and rejects negative ages. The application rejects the stale request, so this is a continuity and diagnostics issue. [Session configuration](../kiosk/config.py#L28-L35) · [Admin guard](../kiosk/features/admin/routes.py#L18-L29) · [CSRF guard](../kiosk/core/request_security.py#L71-L94) · [Timestamp signer behavior](https://github.com/pallets/itsdangerous/blob/2.2.0/src/itsdangerous/timed.py)

**Change.** Stabilize VM time synchronization for acceptance runs. Add a controlled test for clock rollback and a clear form recovery path after the session is lost. Keep the existing signature and time validation. **Acceptance.** Test ordinary session continuity on a stable clock, then simulate rollback and verify rejection followed by clean reauthentication.

## P3 · Keep maintenance focused

### A18 · Capture operational regressions in the repository

The three checked-in launcher tests cover bind conflict, probe response identity and preferences. The earlier PC4/PC5 package exercise covers substantially more behavior. Server supervision and graceful stop, stale callbacks, browser cancellation, tray transitions and packaged dispatch need repeatable coverage. The upload-limit HTTP test also closes a socket map from outside its running Waitress loop. One PC5 run logged `WinError 10038` on a Waitress thread while the test runner continued. Execute shutdown on the server loop and propagate thread errors to the test result. Record the VM matrix and move stable package checks into a maintained harness. Add reproducible fixture versions and archive hashes to publication checks. [Checked-in launcher tests](../tests/test_launcher.py#L14-L55) · [HTTP test teardown](../tests/test_upload_limits.py#L143-L163) · [Earlier package results](LAUNCHER.md#verification-status) · [Build inputs](../requirements.txt)

### A19 · Consolidate behavior after the regression checks exist

Move storage transactions for event edits, media and ordering out of the admin routes as those features are repaired. Use one settings reader for shared kiosk and admin fields. Consolidate only the polling and response-validation logic shared by the four display pages, preserving their distinct rendering and navigation. The architecture guide already calls for database/route separation and reuse across display modes. [Admin settings](../kiosk/features/admin/routes.py#L154-L226) · [Display settings](../kiosk/app.py#L43-L79) · [Architecture rules](ARCHITECTURE.md#separation-rules)

## Fix order and acceptance

1. Restore automatic display updates and reliable launcher event handling. Cover failures before changing the underlying structure.
2. Contain invalid preferences, make CLI readiness consistent, and tie asynchronous browser work and diagnostics to the current process run.
3. Address media lifecycle and consistent content snapshots. Decide the scope of LAN administration and remote fullscreen maintenance before sharing the listener on a network with other users.
4. Confirm packaging, first-run usability and LAN discovery on both VMs. Use the existing package scenarios as the compatibility baseline.

Keep the graphical and technical entry points, SQLite compatibility, public API shapes and recognized browser flows while making these changes. The GUI already uses an exclusive listener and a per-child readiness check. The authentication code already uses CSRF, hashed credentials and a conditional web password update that prevents a stale hash from overwriting a concurrent reset. Preserve these safeguards. [Managed listener](../kiosk/launcher/service.py#L21-L43) · [CSRF guard](../kiosk/core/request_security.py#L71-L94) · [Atomic password reset](../kiosk/core/credentials.py#L40-L68) · [Conditional web password update](../kiosk/features/admin/routes.py#L621-L650)

## Audit verification

All application checks for this audit took place on PC4 and PC5 using copies of the audited tree and temporary data. Both VMs ran CPython 3.14.5 and Node.js 26.13.1. The standard checks were:

```powershell
python -m compileall -q run.py serve.py kiosk
python -m unittest discover -s tests
node tests/test_kiosk_request_security.js
node tests/test_tv_updates.js
```

| Check | PC4 | PC5 |
| --- | --- | --- |
| Compilation and both checked-in JavaScript tests | Passed | Passed |
| Python suite with the VM clock | 53 of 53 passed | 52 of 53, then 51 of 53. Failures moved between authentication, CSRF and password validation tests. The first failing case passed in isolation. |
| Python suite with the session signer clock held steady | PC5 covered this check | 53 of 53 passed in the diagnostic run. The VM clock and application source retained their normal settings. |
| Focused display, launcher queue, CLI timeout and media deletion checks | All four findings reproduced | All four findings reproduced |
| Controlled session signer clock rollback | PC5 covered this check | Reproduced HTTP 403 and redirect to login |

On both VMs the Flask test client returned 200 for `/kiosk`, `/kiosk/events`, `/tv`, `/preview`, `/admin/login`, `/api/version`, `/api/events` and `/api/tags`. `/admin` returned 302 before login and 200 after login. The media check returned 404 for the deleted event API entry and 200 for its earlier image URL.

The audit covers source behavior and isolated application checks. New EXE builds, desktop tray and fullscreen acceptance, Windows sign-in, physical devices, verified cross-device LAN behavior, dependency advisories, and host firewall and ACL checks remain pending for this review. [Previous EXE checks](LAUNCHER.md#verification-status)
