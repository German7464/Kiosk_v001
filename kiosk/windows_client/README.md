# Windows display client

## Purpose

Play the [Windows display cache](../display_cache/README.md) with the shared browser player. Start one OfflinePlayer per approved screen. It binds only to a random loopback port and accepts no remote administration.

## Related files

[Player](player.py) takes an already verified [Snapshot](../display_cache/snapshot.py). [Display polling](../static/js/display_poll.js) handles local change and withdrawal events. The caller must verify the machine, device, server and page trust before opening a snapshot. Never log the single-use entry URL or session cookie.

## Desktop host

After an interactive combined setup, the launcher waits for a post addressed to this screen before opening a blank display over the editor. Close the editor to see the first received post, or choose **Open screen** at any time. A protected screen, sign-in startup and an update trial still use the normal display sequence. Intentional exit does not trigger a restart after a cleanup error.

The approved editor alone can open the system photo and MP3 pickers. [Page](qt_view_policy.py) maps recognized media to fixed native filters and ignores a supplied path. The parent still monitors process exit while an operator chooses a file. Closing a picker resumes the normal responsiveness deadline. After a management window crash, sign in again and check **Continue draft**. No request is automatically repeated.

Windows 10 x64 (1809 or later) and Windows 11 x64 use the pinned Python and Qt components in [Build and release](../../docs/BUILD_AND_RELEASE.md). Allow space for the program, a staged replacement, rollback, the installation's data and the display cache. The test guest had 4 GiB and 4 vCPUs. Minimum memory and processor requirements still need measurement. Keep writable private storage on a local disk. The installer uses Qt Widgets, the regular pages use Qt WebEngine and only rescue and early error reporting use Tk.

- [DesktopCore](desktop_core.py) owns the [Win32 scheduler](desktop_loop.py), [site](site.py), synchronization, update watchers and tray. No Qt event loop drives background work. The shortcut signals the existing controller. Close hides the launcher and frees its renderer. Use Quit for a deliberate stop and confirm the server warning. The tray and shortcut reopen the dashboard.
- [LauncherHost](desktop_host.py) binds a random loopback port. A single-use entry creates a strict HTTP-only cookie. The controller checks host, origin and a session nonce. The Web client reads `/state`, posts bounded commands to `/action` and writes validated settings to `/training/appearance`. Native window commands travel over private child pipes. No page receives a general execution, shell or file API.
- [Views](view_process.py) start [Qt frames](qt_frame.py) only on demand. [Page policy](qt_view_policy.py) fences each profile to its own origin. Public playback has no editor cookie. Management retains local editor storage for the approved device. For new editor profiles longer than 128 UTF-16 code units, [view_folder](desktop.py) uses a private, installation- and device-specific directory under `%LOCALAPPDATA%/ScreenAxis/Editor`. This leaves room for Chromium's IndexedDB file names. Existing profile directories stay in place. Closing the editor drops its server session. Use personal login again when prompted. Registration is independent of the UI session.
- The [health monitor](desktop_repair.py) distinguishes current content from an applied generation, checks free space, write access, data and engine files, and wakes synchronization. Saved address changes require a unique discovery match and the existing authenticated relocation handshake. A server waits for its selected interface and never binds a wider address. Only non-secret [settings](desktop_settings.py) have a matching checksummed copy. If both copies fail, preserve data for recovery.
- After a renderer fault the [view](qt_view_runtime.py) can reload and recreate its page. The controller retries failed processes with delays of 2, 6 and 15 seconds and enables software rendering on repeated failure. Reopening an editor requires a new session. Unsaved actions are never automatically replayed. A [separate rescue process](desktop_rescue.py) survives missing WebEngine resources. It can retry, select software rendering, request a check or offer an authorized shutdown. A missing binary requires repair from trusted media. A missing launcher template does not invalidate cached playback.
- Ordinary device approval uses a short-lived in-memory grant after owner login. It binds the reviewed requests, existing owner credential stamp, selected proof and code. Check matching groups explicitly. Screen registrations, protected exit, device identity checks and trust remain mandatory.
- Use **Training** at first use or on the dashboard for the [shared guided practice](../features/training/README.md#windows-onboarding). Creating a site in a lesson neither saves credentials nor binds a listener. For actual setup enter a name, login and private password, choose playback, explicitly allow network access if needed and review startup. The first publication shortcut leads to a new post after login. If the editor is already open, return to that window and save any changes before opening Training in its menu.
- To connect a screen to a local-only site, use the device settings and explicitly approve the [network change](site_network.py) as administrator. A single address can be suggested. When several adapters are available, choose the one shared by the displays. The service keeps its port and never binds all interfaces. Close the editor first. The client must still compare the verification groups with the administrator. Discovery is a separate choice. Interrupted changes keep a recovery journal until the original service and registered local clients have been restored. **Check and repair** can finish that rollback.
- The current client displays project photographs including JPEG, PNG and WebP, and plays MP3 soundtracks. The stock engine reported no H.264/AAC support. There is no video publishing workflow in this version. No proprietary codec pack or independent engine updater is installed.

## Related database tables

The player does not open a database. Registration, rights, posts, settings and receipts remain on the server. The host must pass only the active authorized snapshot and explicitly stop playback on revocation.

## Routes and API endpoints

The host exchanges a short-lived `/open/<token>` for a loopback session and redirects to the assigned mode. Local routes serve the signed documents and versioned static resources, authorized media, `/api/saved-display`, `/api/version`, `/api/local-events` and `/disconnected`. Use the entry URL from `start()` within 60 seconds. A new `entry_url()` invalidates the previous unused URL. The HTTP-only session allows up to two concurrent notification streams. Wrong hosts and cross-origin requests return 403. Call `replace(snapshot)` when the authorized set changes, `revoke()` on confirmed revocation and `stop()` on shutdown. Authenticated requests for revoked data return 410.

## Content version

The player reads the snapshot versions without writing to the server. A local change wakes the regular display poll. The additional `local_revision` identifies the actual authorized display data. A change to permissions can remove a post without an edit to the global content version. A page-only switch keeps this revision unchanged. The saved display response includes `local_volume` from 0 to 100. TV and kiosk apply it before the first soundtrack. The kiosk volume control can adjust it during use. A cache entry alone is not a playback confirmation.

## Kiosk, TV and administration

Kiosk uses `/kiosk` and `/kiosk/feed`. TV uses `/tv`. Each mode must deny the other mode. The player has no admin panel, personal login or setup route. [Waitress checks](../../tests/test_offline_player.py) use freshly signed fixtures. The [managed Chrome scenario](../../tools/browser_checks/offline.cjs) uses a separate test controller for switching sets and never serves the original page routes. Run `python -B -m tools.browser_checks --scenario offline --close-timeout 15` on Windows with the local story fixtures.

## Client lifecycle

Create [DisplaySession](session.py) with an approved [DeviceClient](../device_transport/README.md), private cache parent and release keys from the application. Use `start()` to restore first and then connect. On the ready notification use `session.player.entry_url()` for an isolated browser. Stop the session at shutdown. A registered device has separate storage per mode. Never start the player when the protected profile cannot be opened.

One worker staggers startup and calls the device heartbeat every 30 seconds, including between ranges during long downloads. Disconnects back off up to two minutes and respect server retry delays. When the authorized set shrinks, the cache calls the withdrawal handler before fetching missing bytes. Authenticated revocation blocks both mode caches.

The saved page reports its actual data revision, web version, generation and current post to `POST /api/local-applied` after rendering. This local endpoint requires the exact origin and player session. An outdated generation or different page version returns 409. A report expires after 45 seconds. The client includes the verified result in the next device heartbeat. A client can confirm that a set was applied without claiming that anyone saw a post.

## Lab application

Build on Windows with `python -B -m tools.build_display_lab Trial1` using an unused name and the development dependencies. The [builder](../../tools/build_display_lab.py) generates a fresh test key, records the source base and signs the bundled pages and a separate controls update. The private key is temporary. Keep the entire `build/display-lab/Trial1/ScreenAxis` folder together. Distribute that same clean build to both lab machines before setup. Use a writable private folder. Keep the bundled engine and notices with the executable. These test keys and packages are for isolated data only.

Start [ScreenAxis.exe](../../screen_axis.py). The [setup page](../templates/desktop.html) offers a combined server with local playback, server only, display only or a portable display. The installer carries the language and role through to first use. Setup proposes loopback and port 5443 or an available port on a new installation. Select LAN access explicitly. Enter a site name and create an owner account, or authenticate as an existing owner. The [site](site.py) uses a separate schema 2 installation under `ScreenAxisData/site` and refuses to adopt an unrelated installation. Local management uses its own device and personal login. Stopping the application stops its local services.

Use **Enable LAN discovery** on the server to advertise the site name to nearby devices. The app remembers permission for the same site, address and port. Change of endpoint requires a new decision. Disable discovery to stop advertising. If the network blocks discovery, enter the address manually.

On the second computer select a discovered site or enter its address. Match the request and verification words on both computers. The administrator assigns a name, mode, language and volume. Keep the setup window available until approval or cancel the request. The [desktop](desktop.py) selects a protected profile per Windows machine. A moved portable folder needs approval again. Only installed roles offer startup on sign-in in a frozen build. Changes to the operator's regular browser profile and the existing pilot installation are outside this trial.

## Portable display

A new portable kit consists of `ScreenAxis.exe`, `_internal/` and `first-run.json`. Close the application and move these three items together. Open `ScreenAxis.exe` directly without installing it. A kit prepared for portable use keeps that role. The preset carries only the role, original setup language and a random kit identifier. Keep the preset with the program, including when renaming the folder or returning to the first PC.

The [profile selector](portable.py) puts the settings, device keys, cached publications, editor and playback browser profiles, and application updates in the Windows account's private `%LOCALAPPDATA%/ScreenAxis/Portable/<kit ID>/ScreenAxisData` folder. This storage stays on each PC. Keep it private. The kit identifier grants no access. The existing per-machine profile selection and Windows account protection still apply. Changing PCs starts with server selection and approval, even with no network. Returning to the original PC under the same Windows account reuses that registration and cached selection. Each computer receives compatible updates under its own registration.

Qt playback uses a separate off-the-record profile. Existing Chrome and Edge preferences are not imported, changed or deleted.

An older configured installation retains its original `ScreenAxisData` beside the application. Leave that directory on the original PC. To use the portable program elsewhere take only the three program items above, with the original preset if present. If setup offers multiple roles, choose **Portable display** before connecting. The application creates the new preset when needed. A bare program folder needs write access for the first setup. Do not copy identity files, browser profiles, cached content or manual certificates.

## Server address and site changes

On a remote or portable display choose **Server**. Close the editor first and obtain an authorized exit on a protected kiosk. Use **Verify and save** for a new address of the same installation. A matching name alone cannot authorize a change. The app verifies the original site identity, certificate authority and display key.

To move to a different site, enter its address, then choose **Change server**. Keep the existing server available. Its owner opens **Display requests → Server changes** and checks the destination. On the destination server follow the [display approval procedure](../device_transport/README.md#approving-a-new-display). Compare all six groups at both servers. On the display confirm the match and choose **Switch now**. Cancelling leaves the previous profile selected. If the destination already approved a cancelled request, have its owner revoke that unused display.

The [server panel](server_choice.py) and [profile transition](relocation.py) use a separate key for the new site. The old player remains available while the new site is checked. The display verifies the new signed pages and downloads its selection before changing the profile pointer. On denial or a network failure before the switch, keep using the old connection. An interrupted application may need to wait up to five minutes for a pending request to expire. After the switch the display asks the old site to withdraw access, including linked management. A persistent warning means the old owner should check the previous site's Screens panel. New publishing access requires a separate approval.

Run `python -B -m unittest tests.test_device_transfers` for two same-name HTTPS installations on loopback. The tests include owner denial, password change, destination outage, selection write failure and an unconfirmed retirement.

## Management from another screen

Open Publications on an approved display and request access. In the server's display requests, open publication access. Check the requesting device and all five words with the operator before confirming. The operator confirms the matching request and signs in personally. [Management controls](management.py) use a separate key and the [device service](../device_transport/README.md). Requests expire after five minutes. Removing publication access keeps playback available. Revoking the display also revokes its associated management device.

## Signed page updates

On the server choose **Updates**, select a pages-only `.kiosk-update` from local storage and review its version, dependencies and disk requirement. [Page review](page_update.py) uses the [existing installer](../updates/README.md) to verify the file. Enter the administrator credentials to apply it. The installer rechecks the signed manifest and active selection under the installation lock. If the file or selection changes, start again with the correct file. Restore previous pages uses the same approval and preserves the highest accepted version. Screens receive the selected pages on contact. The server confirmation is separate from application at a display.

Use `python -B -m unittest tests.test_display_site` for preflight, file replacement, owner checks and rollback. Use the HTTPS key action for planned renewal of the server certificate and its private key under the existing installation authority. [Rotation](rotation.py) leaves the current listener available if replacing the certificate fails.

## Protected exit

Set up the [one-time exit code](../features/devices/README.md#protected-kiosk-exit) from an approved administrator session before leaving a kiosk unattended. Verify receipt while online. Press Kiosk exit on the home screen or use Quit in the Windows window. Enter the 16 digits in the [native prompt](exit_prompt.py). A successful home-screen exit closes only this kiosk's playback window. The server stays available. A used or expired code requires a replacement on the next connection. On a combined installation the local owner can still open the management client with fresh owner credentials and sign in to issue a replacement.

The local player advertises `local_exit` only for a protected kiosk. A same-origin `POST /api/local-exit` with the playback session cookie requests the native prompt. It accepts no code or password. Closing a playback window through Windows does not authorize management or application shutdown. Use operating system kiosk restrictions for system shortcuts, process termination and physical access. This feature protects application controls.

On Windows, `python -B -m tools.browser_checks --scenario delivery --case-arg exit` checks the approved app, password change, uninterrupted playback, one-time use, cold disconnect and the prompt request. `python -B -m tools.browser_checks.window_exit` briefly opens a separate full-screen Chrome profile and exercises the Windows prompt online and offline. Like the managed browser runner it uses `--do-not-de-elevate` to retain browser ownership in a test job. The production launcher does not add that switch. Record startup in ordinary desktop sessions separately.

## Offline installation

Build a disposable Windows lab installer with `python -B -m tools.build_display_lab setup2 --with-installer`. Use a new run name for each build. Use `--with-recovery` when the recovery exercise requires it. The output under `build/display-lab/setup2` includes `ScreenAxisSetup.exe`, the runtime and a bundled signed page set. Lab keys grant no production trust. Python, Qt WebEngine, Chromium, JavaScript and translations are installed offline with the application.

Run `ScreenAxisSetup.exe` and select **Install in Windows**. Choose combined, server or display and a private local folder. The recommended LAB location is `%LOCALAPPDATA%/Programs/ScreenAxisLab`. Setup registers the product for the current Windows user with a Start menu shortcut. The desktop shortcut and opening the application at the end are optional. A repeat launch offers Open, Repair or Uninstall. Use the app's maintenance controls for signed updates. Repair uses the exact original payload and preserves the active update selection. To register an earlier extracted copy of the same kit, explicitly select its folder and confirm. Different files, trust or another registered location stop adoption. Never copy a site's credentials to make a different LAB compatible.

Under **Windows Settings → Apps** select the correct product (**SCREEN AXIS LAB** for testing), then **Uninstall**. [Removal](setup_review.py) keeps `ScreenAxisData` by default. To resume, run the same installer and choose the saved folder. Approval, publications, drafts, settings, training and the verified update state remain local. The second choice requires an explicit irreversible deletion confirmation. Close the editor, let updates finish and use the protected exit if requested. An unrelated shortcut, process, nested installation, linked object or external backup must never be treated as part of the selected installation. Only indexed, matching long-path editor caches can be included. Unmarked legacy profiles outside the installation stay in place.

**Portable display** is a separate extraction option. Alternatively extract `ScreenAxisPortable.zip` and open `ScreenAxis.exe`. No Windows product or startup registration is created. Read `START.txt` for the local data location. For unattended test extraction only, pass `--destination <fresh-folder> --role combined --language en`, substituting `server`, `display` or `portable` and `ru` or `de`. This compatibility path exits without launch or Windows registration. Moving a portable installation to a different machine requires fresh approval.

The parent process watches configured roles for unexpected termination. It waits 5, 15 and 30 seconds before successive restarts. A stable 120 seconds resets the budget. An explicit quit leaves the server stopped. Closing only the configured launcher keeps it running. The listener monitor also detects an unexpected HTTPS thread exit. After repeated failure, inspect the reported cause and correct it before starting the application again. Installation and supervision do not change the content version, database schema or public routes.

Install and run under the Windows account that will operate the display, with ordinary desktop privileges. A private folder created by an elevated account can be inaccessible after a normal sign-in. Use a fresh folder under the intended account. Keep any existing installation and its permissions intact.

The older sign-in harness targets external Chrome profiles. For the embedded client, verify the installed executable and its `--autostart` argument, then use an actual Windows sign-in on an isolated machine. Do not enable startup for Portable.

## Windows application updates

A frozen standalone or portable display checks for approved updates during synchronization. Open **App update** to inspect progress. The [download worker](software.py) uses the approved display connection to contact `POST /v1/software` and `POST /v1/software-chunk`. Each request fetches at most 1 MiB. Progress, approval, launch and failures return to the same server. Downloading and verification run separately from display synchronization. An interruption leaves a private partial file. **Pause** lasts until **Resume** or the next application start. A different server registration cannot approve the previous registration's download.

Closing a rollout on the server withdraws the local approval prompt on the next successful heartbeat. The app removes the unapproved download if its contents still match the recorded file list. A confirmed device revocation during download or approval blocks playback and the saved display immediately.

The [verification code](runtime_package.py) checks the format 2 manifest against the original installation's trusted keys, enforces an increasing Windows version and confirms the required server and signed page versions. The signed `windows` component is an [installer-compatible ZIP](installation.py) with `ScreenAxis.exe` and `_internal/` only. Its `_internal/display-lab/lab.json` contains the build, server version and optional separate `windows` version. Earlier builds use the version field for both. The client checks the archive digest, layout, release identity, key set and extracted files. The app rejects links, ambiguous paths, unsupported members and insufficient space before switching.

The [update panel](software_panel.py) shows the verified version, size and dependencies. Save edits and close the editor. On the next available check, the client validates the current server offer, device, dependencies, signature and local files and restarts automatically. **Install and restart** uses the same checks. A maintenance restart does not grant exit, consume a kiosk code or open management. A server change or active editor defers it. The original starter remains the Windows sign-in target. The [selector](runtime.py) uses `ScreenAxisData/runtime/selection.json` and separate program folders. Browser profiles, approved keys and the offline cache stay in the original data directory. A server or combined installation receives its program through the server component.

The [trial supervisor](runtime_launch.py) requires a fresh render report from the assigned TV or kiosk page. Startup alone never marks the update as launched. A failed trial restores the previous selection. If Windows interrupts the trial, use the original starter again. A damaged active slot falls back to the previous verified slot or the original installation. The installed version floor remains in force. Reconnect for the server to receive the pending receipt or error. For failed verification, ask the administrator to replace the damaged package. For a storage error, check free space and folder permissions before the administrator resumes distribution. Application updates do not change the post content version or add a public route.

For an isolated Windows lab use `python -B -m tools.build_display_lab Trial2 --with-client-update 1.0.0-light.17`. It produces the current runtime and `windows.kiosk-update` signed by one disposable lab issuer. Use a fresh name and check that PyInstaller includes Tcl/Tk. Run `python -B -m unittest tests.test_display_runtime tests.test_display_software` for package validation, interruption, rollback and live HTTPS. The [desktop check](../../tools/check_display_runtime.py) takes a clean build name, installs a separate display, exercises local consent in three languages and opens a temporary full-screen Chrome profile. Use `python -B -m tools.check_display_runtime Trial3 --build-managed` to build a separate [test-only candidate](../../tools/browser_checks/managed_trial.py) with Chrome kept in the Windows test job. That candidate is restricted to the test directory. Keep ordinary interactive Windows checks and release signing separate.

Implementation references include Python's [ZIP handling](https://docs.python.org/3/library/zipfile.html), the [PyInstaller subprocess guidance](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html) and Microsoft's [MoveFileExW reference](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-movefileexw).

## One-time managed transition

For a managed legacy installation, finish the verified .14 → .15 → .16 chain first. Save browser drafts, close both programs and keep a verified independent backup. Use matching trusted .16 resources on the same Windows computer. Create only the parent `ScreenAxisData` in the fresh installation. Leave `site` absent. Run the following in a local terminal and enter the existing owner's credentials when prompted.

```text
python -B -m tools.site_recovery --resources <matching-display-lab> --site <new-ScreenAxisData/site> adopt-managed <stopped-managed-root>
```

The [bridge](bridge.py) verifies the signed program, both locks, schema, page selection, media and owner. This transition requires legacy access with a single owner before device enrollment, pairing or selecting audiences. An existing site with protected identities uses encrypted recovery instead. The bridge transfers the checked publication data and compatible pages to a new directory and invalidates earlier browser sessions there. The old installation remains intact. Keep it stopped. Open the new application and confirm the existing owner during setup. The program creates its local keys and keeps the site ID. Review drafts and access before registering screens. Do not copy the old database over new work.

## Screen updates

Use **Updates → Choose update file** on the server to inspect a signed file on local media. Review the versions, dependencies, storage requirement and matching Windows and Android displays. The list groups potential recipients by platform, marks offline devices and shows the previous delivery’s reported versions when available. A device confirms its actual version and dependencies when it connects. The administrator must confirm the same file and audience. Standalone and portable displays receive client packages. A display sharing the server installation stays with that installation.

A server component must target this schema 2 installation and include the current version among its supported sources. The [coordinator](site_update.py) rechecks trust, dependencies, recipients, disk space and program paths. It stages the approved parts locally and records a restart in `ScreenAxisData/runtime/server.json`. Close the editor before confirming. The starter reopens the selected program and the original data slot automatically. Keep using the same shortcut. After a power loss, open it again. The file is no longer needed once staging has completed.

The [trial](site_trial.py) verifies the new version through the registered local management connection. Combined mode also requires a render receipt. The coordinator verifies the expected Web version and installed client requirements, then continues the saved delivery. One interrupted trial may retry. A failed trial restores the previous program and page selection, keeping subsequent database writes and media. If a confirmed program is damaged the starter can rebuild it from the same signed archive. If verification fails, keep the data folder and repair the signed program before retrying. Never replace the database with an earlier snapshot.

The [legacy managed installation](../updates/README.md) has a different launcher, server payload and upgrade path. Its package cannot replace a ScreenAxis executable. Earlier experimental starters without the coordinator require a one-time compatible starter upgrade before this workflow is available.

For mixed delivery, the pages component must be a complete independently signed pages-only file with the same version and requirements as its entry in the outer manifest. The server installs prerequisites in dependency order and confirms the pages before offering clients. An unsigned inner page set is suitable only for inspection of old bundles.

Open **Screen updates** and use **Refresh** to see queue, dependency, download, offline, approval, launch and failure states. Accept required system prompts on the device, including Android installation. A failure pauses the rollout. Correct the reported problem before choosing **Resume**. If the staged files are damaged, choose **End delivery** and select a verified package again. Ending delivery stops new transfers and keeps installed versions. A pending system installation can finish after closure. A page rollback below a client requirement is refused. Deliver a newer compatible page version instead.

For the access preview and recovery after losing the server's management profile, use the [device guide](../features/devices/README.md#restricting-browser-access).

For an isolated Portable launch and update trial use `python -B -m tools.check_display_runtime <fresh-name> --build-managed --portable` from the development checkout. Use the Qt checks in [testing](../../docs/TESTING.md#embedded-windows-client) for the current client. The managed Chrome entry is for earlier starters.

### One-time experimental starter upgrade

This procedure applies only to configured .16 ScreenAxis servers that predate the coordinator. Keep the existing installation and a checked encrypted backup. The supplier uses `python -B -m tools.refresh_site_starter prepare <original-program> <clean-coordinator-program> <starter.zip>` with matching trusted keys and different build IDs. Sign the resulting ZIP as a single format 2 Windows part with version and minimum server both `1.0.0-light.16`. Keep this transition file separate from ordinary site updates.

Stop the server and starter, close the editor and run `python -B -m tools.refresh_site_starter apply <installed-root> <signed-file>`. Authenticate as the existing owner. The [transition tool](../../tools/refresh_site_starter.py) checks the source inventory, site identity, trust, server state and selected pages. Both current and previous signed pages must be compatible with the new renderer. If either relies on older scripts, keep the working installation and request compatible transition media. Do not remove the selection or lower the Web minimum held for any device. The tool keeps the original program files in a private transition folder. Site data, devices and settings stay in place. If interrupted, run `python -B -m tools.refresh_site_starter resume <installed-root>`. Reopen the original ScreenAxis.exe. Subsequent compatible updates use the regular review above.

## Clean laboratory build

For coordinated builds use [Build_Lab and Build_Update](../../docs/BUILD_AND_RELEASE.md). The new entry saves protected test signing material in a private work directory for later matching updates. The original disposable builder below remains available for standalone test stations. The runtime keeps its original metadata paths for update compatibility. RELEASE PREPARE verifies an incomplete program against unsigned Web input and cannot create an installer until the baseline has a valid approved signature.

Use the assigned Git checkout on Windows x64, the [pinned Python environment](../../requirements.txt), the pinned Qt wheels and the [offline Android SDK, JDK and verified ZXing input](../../android/README.md#build-and-test). Run in an interactive Windows session with loopback discovery available. These commands create disposable installations and briefly open the Windows setup windows.

```powershell
python -B -m unittest tests.test_clean_delivery
python -B -m tools.build_clean_lab TrialClean1 --lab-build 13
```

Choose a fresh run name. The [builder](../../tools/build_clean_lab.py) verifies the dependencies and creates temporary Windows and Android packages under `build/axis-clean/<name>`. It takes the application from source, lists tracked page resources individually for [PyInstaller](https://pyinstaller.org/en/stable/usage.html#what-to-bundle-where-to-search) and generates the signed baseline from an empty temporary database. The Android app includes the same public verification key and obtains display pages after registration. Only the two checked files `ScreenAxisSetup.exe` and `ScreenAxis-lab.apk` go into `dist/axis-clean/<name>`. Keep the build directory private. Check the base revision, artifact hashes and results in `acceptance.json` there and record any working tree changes with the trial.

The [inventory check](../../tools/clean_inventory.py) compares page resources with source, checks signed pages, ZIP contents, [embedded Python archives](https://pyinstaller.org/en/stable/advanced-topics.html#inspecting-archives), module and Android asset lists, and tests for local paths and private material. The [first-run check](../../tools/check_clean_lab.py) runs the installer for server and display in separate empty folders. It checks every installed file and opens both packaged applications. It then exercises setup from source using the installed resources, creates the local administrator, enables discovery through the operator control, pairs by manual address and verifies discovery and registration again after restarting the server EXE. The phone and TV tests remain separate.

Each run uses a new temporary signing key for the pages and public trust. The Android package uses the private laboratory signing identity kept by the Android builder. Repeat runs intentionally have different credentials and hashes. Use a matching issuer across all packages of an upgrade trial. Updating an existing installation must use its trusted update path, never a clean install over existing data. The clean builder has no production mode. Release approval, production signing and verification against the actual predecessor are separate.
