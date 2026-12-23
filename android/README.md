# SCREEN AXIS Android lab client

## Purpose

One offline-built lab APK provides setup, discovery, display approval and saved playback for phones, tablets and TV launchers. The system locale selects English, Russian or German setup controls. The administrator assigns the mode, display language and volume. A saved or discovered address has no authority. This is a development build. Physical Android TV and manual pilot acceptance are still open.

## Files and integration

- `AndroidManifest.xml` declares phone and Leanback launchers, optional touchscreen and Leanback features, no cleartext traffic and no Android backup.
- `src/SetupActivity.java`, `res/layout/setup.xml` and the three string resource sets implement the form, input feedback, focus and permission flow. [Discovery](src/Discovery.java) uses [Android Network Service Discovery](https://developer.android.com/develop/connectivity/wifi/use-nsd) for up to seven seconds per search. Choose a result by name and address or enter the server manually.
- `src/RestartReminder.java` handles an optional notification after boot and user unlock. It uses a direct, immutable activity intent. It does not open a window over another application. On Leanback devices use the launcher icon. [Android background activity restrictions](https://developer.android.com/guide/components/activities/background-starts) apply.
- [ServerCandidate](src/ServerCandidate.java) and [input tests](tests/ServerCandidateTest.java) cover ASCII hostnames, IPv4 and decimal ports 1–65535. HTTPS defaults to 5443. [DeviceSettings](src/DeviceSettings.java) keeps the proposed address separate from the approved CA, device ID and display preferences.
- [DeviceKey](src/DeviceKey.java) holds a non-exported P-256 key in [Android Keystore](https://developer.android.com/privacy-and-security/keystore). [SiteConnection](src/SiteConnection.java) aborts the initial certificate probe, then uses [TLS validation](https://developer.android.com/privacy-and-security/security-ssl) against the proposed installation CA and the fixed name `screenaxis.local`. Each signed request uses a fresh nonce. [Enrollment](src/Enrollment.java) displays the short code and a separate verification string binding the CA and device key. The server and screen both require explicit confirmation. An approved screen accepts address changes only after checking its stored trust and server identity.
- [PairingQr](src/PairingQr.java) uses [ZXing Core](https://zxing.github.io/zxing/apidocs/com/google/zxing/qrcode/QRCodeWriter.html) to display the installation, request, short code and verification without a URL. An approved administrator can use the QR image or type the code under **Screens**. For an invitation, open **Invitation**, compare the six groups with the administrator and enter the one-time code. Confirm the match to send `POST /v1/invitation`. The current request deadline and attempt limits apply.
- [ScreenTransfer](src/ScreenTransfer.java) handles a deliberate **Request server change** separately from checking a changed network address. The current administrator compares the new installation verification and approves `/v1/request-switch`. The new administrator then approves an independent display key. The client checks the original approval through `/v1/confirm-switch` again before committing the new address, profile and trust. A cancelled request uses `/v1/cancel-switch`. After the local commit, `/v1/retire-switch` retires the previous display and associated management grant. If confirmation of retirement is lost, check revocation on the previous server. The new server requires its own separate management authorization.
- [DisplayStore](src/DisplayStore.java) stages 1 MiB or smaller ranges, resumes partial files and verifies SHA-256 before switching a private atomic selection. [Pages](src/Pages.java) checks the embedded release key, signed pages-only package, dependency, ZIP inventory and inner file hashes. The selection holds the previous set for cold recovery. A withdrawal discards old sets containing removed posts before further downloads. No older content remains on screen while the replacement is being verified.
- [DisplayActivity](src/DisplayActivity.java) and [SavedDisplay](src/SavedDisplay.java) serve only the authorized pages, media, local version and snapshot from a [WebView origin](https://developer.android.com/develop/ui/views/layout/webapps/load-local-content). WebView network, file and content access are blocked. The native app alone handles HTTPS. The page has no JavaScript bridge. A signed page can report its current revision after rendering. The client verifies generation, page version, display digest and post before sending the report on the next heartbeat.
- [ManagementActivity](src/ManagementActivity.java), [ManagementSession](src/ManagementSession.java) and the [form adapter](assets/management.js) open a separate admin WebView scoped to the approved site. A [message channel](https://developer.android.com/reference/android/webkit/WebMessagePort) transfers local POST data in 64 KiB pieces. Only the native client can contact the server. It signs each request and keeps the session cookie in memory. The file picker accepts up to 20 JPEG, PNG, WebP or MP3 inputs. A form including its headers and multipart overhead must fit the transport limit.
- `build.py` invokes local SDK tools. `tools/TvBanner.java` lays out the invariant SCREEN AXIS name and the existing project icon at 320 by 180 pixels. The banner is shared across languages because it contains only the product name.

## Build and test

Use Windows, Python 3, a JDK with Java 17 compilation support, Android SDK Platform 37.0, Build Tools 36.0.0 and ADB. Run from the repository root. Supply `--sdk` when the SDK is outside ANDROID_HOME, ANDROID_SDK_ROOT and the standard per-user Windows location.

Provision [ZXing Core 3.6.0](https://central.sonatype.com/artifact/com.google.zxing/core/3.6.0) once by adding `--prepare-qr` to the build command with internet access, or supply `android/.lab/core-3.6.0.jar` offline. Each build checks SHA-256 `79f35eddfe9d72b3a0c84324a712d6fd4c14263e34cff15cb2ab1f3fad6e5392` and includes its [Apache 2.0 license](assets/LICENSE-ZXing.txt) in the APK.

```powershell
python -B android/build.py --page-trust build/android-client/trust.json
Get-FileHash android/build/ScreenAxis-lab.apk
adb -d get-state
adb -d shell getprop ro.product.model
adb -d shell am get-current-user
```

Pass an independently verified public `update-trust.json` in the same format as the [Windows installer](../kiosk/updates/README.md). The path above is an example for an isolated test signer. Omitting `--page-trust` produces a setup build that cannot accept any pages. Never acquire release keys through pairing or discovery. The normal build runs offline. It compiles resources, runs input, QR round-trip and exit-code tests, creates DEX, aligns and signs the APK, then verifies alignment and signature. The initial local lab identity is generated under ignored `android/.lab/`. Keep its key and password private to retain the test upgrade path. APKs and output belong under ignored `android/build/`.

After confirming the assigned phone and current user, install for that user only. For an update of the same lab package and signer use `install -r`. Do not replace the legacy `org.kiosk.harness.mvpfeed` client.

```powershell
$profileId = (adb -d shell am get-current-user).Trim()
adb -d install --user $profileId android/build/ScreenAxis-lab.apk
adb -d shell am start -W -n org.screenaxis.client.lab/.SetupActivity
```

Find the test server or enter its address. Confirm that cancelling a request closes it on the server. Request a fresh code and have the administrator compare all six verification groups before approving. Confirm on the phone only if they match. Start the selected display. After the first successful transfer, stop the test server and force-stop only this test app. Confirm that cold playback shows the same items. Change a caption while offline and verify catch-up without image retransfers. Check withdrawal and revocation separately. Return the phone to its previous network state. On Android 17 or later check that denial preserves settings and permission can be restored in app settings. On Android TV verify focus, remote navigation, manual launch and wake on the device.

On a test phone enable the optional reminder, grant notification permission where required, reboot and unlock. Wait for the system to deliver the notification, then tap it and confirm the saved form opens. With notifications disabled, launch from the app list. See [the lab record](../docs/PROGRESS.md) for what has actually been observed. Unattended launch and playback remain pending.

## Data, routes and display behavior

The [HTTPS service](../kiosk/device_transport/README.md) provides `GET /v1/identity` and signed `POST /v1/status`, `begin`, `cancel`, `heartbeat` and `fetch`. See [device registration and sync](../kiosk/features/devices/README.md) for `site_identity`, `pairing_requests`, `devices`, settings, events and receipts. Android keeps no copy of the account database. The administrator approves the screen locally and manages publications through the existing admin panel. Pairing grants no editorial access.

The kiosk uses `/kiosk` and `/kiosk/feed`. TV opens `/tv`. Both reuse the localized signed pages, `/api/saved-display`, `/api/version`, versioned resources and the authorized media map. The heartbeat runs every 30 seconds after initial synchronization, with backoff and jitter after failure. The app stops playback on authenticated revocation. Preferences, downloads and receipts never change the content version. Author text remains unchanged. Volume applies to the shared web player and leaves system volume alone.

## Protected kiosk exit

Issue an administrator exit code under **Screens** and wait for the screen to acknowledge it. Before the first delivery, setup remains accessible. After delivery, [Back](https://developer.android.com/reference/android/window/OnBackInvokedDispatcher) and the setup button require a fresh 16-digit code, including after a cold offline launch. [KioskExit](src/KioskExit.java) protects the verifier and usage state with [Keystore AES-GCM](https://developer.android.com/reference/android/security/keystore/KeyGenParameterSpec). [ExitCode](src/ExitCode.java) uses the same [PBKDF2](https://developer.android.com/reference/javax/crypto/SecretKeyFactory) parameters and progressive delay after every three errors as the server. No administrator password or clear code is stored. Signed heartbeats deliver `X-Axis-Kiosk-Exit` and report the consumed identifier. A used or expired code requires reissue. Exiting returns to setup without signing in. The control applies to the app only. Android system navigation, task removal and device-owner policies remain separate.

## Management

Select management in setup. After display registration the client requests a second, independent Keystore key and proves possession through `POST /v1/request-management`. Compare all five words with the owner at the server, approve there, then confirm the match on Android. Cancelling calls `/v1/cancel-management`. The client checks the management profile, parent screen and installation using `/v1/status`. Revoking management closes the session and leaves display rights intact.

Use your individual account at `/admin/login`. The authenticated `/v1/manage` tunnel serves the existing [admin panel](../kiosk/features/admin/README.md) and its routes. Drafts and recovery copies do not advance the content version. Publishing changes the content available to the selected screens. To test offline drafts, edit a test post, interrupt connectivity before autosave, restart the app, reconnect and sign in again. Recover the local copy for the same post and account. A lost publication reply should produce one receipt lookup and a single publication. Test permission revocation independently while editing.

## Application updates

[SoftwareUpdate](src/SoftwareUpdate.java) reacts to a trusted heartbeat advertising `X-Axis-Software`. A separate signed connection sends the installed version, current signed pages version and progress to `POST /v1/software`. It resumes `POST /v1/software-chunk` in 512 KiB ranges from private app storage. The existing display stays active. The rollout has its own status in the [device service](../kiosk/device_transport/README.md) and does not change content versions or require a new Android database.

[AndroidRelease](src/AndroidRelease.java) verifies the signed format 2 manifest using the embedded update trust, including the minimum server version and any pages dependency. It checks the APK digest, package name, signing certificate, minimum and target Android versions, and the precise version code before offering installation. Build number N maps to `1.0.0-light.N`. For an isolated trial, build two APKs using the same `--page-trust` and lab signer, passing `--lab-build 8` and then `--lab-build 9`. Save each APK separately before the next build. The **android** part of the signed bundle contains the second APK.

From device setup select **Install update**. On a kiosk this requires the usual protected exit. If Android requires [install permission](https://developer.android.com/reference/android/content/pm/PackageManager#canRequestPackageInstalls()), return from settings and select Install again. [InstallResult](src/InstallResult.java) requests a [system installation with user confirmation](https://developer.android.com/reference/android/content/pm/PackageInstaller.SessionParams#setRequireUserAction(int)). Cancelling keeps the current application. Denying permission reports an error when playback reconnects. A paused or closed distribution cannot authorize installation. The app checks with the server immediately before submitting a verified APK. A signed pages change alone never requests installation.

After updating, open the application if Android does not resume it. The launch report requires the expected installed APK digest and an applied display generation. It can be retried after a lost response even if the server stopped advertising the completed rollout. Android installation and verification policies remain in force. ADB upgrade tests provide separate evidence from the system confirmation flow.

[Android network permissions](https://developer.android.com/privacy-and-security/local-network-permission) cover LAN access for API 37 targets. [Android TV entry points](https://developer.android.com/training/tv/get-started/create) describe launcher requirements. [APK signing](https://developer.android.com/tools/apksigner) requires alignment before signing.
