# Offline key recovery

## Purpose

Check a separately held encrypted copy on an isolated Windows computer. Only a separate, confirmed recovery writes a permanent destination. See [the owner procedure and limits](../../docs/BUILD_AND_RELEASE.md#offline-recovery-kit).

## Related files

- [Build_Recovery.bat](../../Build_Recovery.bat) and [the builder](../build_recovery.py) compile only the listed C# sources using Windows .NET Framework. The builder reads the public Android receipt and existing [policy](../build_policy.py). Generated constants bind the public identity file and the Russian [quick start](start.ru.txt) to the EXE.
- [Kit.cs](Kit.cs) checks the exact file list and hashes. An independently stored archive digest is essential before executing any code. The running EXE cannot authenticate its own origin.
- [Recovery.cs](Recovery.cs) provides a local file picker, masked input and explicit confirmation. [Backup.cs](Backup.cs) uses Windows PKCS12 verification and an ephemeral CNG key. It checks public RSA parameters without signing. The Android alias is the friendly name from the single PKCS12 identity. The Windows route uses the SHA-256 of the public RSA modulus, independently of the certificate thumbprint.
- [AndroidStore.cs](AndroidStore.cs) stages encrypted bytes with the same restricted ACLs and marker format as [the original tool](../android_key.py). It refuses existing destinations and abandoned stages. The final same-volume directory move publishes the checked files together.
- [RecoveryLab.cs](../../tests/RecoveryLab.cs) builds a separate harness with disposable pins and no production privileges. [Regression tests](../../tests/test_recovery_kit.py) include a JDK-generated identity and a second read using the project custody procedure.

## Application boundaries

| Area | Effect |
| --- | --- |
| Related database tables | None. The tool does not open a site. |
| Related routes and API endpoints | None. No service, browser or network connection is required. |
| Content version | Unchanged. No publication or update is produced. |
| Kiosk and TV mode | No display UI or playback changes. |
| Admin panel | No new controls. This is a separate owner utility for Windows. |
