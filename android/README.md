# SCREEN AXIS Android lab client

## Purpose

This is the unpaired setup screen for [check 11](../PLANS.md#d-publish-from-an-approved-computer-or-phone). One offline-built test APK serves phone, tablet and TV launchers. It stores a proposed server, HTTPS port, startup mode and playback volume locally. The system locale selects English, Russian or German. A saved address has no authority. The app does not open a WebView, resolve the host, contact a server or register a device.

## Files and integration

- `AndroidManifest.xml` declares phone and Leanback launchers, optional touchscreen and Leanback features, no cleartext traffic and no Android backup.
- `src/SetupActivity.java`, `res/layout/setup.xml` and the three string resource sets implement the form, input feedback, focus and permission flow.
- `src/RestartReminder.java` handles an optional notification after boot and user unlock. It uses a direct, immutable activity intent. It does not open a window over another application. On Leanback devices use the launcher icon. [Android background activity restrictions](https://developer.android.com/guide/components/activities/background-starts) apply.
- `src/DeviceSettings.java` stores private preferences. `pendingServer()` returns an untrusted `ServerCandidate` or null. Use its HTTPS origin only as input to a future verified enrollment transport. A saved mode or server name never grants a role. Never place passwords, trusted identity or session credentials in these preferences.
- `src/ServerCandidate.java` and `tests/ServerCandidateTest.java` cover ASCII hostnames, IPv4 and decimal ports 1–65535. HTTPS defaults to 5443. Validation is syntactic. A future client must verify the server independently before sending credentials or accepting pages.
- `build.py` invokes local SDK tools. `tools/TvBanner.java` lays out the invariant SCREEN AXIS name and the existing project icon at 320 by 180 pixels. The banner is shared across languages because it contains only the product name.

## Build and test

Use Windows, Python 3, a JDK with Java 17 compilation support, Android SDK Platform 37.0, Build Tools 36.0.0 and ADB. Run from the repository root. Supply `--sdk` when the SDK is outside ANDROID_HOME, ANDROID_SDK_ROOT and the standard per-user Windows location.

```powershell
python -B android/build.py
Get-FileHash android/build/ScreenAxis-lab.apk
adb -d get-state
adb -d shell getprop ro.product.model
adb -d shell am get-current-user
```

The build does not download tools or dependencies. It compiles resources, runs the server candidate tests, creates DEX, aligns and signs the APK, then verifies its alignment and signature. The initial local lab identity is generated under ignored `android/.lab/`. Keep its key and password private to retain the test upgrade path. This is not a release signer. APKs and test output belong under ignored `android/build/`.

After confirming the assigned phone and current user, install for that user only. For an update of the same lab package and signer use `install -r`. Do not replace the legacy `org.kiosk.harness.mvpfeed` client.

```powershell
$profileId = (adb -d shell am get-current-user).Trim()
adb -d install --user $profileId android/build/ScreenAxis-lab.apk
adb -d shell am start -W -n org.screenaxis.client.lab/.SetupActivity
```

Enter a test address, change the mode with direction keys, adjust the level and save. Force-stop only this test client. Confirm that a cold start with no network shows the saved choices and still reports an unpaired device. Return the phone to its previous network state. On Android 17 or later check that denial preserves the settings and that permission can be restored via app settings. The system permission is separate from application trust. On Android TV verify focus, remote navigation, manual launch and wake on the device.

On a test phone enable the optional reminder, grant notification permission where required, reboot and unlock. Wait for the system to deliver the notification, then tap it and confirm the saved form opens. With notifications disabled, launch from the app list. See [the lab record](../docs/PROGRESS.md) for what has actually been observed. Unattended launch and playback remain pending.

## Data, routes and display behavior

There are no related database tables, server routes or API requests in this build. Saving preferences does not change content or web versions. Kiosk and TV are startup choices only. Playback volume is saved as a preference and never changes system volume. Management is a requested mode with no administrative access. The admin panel cannot manage an unpaired installation. Enrolled delivery, playback, login and approval depend on the trusted server and client protocol.

[Android network permissions](https://developer.android.com/privacy-and-security/local-network-permission) cover LAN access for API 37 targets. [Android TV entry points](https://developer.android.com/training/tv/get-started/create) describe launcher requirements. [APK signing](https://developer.android.com/tools/apksigner) requires alignment before signing.
