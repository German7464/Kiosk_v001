# Windows display client

## Purpose

Play the [Windows display cache](../display_cache/README.md) with the shared browser player. Start one OfflinePlayer per approved screen. It binds only to a random loopback port and accepts no remote administration.

## Related files

[Player](player.py) takes an already verified [Snapshot](../display_cache/snapshot.py). [Display polling](../static/js/display_poll.js) handles local change and withdrawal events. The caller must verify the machine, device, server and page trust before opening a snapshot. Never log the single-use entry URL or session cookie.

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

Build on Windows with `python -B -m tools.build_display_lab Trial1` using an unused name and the development dependencies. The [builder](../../tools/build_display_lab.py) generates a fresh test key, records the source base and signs the bundled pages and a separate controls update. The private key is temporary. Keep the entire `build/display-lab/Trial1/ScreenAxis` folder together. Distribute that same clean build to both lab machines before setup. Use Chrome or Edge and a writable private folder. These test keys and packages are for isolated data only.

Start [ScreenAxis.exe](../../screen_axis.py). The [setup window](setup.py) offers a combined server with local playback, server only, display only or a portable display. Select a language, a browser and an address on the server. Enter a site name and create an owner account, or authenticate as an existing owner. The [site](site.py) uses a separate schema 2 installation under `ScreenAxisData/site` and refuses to adopt an unrelated installation. Local management uses its own device and personal login. Stopping the application stops its local services.

On the second computer select a discovered site or enter its address. Match the request and verification words on both computers. The administrator assigns a name, mode, language and volume. Keep the setup window available until approval or cancel the request. The [desktop](desktop.py) selects a protected profile per Windows machine. A moved portable folder needs approval again. Only installed roles offer startup on sign-in in a frozen build. Changes to the operator's regular browser profile and the existing pilot installation are outside this trial.

## Management from another screen

Open Publications on an approved display and request access. In the server's display requests, open publication access. Check the requesting device and all five words with the operator before confirming. The operator confirms the matching request and signs in personally. [Management controls](management.py) use a separate key and the [device service](../device_transport/README.md). Requests expire after five minutes. Removing publication access keeps playback available. Revoking the display also revokes its associated management device.

## Signed page updates

On the server choose Pages, select a pages-only `.kiosk-update` from local storage and review its version, dependencies and disk requirement. [Page review](page_update.py) uses the [existing installer](../updates/README.md) to verify the file. Enter the administrator credentials to apply it. The installer rechecks the signed manifest and active selection under the installation lock. If the file or selection changes, start again with the correct file. Restore previous pages uses the same approval and preserves the highest accepted version. Screens receive the selected pages on contact. The server confirmation is separate from application at a display.

Use `python -B -m unittest tests.test_display_site` for preflight, file replacement, owner checks and rollback. Use the HTTPS key action for planned renewal of the server certificate and its private key under the existing installation authority. [Rotation](rotation.py) leaves the current listener available if replacing the certificate fails.

## Protected exit

Set up the [one-time exit code](../features/devices/README.md#protected-kiosk-exit) from an approved administrator session before leaving a kiosk unattended. Verify receipt while online. Press Kiosk exit on the home screen or use Quit in the Windows window. Enter the 16 digits in the [native prompt](exit_prompt.py). A successful home-screen exit closes only this kiosk's browser. The server stays available. A used or expired code requires a replacement on the next connection. On a combined installation the local owner can still open the management client with fresh owner credentials and sign in to issue a replacement.

The local player advertises `local_exit` only for a protected kiosk. A same-origin `POST /api/local-exit` with the playback session cookie requests the native prompt. It accepts no code or password. Closing a browser through Windows does not authorize management or application shutdown. Use operating system kiosk restrictions for system shortcuts, process termination and physical access. This feature protects application controls.

On Windows, `python -B -m tools.browser_checks --scenario delivery --case-arg exit` checks the approved app, password change, uninterrupted playback, one-time use, cold disconnect and the prompt request. `python -B -m tools.browser_checks.window_exit` briefly opens a separate full-screen Chrome profile and exercises the Windows prompt online and offline. Like the managed browser runner it uses `--do-not-de-elevate` to retain browser ownership in a test job. The production launcher does not add that switch. Record startup in ordinary desktop sessions separately.
