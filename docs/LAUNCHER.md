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
| Create or reset admin locally | Administrator → Create administrator or Reset password | [panels.py](../kiosk/launcher/panels.py) `AccessPanel.refresh`, `AccessPanel.submit`; [credentials.py](../kiosk/core/credentials.py) `admin_mode`, `validate_password`, `save_admin_password` | Use a clean test database. Reject short and mismatched input, create admin, sign in, reset the password, verify the old session is rejected and sign in with the new password. Run `tests.test_credentials` and `tests.test_session_security`. |

## Settings and data

- The application directory is the folder containing the EXEs. The server still uses `instance/kiosk.sqlite`, `instance/session.key`, `instance/uploads/`, and `kiosk/static/uploads/` relative to that folder. The browser resources are packaged under `_internal`.
- `instance/launcher.json` stores the bind address and port, kiosk auto-open, delay, and browser choice. The defaults are `0.0.0.0:5000`, kiosk auto-open enabled, and 10 seconds after readiness. When present, Chrome is chosen first, then Edge. A saved browser choice applies at the next kiosk open. Network and delay changes apply at the next server start. Turning auto-open off cancels an active countdown.
- When saved settings cannot be read or validated, the server stays stopped and the original file stays in place. Review the recovery draft in **Settings**, save it, and start the server explicitly. The draft uses loopback with kiosk auto-open disabled.
- Windows startup starts disabled. That switch writes independently to `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` under `Kiosk_v001_<installation id>`, using the full launcher path. It takes effect immediately and requires no administrator privileges. Disable it before relocating a registered installation. [Windows Run keys](https://learn.microsoft.com/en-us/windows/win32/setupapi/run-and-runonce-registry-keys)
- The kiosk button and the Kiosk row use the selected fullscreen browser. Chrome uses the persistent `instance/browser/chrome-<port>` profile, scoped to the installation and local port. It retains browser storage including the post volume and mute setting across Chrome restarts. Edge uses a temporary profile. Other page links use the browser registered with Windows for web URLs. The launcher leaves the Windows default browser association in place.

## Server ownership and failures

The launcher has one window instance per installation per Windows session. It starts Waitress in a child process with an exclusive Windows listener. It verifies HTTP 200 on `/api/version` and checks that the response contains the private challenge sent to that child. Ordinary API responses retain their existing fields. The dashboard displays the listener address and the actual port. With a wildcard listener, this computer uses `127.0.0.1` and other devices use a detected LAN address. [Windows exclusive socket binding](https://learn.microsoft.com/en-us/windows/win32/winsock/using-so-reuseaddr-and-so-exclusiveaddruse)

Stop cancels the pending countdown and closes the child's control pipe. The child closes Waitress, and the launcher waits for the process to exit before enabling another start. If graceful shutdown times out, the launcher attempts to terminate its own child. A port owned by another process results in a bind error with a prompt to choose a different port. Stop and exit target only the supervised child.

The browser launch checks the process associated with the dedicated Chromium profile and waits up to 40 seconds for an uncloaked window that covers its monitor. Looking up the profile also handles Chrome or Edge forwarding the command from the starting process to another browser process. When the selected browser is missing or fails the fullscreen check, the launcher offers Settings and keeps the selected preference available to change. The server remains available. [Chromium process lookup](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/chrome/browser/win/chrome_process_finder.cc) · [Microsoft Edge kiosk mode](https://learn.microsoft.com/en-us/deployedge/microsoft-edge-configure-kiosk-mode)

The launcher opens Chrome with `--kiosk`. A regular browser window uses the DOM Fullscreen API on `/kiosk` and `/kiosk/feed`. An accepted password leaves DOM fullscreen. In launcher-opened Chrome at the local loopback link, it instead closes the dedicated kiosk window while the server keeps running. The worker accepts this action only on loopback with valid CSRF, administrator credentials, and an installation- and port-bound HMAC that the launcher passes in the URL fragment. It finds the fullscreen window by the exact Chrome executable and that installation's dedicated profile. The normal browser and server remain open. Edge and native Chrome on a non-loopback address can close the native kiosk window with Alt+F4. [Fullscreen API](https://developer.mozilla.org/en-US/docs/Web/API/Document/exitFullscreen)

Administrator operations run locally against the existing database. Both entries are masked. The password stays out of command arguments, diagnostics and the HTTP interface. Reset changes the existing credential token used to validate old admin sessions.

## Local diagnostic journal

Choose **Copy diagnostics** (`Скопировать диагностику`) in the launcher header, including while the server is stopped. The clipboard receives the application version and up to 16 recent validated technical events. The files are `instance/logs/launcher.log` and `instance/logs/server.log`. Each holds up to 2 MiB and retains up to two archives. The launcher and managed worker take separate writer leases. Correlated errors with the same event and reason are summarized with a repeat count.

The same clipboard text includes the latest accepted kiosk and TV view, each with a UTC timestamp, stable post ID, position and selection size, and optional slide index and count. The managed server atomically replaces `view-kiosk.json` and `view-tv.json` in the log directory. These files hold one view per screen type across all connected displays. Browse and slide changes update these files. Only failures enter the rotating log, with the view at the time of failure. For example, `display_image_failed` with `post: 42, position: 3, total: 12, slide: 2, slides: 5` identifies the failed photo. The session-protected ingest accepts only the documented numeric fields, screen names and error codes. Browser reports are best-effort while the server is reachable. [API reference](../kiosk/features/api/README.md)

Records contain UTC time, build version, component, event and optional predefined reason, numeric error code or repeat count. Application requests can record storage and database failures using those fields. The startup-report JSON on stdout is unchanged. The parent accepts a fixed log-availability notification on a separate pipe and discards other content from that pipe. If the journal is unavailable, the launcher shows a warning and keeps server controls available. It can copy recent launcher events from memory. Legacy standalone CLI commands keep their previous behavior.

For an occupied port, look for `server_start_failed` with `reason=port_unavailable` and Windows code `10048` or `10013`. A successful stop ends with a `server_stopped` event. An unexpected worker exit is recorded by the launcher.

The interactive PC5 check of the diagnostics checkpoint (`7ba2be7`) verified these records, a normal stop with port release, clipboard export after Stop, restart persistence, rotation of both files, invalid preferences, browser failure, and operations with the journal directory unavailable. The final package started on PC4 and PC5. On PC4 a real Tk source window supervised the same packaged worker through the injected queue failure, Stop and clipboard export. See the [before/after verification](TZ_PROGRESS.md#kiosk-light-v1-audit-fixes---2026-12-05).

## Build and CLI

From the repository root, use the Windows x64 CPython 3.14.5 project environment documented in the [root README](../README.md#environment).

```powershell
python -m PyInstaller --noconfirm --distpath dist --workpath build/launcher Kiosk_v001.spec
```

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
