# Offline backup check

## Purpose

This portable owner utility checks two separately held encrypted files in a single session. It has no installation or signing mode. Follow the [independent procedure](../../docs/BUILD_AND_RELEASE.md#independent-backup-check) and the [test protocol](../../docs/TESTING.md#two-backup-wizard).

## Related files

- [Build_BackupCheck.bat](../../Build_BackupCheck.bat) runs [the builder](../build_backup_check.py). It reuses the [recovery identity check](../build_recovery.py), verifies the extra Windows DER pin and optional custody receipts and compiles the helper with constants. The Python process embeds the approved public identifiers, their sources and the helper hash. The archive only contains the one-file executable, instructions, licenses and inventory. The separately kept archive card is the external reference. The inventory alone cannot authenticate an executable.
- [wizard.py](wizard.py) presents five steps. [local.py](local.py) restricts discovery, checks runtime files and opens the anonymous pipes. A short-lived child retains the encrypted snapshots so the owner can change media. No password crosses the pipe. It accepts a role and a selected local path, discard, cancel or an explicit selection to check. A successful response requires the expected public fields, checks, completion marker and process exit.
- [Reader.cs](Reader.cs) opens local path components without traversing reparse points, validates size and type, and hashes and inspects the same bytes. It releases the source before requesting input. A native masked field writes to an unmanaged character buffer which is cleared on disposal. The child checks the certificate and the ephemeral CNG handle from the imported in-memory store. It compares only public RSA parameters. Both roles use the same buffer for that attempt. Cancellation, timeout or completion ends the child. No absolute claim is made about OS memory erasure.
- [report.py](report.py) projects fixed fields into paired local reports. For an unknown identity it omits observed certificate data, file size and digests. A file digest that exactly matches a previously approved reference can be recognized even when opening failed. A known certificate with different encrypted bytes fails the file comparison. No raw exceptions, filenames or user-supplied descriptions enter the reports. Each file is closed and atomically renamed without replacing previous results. Keep only a complete pair sharing the same session ID after a power failure.
- [Native tests](../../tests/BackupReaderLab.cs) and [fixture builds](../../tests/backup_check_fixtures.py) use disposable identities and remain outside the owner archive. The [existing recovery tool](../recovery/README.md) has a separate purpose, folder and archive card.

## Application boundaries

| Area | Effect |
| --- | --- |
| Related database tables | None |
| Related routes and API endpoints | None |
| Content version | Unchanged |
| Kiosk and TV mode | No changes |
| Admin panel | No new controls or account access |
