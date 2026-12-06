# Windows launcher

The `kiosk-light-v1` branch adds a Windows control window to the standalone Kiosk build. Double-click `Kiosk_v001.exe` to start the server. Use **Server** (`Сервер`) for status and links, **Settings** (`Настройки`) for network and kiosk behavior, and **Administrator** (`Администратор`) for local setup and recovery. The web interface keeps its existing language settings.

## Find the implementation

| Scenario | Entry point | Implementation | Verification |
| --- | --- | --- | --- |
| Open the EXE without a console | `Kiosk_v001.exe` → [serve.py](../serve.py) `main` | [window.py](../kiosk/launcher/window.py) `launch`, `Launcher`; [windows.py](../kiosk/launcher/windows.py) `lock_instance`; [Kiosk_v001.spec](../Kiosk_v001.spec) windowed EXE | Open the packaged EXE from Explorer, check that only a Kiosk window appears, then open it again and verify the same window and server. |
| Start the server and verify readiness | [window.py](../kiosk/launcher/window.py) `Launcher.start_server`, `Launcher.server_notice` | [service.py](../kiosk/launcher/service.py) `ServerProcess`, `worker`, `managed_listener`, `identify_probe`, `ready`; [server.py](../kiosk/server.py) `create_managed_server` | Observe Starting → Running. Open `/api/version`. Repeat with a separately occupied port and verify the other process keeps listening. Run `tests.test_launcher`. |
| Inspect local and LAN links | Server tab → page list and address selector | [window.py](../kiosk/launcher/window.py) `Launcher.update_groups`, `Launcher.update_links`, `Launcher.open_link`, `Launcher.copy`; [server.py](../kiosk/server.py) `active_urls`, `detected_lan_addresses` | Open and copy a selected address, compare local and LAN values on a wildcard binding, and verify kiosk, events, TV, preview, admin login, and API responses. |
| Stop, restore from the tray, and exit | Server Stop button, window Close button, or notification-area icon | [window.py](../kiosk/launcher/window.py) `Launcher.stop_server`, `Launcher.hide`, `Launcher.show`, `Launcher.request_exit`; [windows.py](../kiosk/launcher/windows.py) `Tray`; [service.py](../kiosk/launcher/service.py) `ServerProcess.release` | Close to the tray and restore. Cancel the exit confirmation, confirm the server still responds, then stop and check the port. Start again and confirm exit. |
| Open kiosk manually or on the timer | Server tab → Open kiosk or Open now | [window.py](../kiosk/launcher/window.py) `Launcher.open_kiosk`, `Launcher.cancel_countdown`, `Launcher.poll`; [browser.py](../kiosk/launcher/browser.py) `KioskBrowser.open`; [windows.py](../kiosk/launcher/windows.py) `browser_profile_pid`, `browser_window`, `fills_monitor` | Check automatic opening after readiness, manual opening, cancellation, and no new timer on tray restore. Test a missing browser. Check the browser window against its monitor bounds. |
| Start at Windows sign-in | Settings → Windows startup checkbox | [panels.py](../kiosk/launcher/panels.py) `SettingsPanel.change_startup`; [windows.py](../kiosk/launcher/windows.py) `startup_enabled`, `set_startup` | Change the switch with kiosk auto-open disabled and compare the registry entry. Sign out and sign back in to verify startup when the test machine permits it. |
| Save and reload settings | Settings → Save settings | [panels.py](../kiosk/launcher/panels.py) `SettingsPanel.save`; [window.py](../kiosk/launcher/window.py) `Launcher.save_settings`; [settings.py](../kiosk/launcher/settings.py) `Settings`, `SettingsFile` | Choose a new port, browser and delay, save, exit and reopen. Check the stored value and actual binding. Run `tests.test_launcher`. |
| Read local administrator status, create an account, or reset the password | Administrator tab | [panels.py](../kiosk/launcher/panels.py) `AccessPanel.refresh`, `AccessPanel.submit`; [credentials.py](../kiosk/core/credentials.py) `local_admin_status`, `save_admin_password` | Use a clean test database, create the administrator and verify the displayed login. Check a database read failure and password reset with session revocation. Run `tests.test_diagnostics` and `tests.test_credentials`. |
| Investigate a fault or export diagnostics with the server stopped | Diagnostics tab → Logs or Error reports | [diagnostic_panel.py](../kiosk/launcher/diagnostic_panel.py) `DiagnosticPanel`, [diagnostic_review.py](../kiosk/core/diagnostic_review.py) `overview`, `export_zip` | Stop the isolated server, open a report and save a ZIP. Run `tests.test_diagnostics`. |

## Settings and data

- The application directory is the folder containing the EXEs. The server still uses `instance/kiosk.sqlite`, `instance/session.key`, `instance/uploads/`, and `kiosk/static/uploads/` relative to that folder. The browser resources are packaged under `_internal`.
- `instance/launcher.json` stores the bind address and port, kiosk auto-open, delay, browser choice, and `startup_page`. Choose **Home**, **Feed**, or **TV** in Settings. Existing files without the field select Home (`/kiosk`). The timer and **Open now** during a countdown open the selected page after readiness. The Server tab's manual links keep their existing behavior. Turning auto-open off cancels an active countdown.
- **Open after (seconds)** accepts a number from 0 to 3600. The countdown begins after server readiness. Zero opens the page as soon as the server is ready. Saving a new delay during a countdown keeps its elapsed time and recalculates the remaining time. After cancellation or browser opening, the new value applies at the next server start.
- The defaults are `0.0.0.0:5000`, kiosk auto-open enabled, and 10 seconds after readiness. When present, Chrome is chosen first, then Edge. A saved browser choice applies at the next kiosk open. Network changes apply at the next server start.
- When saved settings cannot be read or validated, the server stays stopped and the original file stays in place. Review the recovery draft in **Settings**, save it, and start the server explicitly. The draft uses loopback with kiosk auto-open disabled.
- Windows startup starts disabled. That switch writes independently to `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` under `Kiosk_v001_<installation id>`, using the full launcher path. It takes effect immediately and requires no administrator privileges. Disable it before relocating a registered installation. [Windows Run keys](https://learn.microsoft.com/en-us/windows/win32/setupapi/run-and-runonce-registry-keys)
- The kiosk button and the Kiosk row use the selected fullscreen browser. Chrome uses the persistent `instance/browser/chrome-<port>` profile, scoped to the installation and local port. It retains browser storage including the post volume and mute setting across Chrome restarts. Edge uses a temporary profile. Other page links use the browser registered with Windows for web URLs. The launcher leaves the Windows default browser association in place.

## Server ownership and failures

The launcher has one window instance per installation per Windows session. It starts Waitress in a child process with an exclusive Windows listener. It verifies HTTP 200 on `/api/version` and checks that the response contains the private challenge sent to that child. Ordinary API responses retain their existing fields. The dashboard displays the listener address and the actual port. With a wildcard listener, this computer uses `127.0.0.1` and other devices use a detected LAN address. [Windows exclusive socket binding](https://learn.microsoft.com/en-us/windows/win32/winsock/using-so-reuseaddr-and-so-exclusiveaddruse)

Stop cancels the pending countdown and closes the child's control pipe. The child closes Waitress, and the launcher waits for the process to exit before enabling another start. If graceful shutdown times out, the launcher attempts to terminate its own child. A port owned by another process results in a bind error with a prompt to choose a different port. Stop and exit target only the supervised child.

The browser launch checks the process associated with the dedicated Chromium profile and waits up to 40 seconds for an uncloaked window that covers its monitor. Looking up the profile also handles Chrome or Edge forwarding the command from the starting process to another browser process. When the selected browser is missing or fails the fullscreen check, the launcher offers Settings and keeps the selected preference available to change. The server remains available. [Chromium process lookup](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/chrome/browser/win/chrome_process_finder.cc) · [Microsoft Edge kiosk mode](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-configure-kiosk-mode)

The launcher opens Chrome with `--kiosk`. A regular browser window uses the DOM Fullscreen API on `/kiosk` and `/kiosk/feed`. An accepted password leaves DOM fullscreen. In launcher-opened Chrome at the local loopback link, it instead closes the dedicated kiosk window while the server keeps running. The worker accepts this action only on loopback with valid CSRF, administrator credentials, and an installation- and port-bound HMAC that the launcher passes in the URL fragment. It finds the fullscreen window by the exact Chrome executable and that installation's dedicated profile. The normal browser and server remain open. Edge and native Chrome on a non-loopback address can close the native kiosk window with Alt+F4. [Fullscreen API](https://developer.mozilla.org/en-US/docs/Web/API/Document/exitFullscreen)

The TV startup page opens in a regular window of the configured browser so the TV page can enter and leave its own fullscreen mode. The kiosk home and feed start in browser kiosk mode. Autostart brings an existing matching Chrome display forward. Before opening a different page, it closes the previous display in the dedicated installation profile. Readiness and replacement use the main browser window, including when Chrome opens a translation prompt. Other Chrome profiles are independent. [Win32 window ownership](https://learn.microsoft.com/en-us/windows/win32/winmsg/window-features#owned-windows)

Administrator operations run locally against the existing database, including when the server is stopped. Enter the current password to change the username, password or both. Leave both new password fields blank to keep the current password. **Show password** reveals the entered passwords. Leaving the tab, hiding the launcher or submitting masks them again. **Forgot password?** opens the separate local reset action. The CLI `--reset-admin-password` also resets the existing record. A successful change or reset revokes the existing web sessions. Local password input stays in the launcher or interactive CLI.

## Appearance

The launcher uses the applied theme from `instance/kiosk.sqlite`. It reads the same palette as the web app, maps it to Tk/ttk colors and fonts, and checks for palette changes every three seconds. It can read the last applied theme while the HTTP server is stopped. An installation without an accessible valid theme uses Classic. The Windows window frame and native file dialogs follow Windows appearance.

## Local diagnostic journal

Use **Diagnostics** in the launcher or select **Diagnostics** on the administrator home page (`/admin/diagnostics`). The launcher reads local files after the server stops. Web review and downloads use the normal administrator session and existing LAN binding. Use **Logs** for UTC chronology and **Error reports** for grouped incidents, then choose a row to open its details. Search technical fields or filter by inclusive UTC dates, component, screen ID or event. **Screens** shows each display's ID, last message received and the latest reported view. In the launcher Diagnostics tab, **Copy brief summary** (`Скопировать краткую сводку`) copies the version and recent diagnostic events for sharing. **Collect everything** saves the full ZIP.

- `instance/logs/launcher.log` and `server.log` each hold up to 2 MiB plus two archives. Review reads all six filenames through the same field allowlist, including during rotation. Repeated log errors can be consolidated. The startup report on stdout and the log-availability signal on the separate pipe keep their original protocol.
- `instance/logs/reports.sqlite` stores individual incident records, related events, acknowledged display IDs and latest display state. Reports group by component, screen ID, event, reason, error code and code location. Each case keeps its own time and post/slide context. Cases expire after 30 days, and the next writer startup or write prunes expired data. Caps are 3,000 cases, 12,000 delivery receipts, 192 displays and 8,192 SQLite pages, normally 32 MiB for the database. The oldest entries can age out sooner at capacity. The app keeps displaying content if diagnostics is unavailable.
- A confirmed successful readiness or stop can mark previous server failures recovered. A display outage is recorded after three consecutive failed content polls and closes after a successful poll. One failed poll is a log warning. The failure time from a queued display event uses the browser clock. Last message uses the server clock. A screen ID belongs to one browser profile, origin and screen type. Legacy browsers that use the previous payload appear without an individual ID. [API reference](../kiosk/features/api/README.md)
- **All logs**, **All reports**, **Current filter**, and **Download report** produce their own ZIPs. **Collect everything** adds all available logs, reports and screen states. ZIPs contain readable text and structured JSON or JSONL. `summary.json` records output date ranges, sources, build and omissions. Exports exclude arbitrary exception text, URLs, credentials, post text, uploads and application database files. Filtered report exports include matching cases with their preceding context.

For an occupied port, look for `server_start_failed` with `reason=port_unavailable` and Windows code `10048` or `10013`. The latter can indicate a reserved port. `server_exited` establishes an unexpected process termination. The exit code alone may leave the cause unknown. A missing story image adds the display ID and post/slide at the time of failure.

The interactive PC5 check of the diagnostics checkpoint (`7ba2be7`) verified these records, a normal stop with port release, clipboard export after Stop, restart persistence, rotation of both files, invalid preferences, browser failure, and operations with the journal directory unavailable. The final package started on PC4 and PC5. On PC4 a real Tk source window supervised the same packaged worker through the injected queue failure, Stop and clipboard export. See the [before/after verification](TZ_PROGRESS.md#kiosk-light-v1-audit-fixes---2026-12-05).

## Build and CLI

From the repository root, use the Windows x64 CPython 3.14.5 project environment documented in the [root README](../README.md#environment).

For distribution with the offline updater, use the [managed release command](#build-and-sign-a-release). The direct spec command below builds the application runtime used inside a managed release.

```powershell
$env:KIOSK_BUILD_ID = git rev-parse HEAD
python -m PyInstaller --noconfirm --distpath dist --workpath build/launcher Kiosk_v001.spec
```

Set `KIOSK_BUILD_ID` for a clean, committed package to include its source commit in reports.

Keep the contents of `dist/Kiosk_v001/` together. The folder contains `Kiosk_v001.exe`, `Kiosk_v001_cli.exe`, and `_internal`. Use the GUI executable for normal operation and the console executable for interactive commands and scripts that wait for an exit code.

The Python environment must include working Tcl/Tk. If the target output contains runtime data, the spec requires a fresh `--distpath`.

```powershell
.\Kiosk_v001_cli.exe --help
.\Kiosk_v001_cli.exe --host 127.0.0.1 --port 53127 --no-client
.\Kiosk_v001_cli.exe --port 53127 --open-kiosk
.\Kiosk_v001_cli.exe --port 53127 --open-tv
.\Kiosk_v001_cli.exe --setup-admin
.\Kiosk_v001_cli.exe --reset-admin-password
```

Run either display flag alone. Combine host, port and `--no-client` as before. Password commands require an interactive local terminal. Explicit legacy flags also dispatch from `Kiosk_v001.exe`, with console output attached when available. `python serve.py` retains the source CLI and accepts `--launcher` for the GUI.

## Isolated verification

Build into a fresh output directory or copy the build folder before using it. Start with only the packaged files. Do not copy `instance` or editable uploads from a live installation. To avoid port 5000 and the LAN during checks, prepare `instance/launcher.json` **inside the test copy** while the launcher is closed, using a free loopback port and a longer countdown for the first walkthrough:

```json
{"host":"127.0.0.1","port":53127,"auto_kiosk":true,"delay":30,"browser":"chrome"}
```

Set the post volume and mute sound in launcher Chrome, use the fullscreen button with valid credentials, confirm only the kiosk window closes, and open it again at the same port. Check that the values remain. Repeat after a Windows restart when the VM can sign in.

Check that the port is free before opening the EXE. Test the occupied-port case with a separate listener. Check that the normal server stops responding and the listener is released before retrying. Turn off Windows startup for the test copy before discarding it.

```powershell
python -m unittest tests.test_launcher tests.test_mvp_smoke tests.test_credentials tests.test_session_security
node tests/test_kiosk_request_security.js
node tests/test_tv_updates.js
```

### Verification status

PC4 and PC5 ran the same Windows x64 package built with CPython 3.14.5 and PyInstaller 6.22.3. The GUI EXE SHA-256 was `B8BA40A913608BD4056D684829CC0490E4483F5609174A6B3AA10CC3E34BA754`.

- Both Windows 10 Pro VMs passed all 53 Python tests and both JavaScript checks. The unmodified package started a GUI window with the Windows GUI subsystem, returned HTTP 200 on the six listed routes and 302 for unauthenticated `/admin`, auto-opened Chrome fullscreen, preserved the existing server on a duplicate launch, released the worker after parent exit, and ran the technical CLI flags.
- On PC4 and PC5, the interactive controller check passed link opening and copying, countdown cancellation, local admin setup and reset with revocation, tray hide and restore, cancellation and confirmation of exit, stop and restart, occupied port, unavailable browser handling, independent startup switches, and manual and timed fullscreen. The manual path also opened the selected Edge profile. Fullscreen was checked through the native browser process and monitor bounds. PC5 passed the controller check on an isolated rerun after the first run's restart observation timed out.
- A new packaged launcher process on each VM read the preferences saved by the preceding run. It served the saved port on loopback and the guest LAN address, kept Edge selected, and left kiosk auto-open disabled.
- Windows startup registration and removal were exercised with disposable app paths on both VMs. After a fresh Windows sign-in on PC5, the registered EXE appeared in the new interactive session and served `/api/version` successfully. The sign-in fixture had kiosk auto-open disabled. A LAN connection from a separate device remains pending.

## Offline updates

Use the managed installation with `Kiosk_v001.exe`, `Kiosk_v001_cli.exe`, `seed` and `update-trust.json` in the same folder. The two entry executables stay at those paths across updates. The active program and data are under `store/slots/<id>/program` and `store/slots/<id>/data`. That data directory preserves the relative `instance` and `kiosk/static/uploads` paths. `instance` includes the database, private uploads, originals, drafts, session key, launcher settings, reports, logs and persistent Chrome profiles. The launcher continues to use the same host, port and browser preferences. Windows startup points to the permanent entry. Normal updates use the existing registry entry. The one-time legacy transfer retargets the exact legacy registration when it exists.

### One-time transfer

The supported legacy GUI and CLI have version `1.0.0-light.1`, build `56f589dbc4c67ee1c50833f9e853a5e622eb7c35`. Their SHA-256 values are `6e0c6cf9a11f994b7af52d2897e8dc70e8697078f2fa3bb51b6f2c3d3db6791c` and `7dd22a3524df2385a62259d8d6ea6bd0823d7b7993ede3e83b92470b0248d894`. The importer checks all packaged program files and the original SQLite fingerprint. Use an empty managed installation and stop the old launcher and its server before the transfer.

```powershell
.\Kiosk_v001_cli.exe --import-legacy 'D:\Kiosk-Legacy'
.\Kiosk_v001.exe
```

Open the existing posts and account in the new installation before retiring the legacy shortcut. The original source folder stays available for inspection. Subsequent updates run from the **Updates** launcher tab.

### Install and recover

The 1.0.0-light.7 package accepts installed release 1.0.0-light.5 with SQLite schema 1. It keeps schema 1. For an older installation, use its separately verified route to 1.0.0-light.5 before selecting this package.

The .5 launcher can report `FileNotFoundError` during preflight if a deep installation path and the Chrome profile exceed Windows directory enumeration limits. The existing server and data remain active. Record the failing path and keep the installation in place. The .7 package cannot correct a failure that occurs before the .5 installer starts.

Choose the `.kiosk-update` file, check the installed and target versions, enter the current Kiosk administrator credentials, and select **Install**. The username follows the administrator record after it is renamed. The preflight runs while the server is available. The installer confirms the contents again before the restart. Choose a directory on a separate local volume for the optional external copy. Its filesystem must support Windows ACLs. If that copy fails, retry, choose another destination, or continue with the verified mandatory local recovery point. Cancellation is available through preparation until activation begins.

The update report is available while the server is stopped. Export it from **Updates**, or copy `store/update-report.json` if the launcher cannot open. Previous request records are under `store/requests`. Each entry records the versions, stage, migration ID when applicable, and sanitized reason. The local recovery point lives under `store/recovery/<request-id>`. Keep recovery directories private. They contain credentials as stored hashes, the session key and the full working data.

To verify a copy on a separate, empty managed installation, use:

```powershell
.\Kiosk_v001_cli.exe --restore-copy 'E:\Kiosk-recovery-<id>'
```

Use a managed starter with the same trusted signing keys and the matching seed if the restored version was the seed. The restore verifies both the recovery manifest and trusted program before probing it. A restoration is refused when the target already has a database. After a successful activation, use a newer signed repair release with the active data. Starting the permanent launcher never rewinds the database to an older recovery point.

The current launcher checks actual nested paths and the planned snapshot and candidate locations before stopping the server. An unusable external destination can be replaced or omitted. Windows settings are not changed. The already installed .5 and .7 launchers cannot accept a normal update package if their own preflight fails on a deep profile path. Use the corrected starter for first delivery.

On a running installation the Updates tab warns web admins, waits for local editor confirmations and drains writes before closing its managed Chrome profile. A timeout or storage failure leaves the existing server running. The update report records the stage and reason.

### Build and sign a release

Use the normal PyInstaller environment. Create or export a release public trust file on the dedicated signing workstation. Private RSA keys stay in the Windows certificate store or signing hardware. With PowerShell 7, the signing helper can export the public components and sign the canonical manifest without exporting the private key.

```powershell
$key = .\tools\sign_update.ps1 -Thumbprint $releaseCertificateThumbprint -Trust $trust
$build = (git rev-parse HEAD).Trim()
python -m tools.build_update build --version 1.0.0-light.2 --build-id $build --runtime-out build/release-2 --work build/release-work --installation dist/managed/Kiosk_v001 --trust $trust
python -m tools.build_update build --version 1.0.0-light.3 --build-id $build --runtime-out build/release-3 --work build/release-work
python -m tools.build_update manifest build/release-3/Kiosk_v001 $key build/release-3.json --from 1.0.0-light.2:1
.\tools\sign_update.ps1 -Thumbprint $releaseCertificateThumbprint -Trust $trust -Manifest build/release-3.json -Signature build/release-3.sig
python -m tools.build_update pack build/release-3/Kiosk_v001 build/release-3.json build/release-3.sig $trust dist/Kiosk-Light-1.0.0-light.3.kiosk-update
```

Repeat `--from version:schema` for every independently verified source release. Use `--test-schema` only with isolated data and separate test signing keys. The signed canonical manifest binds the product, Windows x64 platform, release, Git build ID, source pairs, target schema and every payload file's size and SHA-256. Windows CNG verifies RSA PKCS#1 with SHA-256. Both permanent entry executables embed the chosen public trust file and pass it to their managed runtime. The adjacent JSON is a public copy for release tools. Changing it cannot change the runtime trust decision. [Microsoft CNG signature verification](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcryptverifysignature)

Rotate the public trust store through a separately verified installation maintenance action. Build new permanent entries with a dual-key trust file obtained on the signing workstation. Verify both public fingerprints through the release channel, and replace the two permanent entries and the companion public JSON while the launcher and updater are closed. Pilot a package signed by the new key before retiring the previous key. Use the same verified procedure to remove a revoked key. Runtime update payloads cannot alter permanent entry points.

The production public trust file is `tools/release-trust.json`. To back up an exportable release key, use the Windows certificate export wizard, choose PFX with AES-256/SHA-256 and enter a dedicated password in Windows. Keep the PFX in the approved private location outside source control, packages and installations. A local recovery test can open the PFX with `EphemeralKeySet`, sign a fresh challenge and verify with the permanent launcher's embedded key:

```powershell
.\Kiosk_v001_cli.exe --verify-release-proof $key $challengeFile $signatureFile
```

The challenge is the ASCII prefix `KioskLight-PFX-Proof` followed by 32 cryptographically random bytes. The signature is raw RSA PKCS#1 with SHA-256. For a cross-machine test, open the PFX on the trusted destination computer and return only the challenge signature. [Microsoft certificate backup and import](https://learn.microsoft.com/en-us/windows-server/identity/ad-cs/inspect-certificates-manage-certificate-stores)

See the [migration contract](../kiosk/updates/README.md#transaction-and-migration-contract) and [offline update checks](TESTING.md#offline-update-checks).
