# MVP progress

- Branch `MVP` has the device-access worktree based on `9dda979396f2d05c548e1427e534d28ff116918e`. Local recovery ref `recovery/mvp-device-access-20261201` points to that base.
- The previous [MVP feed candidate and recovery evidence](C:/Users/-/KioskDevelopment/mvp-feed-20261201/evidence/README.md), specification, and stage ledger remain intact.
- Enrolled Windows and Android clients exchange the native credential for an expiring WebView voucher. The account flow provides QR and ten digits, explicit one-use consent, remember, forget and revocation.
- Maintenance source checks and the signed-feed regression passed. The [evidence index](C:/Users/-/KioskDevelopment/mvp-device-access-20261201/evidence/README.md) includes the TLS loopback journey using simulated phone and target HTTP clients and the Windows package hashes.
- The universal Android APK uses one phone/TV binary. A clean Leanback launch passed on the Android 17 emulator using the exact artifact. [Android build evidence](C:/Users/-/KioskDevelopment/mvp-device-access-20261201/evidence/android/current-android.json).
- The standalone J-PAKE candidate confirmed a correct code and rejected a wrong code between .NET Framework and an Android 17 emulator. Application integration and physical TV qualification remain open.
- First trust still uses independently verified bootstrap import. Smartphone-delivered trust, the combined Login/KIOSK/TV decision and live IP-change qualification remain open.
- [Runtime and upgrade steps](MVP_DEVICE_ACCESS.md). Retained installations were preserved. Physical Xiaomi TV and Windows 10 touch checks remain open.
- Next: integrate the mutually confirmed PAKE handoff and group-authorized mode choice, then exercise the complete flow on the named devices. Reliable context telemetry is unavailable.
