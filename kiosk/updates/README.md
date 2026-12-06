# Offline Windows updates

## Purpose

Install a complete, signed Kiosk Light Windows release from a local file. The launcher checks compatibility and creates a verified recovery point before preparing data for the next release.

## Related files

- `update_entry.py` and `tools/KioskUpdateEntry.spec` build the permanent GUI and CLI entry points.
- `storage.py` and `platform.py` manage the installation pointer, durable records, Windows file locks and local ACLs.
- `operations.py`, `backup.py`, `data.py`, and `migrations.py` own installation, snapshots and schema transitions.
- `package.py` and `signature.py` validate the signed manifest and payload. `health.py` probes the candidate through its own Waitress worker.
- `kiosk/launcher/update_panel.py` displays preflight results, accepts administrator credentials and hands over to the independent installer.
- `tools/build_update.py` and `tools/sign_update.ps1` build and sign release artifacts. See the [launcher guide](../../docs/LAUNCHER.md#offline-updates).

## Related database tables and versioning

The snapshot preserves all tables and sequences in `instance/kiosk.sqlite`, including `users`, `events`, `event_tags`, `tags`, `event_story_slides`, `event_story_audio`, `post_presentation`, `post_drafts`, `settings`, `appearance_themes` and `content_versions`. Diagnostic SQLite reports are backed up separately with the journal files. The SQLite schema version is `PRAGMA user_version`. The unversioned build is recognized by the exact SQLite schema fingerprint and verified program tree. The first operational schema is 1.

## Routes, APIs and content version

Authenticated admin pages poll `GET /admin/update/status`. The update ID binds the preparation state and the terminal result to the same operation. The editor acknowledges local backup through CSRF-protected `POST /admin/update/ack`. There is no public update-control endpoint. The updater uses a temporary authenticated loopback listener bound to a dynamic port, with the launcher worker's normal readiness challenge. It verifies `/api/version`, `/api/display`, public screens, protected-route behavior, the playback resource and referenced media. An update does not increment the installation content version. It resumes the saved server mode after choosing a program and data pair.

## Kiosk and TV

The kiosk, feed and TV continue to use their existing URLs. They lose the server connection during the stop and preparation window. Their usual reconnect behavior resumes after the verified server is available. The installation preserves published and original files, story clip bounds, offsets, looping, frame timing and current display settings.

## Administration

Use the Windows launcher's **Updates** tab with the current Kiosk administrator login. Authentication resolves the same administrator ID as the web and local account forms, including when Waitress is stopped. Existing schema-1 databases with only the original administrator work before the identity is recorded. An ambiguous database stops the operation. Reports are available from the tab with the server stopped. The report uses stage and reason codes. Sensitive data belongs to the access-controlled recovery directory, separate from the report.

## Transaction and migration contract

The stable entry uses `store/active.json` as the sole authority for the active program and data slot. The installation lock excludes other updates and entry-point launches. Path preflight projects existing data, the signed payload, local recovery and optional external recovery into their destination paths. The update worker repeats preflight immediately before publishing its intent. Windows policy is read-only. Extended paths are used only to diagnose whether an inaccessible ordinary path exists.

On a running server, preparation alerts open admin pages before switching the write gate. Once the gate closes, admitted requests can finish with the listener still responding. Later mutations receive HTTP 503 with an operation ID and `Retry-After`. The launcher closes its managed Chrome profile after local draft confirmation and write drain, then stops the worker. Preparation waits up to 12 seconds for recently seen editors, and the admission gate waits up to 20 seconds for writes. A failed local checkpoint, an expired wait or cancellation returns the server to normal operation. Managed processes hold runtime leases that must all exit before the installer obtains exclusive access. The old slot is left intact. The verifier uses consistent SQLite snapshots, then verifies database integrity, foreign keys, existing records and files.

Run each migration by its ordered schema transition inside the candidate on a private copy. Write its stable identifier before changing storage. Group SQLite DDL and data changes in the same transaction. Place any generated settings or media in the candidate directory, preserving readable originals and their IDs. If a candidate step fails or is interrupted, prepare a new slot again from the unchanged active pair. The current projection and file checks preserve existing columns and files byte-for-byte and permit additive changes. A future format that replaces existing representations needs a separately reviewed compatibility verifier before it can ship. The two schema-changing fixture steps are only enabled in isolated test builds.

The durable intent records the previous slot, candidate slot and whether the server was running. The stable entry can recover the selection from the pointer even if the candidate is unavailable. Before activation, a reboot selects the previous pair. A durable activation authorizes the checked candidate to receive writes. From that moment forward, subsequent boot and failure handling select the candidate even if its runtime later fails. Recover through a forward update using the latest active data. The installer preserves recovery directories for manual review.
