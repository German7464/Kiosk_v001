# Offline Windows updates

## Group feed transition

New ScreenSite databases start with isolated groups. Existing v1 sites keep their previous behavior until the local owner reviews the proposed copies at `/admin/screens/review`, verifies an encrypted backup and confirms the transition. The server rechecks the comparison and creates independent copies for displays previously sharing a feed. It clears old open-group flags, expires sessions and verifies the updated data before committing. The storage marker prevents old group servers from accepting a switched database. Display clients keep their heartbeat contract. A restricted site using individual recipients completes the earlier group review first. For an existing site, complete the previous browser restriction review first. [Review](../features/admin/feed_review.py) requires a local owner session. Assign one group per machine and person. Select zero, one or several placements for each old live item. Zero preserves a hidden record. Additional placements create separate copies. Check the proposed screen audience, cross-group copying, editing and browser approval. Existing rules remain active until confirmation.

[Activation](../features/devices/group_transition.py) rechecks the proposal, readiness of registered displays and a digest over content, users, devices and rights after a verified encrypted backup. It clears old grants and receipts, downgrades non-owner accounts to staff and verifies the group invariants in one transaction. Schema 2 retains its existing table structure. Page installation never initiates this operation. Existing rollback guards and signature checks still apply.

The feed marker is a capability requirement. Do not deploy older code against a switched database. A full multi-component rollback including older management clients and later writes still requires isolated upgrade qualification. Never restore an old snapshot over a newer working database. See [evidence](../../docs/PROGRESS.md#resume-here).

## Purpose

Install a complete, signed SCREEN AXIS Windows release from a local file. The launcher checks compatibility and creates a verified recovery point before preparing data for the next release. For the optional manual refresh of the permanent file icons and Windows version metadata, see the [operator guide](../../docs/PILOT_OPERATOR.md#5-refresh-the-starter-exes-on-an-existing-installation).

For the .14 signer see [offline backup verification](../../docs/BUILD_AND_RELEASE.md#offline-recovery-kit). The public modulus identifier is separate from site keys, the Android signer and the EXE publisher. Checking a PFX requires no signing operation and does not change installed trust.

## Related files

- `update_entry.py` and `tools/KioskUpdateEntry.spec` build the permanent GUI and CLI entry points.
- `storage.py` and `platform.py` manage the installation pointer, durable records, Windows file locks and local ACLs.
- `operations.py`, `backup.py`, `data.py`, and `migrations.py` own installation, snapshots and schema transitions.
- `package.py` and `signature.py` validate the signed manifest and payload. `health.py` probes the candidate through its own Waitress worker.
- `bundle.py` provides preflight for server packages and multi-component files. `tools/build_bundle.py` assembles signed component files and `tests/test_update_bundle.py` exercises the format with an ephemeral Windows key.
- `page_install.py` selects signed display controls without changing the server slot. `tests/test_page_bundle.py` covers activation, damaged files, credentials, concurrent reads, interruption and recovery.
- `kiosk/launcher/update_panel.py` displays preflight results, accepts administrator credentials and hands over to the independent installer.
- `tools/build_update.py` and `tools/sign_update.ps1` build and sign release artifacts. See the [launcher guide](../../docs/LAUNCHER.md#offline-updates).

## Related database tables and versioning

The snapshot preserves all tables and sequences in `instance/kiosk.sqlite`, including `users`, `events`, `event_tags`, `tags`, `event_story_slides`, `event_story_audio`, `post_presentation`, `post_drafts`, `settings`, `appearance_themes` and `content_versions`. Diagnostic SQLite reports are backed up separately with the journal files. The SQLite schema version is `PRAGMA user_version`. The unversioned build is recognized by the exact SQLite schema fingerprint and verified program tree. The first operational schema is 1.

Schema 1 accepts two exact fingerprints. The legacy layout remains valid for older releases and owner copies. The current layout adds `admin_sessions` for revocable web sign-in. Candidate validation rechecks the fingerprint after the runtime has initialized its tables.

## Routes, APIs and content version

Authenticated admin pages poll `GET /admin/update/status`. The update ID binds the preparation state and the terminal result to the same operation. The editor acknowledges local backup through CSRF-protected `POST /admin/update/ack`. There is no public update-control endpoint. The updater uses a temporary authenticated loopback listener bound to a dynamic port, with the launcher worker's normal readiness challenge. It verifies `/api/version`, `/api/display`, public screens, protected-route behavior, the playback resource and referenced media. An update does not increment the installation content version. It resumes the saved server mode after choosing a program and data pair.

## Kiosk and TV

The kiosk, feed and TV continue to use their existing URLs. They lose the server connection during the stop and preparation window. Their usual reconnect behavior resumes after the verified server is available. The installation preserves published and original files, story clip bounds, offsets, looping, frame timing and current display settings.

## Administration

Use the Windows launcher's **Updates** tab with the current Kiosk administrator login. Authentication resolves the same administrator ID as the web and local account forms, including when Waitress is stopped. Existing schema-1 databases with only the original administrator work before the identity is recorded. An ambiguous database stops the operation. Reports are available from the tab with the server stopped. The report uses stage and reason codes. Sensitive data belongs to the access-controlled recovery directory, separate from the report.

## Component preflight

Select a signed `.kiosk-update` in **Updates**. **Contents** (`Состав…`) shows component versions, minimum dependencies and required space on the installation volume. Format 1 retains its existing server installation path. The current managed installer also accepts a single format 2 server component containing its independently signed original-format server package. The worker compares the reviewed manifest, rechecks both signatures and verifies the installed page dependency before requesting a stop. A single compatible pages component can be applied without stopping. The managed launcher can inspect other combinations. A mixed file containing a server component cannot be applied there. Use the [site update panel](../windows_client/README.md#screen-updates) for ScreenAxis server, pages and client combinations. Earlier workers retain their original format limits.

The format 2 ZIP stores `manifest.json`, `manifest.sig` and any nonempty subset of `parts/server`, `parts/pages`, `parts/windows` and `parts/android`. Store the parts without outer compression for bounded random reads. The same embedded trust and signature verification cover the product, format, key ID and the version, minimum versions (`requires`), byte size and SHA-256 of each named part. This allows verification of an individual part with the signed manifest. The combined payload limit is 8 GiB. Versions use the existing numeric `X.Y.Z-light.N` ordering. Non-server parts require at least the development bridge `1.0.0-light.15`. Dependencies must be met by installed versions or by earlier components in the computed installation order. Reject missing dependencies, cycles, unsupported sources, stale versions, extra members and mismatches before any stop.

For the legacy managed launcher, the server part is a complete independently signed format 1 package. Preflight checks both signatures, the candidate identity, the old schema, paths and recovery space. The pages part is the ZIP built by `tools.build_pages`. Preflight verifies its web manifest, version, resource paths and bytes. Preflight checks client payloads against the signed sizes and hashes without executing or extracting them. Device-specific installation compatibility, signature checks by the operating system and launch receipts belong to the separate rollout. Disk estimates cover staging the parts, expanded pages and the server's existing recovery allowance when applicable. Client free space must be checked on the receiving device.

For a [ScreenAxis site](../windows_client/README.md#screen-updates), use `python -B -m tools.build_bundle site-server <clean-program-folder> <server.zip> --from 1.0.0-light.16` to prepare a newer server for that source. This variant stores the checked ScreenAxis program and a platform, source and schema contract. Supply its ZIP as the server part to the existing format 2 signer. The outer signature binds the exact archive bytes and version. The embedded trust must match the installed keys. Mixed page delivery uses an independently signed pages-only file as the pages part. For pages alone keep the original format 2 pages package. When the Web part requires the incoming server, the old site verifies its assets against the incoming server's independently signed baseline. Only version substitutions in the display documents and the validated controls stylesheet may differ. The new server must verify its live renderer again before committing and offering software. A pages-only file still has to match the installed renderer. Distribution needs only the finished signed file. Test with `python -B -m unittest tests.test_site_update`.

To prepare a component file, create a local JSON specification keyed by component name. Each value supplies a local `path`, `version` and a `requires` object mapping component names to minimum versions. Resolve relative paths from the command's working directory. Keep signing keys outside the installation. For lab use select an isolated test certificate and matching test trust.

```powershell
python -m tools.build_bundle manifest $specification $key $manifest
.\tools\sign_update.ps1 -Thumbprint $certificateThumbprint -Trust $trust -Manifest $manifest -Signature $signature
python -m tools.build_bundle pack $specification $manifest $signature $trust $output
python -B -m unittest tests.test_update_bundle tests.test_page_bundle tests.test_updates tests.test_update_maintenance
```

## Live display control updates

The development bridge accepts a pages-only format 2 package up to 40 MiB. The signed pages archive must match the installed templates, translations, images and scripts when rendered for its declared web version. The only replaceable resource in this bridge is `static/css/display_controls.css` (up to 256 KiB) with the `:root` readiness property `--display-controls-ready: 1`. The client checks the rendered result before switching. Changes to other resources need a compatible player.

Enter the existing local administrator credentials and select **Install**. Under the installation lock the launcher rechecks the account, reviewed selection, embedded trust, dependencies and every signed byte. It flushes and verifies the signed file under `store/pages` before atomically replacing `store/pages/current.json`. This small local record contains the current and previous file hashes and the highest accepted version. Interrupted preparation leaves the previous selection in place. New packages must advance the highest version, including after a rollback.

The launcher also keeps a checksummed `selection.json` in the same folder. It records the previous and pending selections before replacing the current pointer. Recovery accepts a completed switch or retains the previous choice, preserving the version high-water mark. The checksum detects damaged metadata. Embedded trust, compatibility checks and package signatures still authorize every selected payload. If neither existing record is usable, serve bundled controls and require recovery before accepting more changes. Loss of the entire pages directory cannot be distinguished from an installation with no page updates.

A combined Windows trial prepares its selected pages, wakes the local player and waits for the expected server and Web versions plus a receipt for the applied generation before acknowledging the new slot. A healthy server response or an older frame alone cannot commit the combined trial. A server-only trial does not require a local player.

The server validates a changed selection and each cold start against the running player. Invalid stored payloads fall back to the last verified selection or the built-in controls. Use **Restore pages** (`Вернуть страницы…`) with administrator credentials to reselect the previous pages deliberately. Refresh uses the existing version poll and changes `web_version` independently of `content_version`. Neither operation stops Waitress, migrates the active database, opens server maintenance, replaces the permanent launcher or rewrites posts or drafts.

## Transaction and migration contract

The stable entry uses `store/active.json` as the sole authority for the active program and data slot. The installation lock excludes other updates and entry-point launches. Path preflight projects existing data, the signed payload, local recovery and optional external recovery into their destination paths. The update worker repeats preflight and pumps the progress window before publishing its stop request. If Tk cannot open, the local update report is the status fallback. An optional copy that would need an interactive destination decision requires a working progress window. Windows policy is read-only. Extended paths are used only to diagnose whether an inaccessible ordinary path exists.

On a running server, preparation alerts open admin pages before switching the write gate. Once the gate closes, admitted requests can finish with the listener still responding. Later mutations receive HTTP 503 with an operation ID and `Retry-After`. The launcher closes its managed Chrome profile after local draft confirmation and write drain, then stops the worker. Preparation waits up to 12 seconds for recently seen editors, and the admission gate waits up to 20 seconds for writes. A failed local checkpoint, an expired wait or cancellation returns the server to normal operation. Managed processes hold runtime leases that must all exit before the installer obtains exclusive access. The old slot is left intact. The verifier uses consistent SQLite snapshots, then verifies database integrity, foreign keys, existing records and files.

Run each migration by its ordered schema transition inside the candidate on a private copy. Write its stable identifier before changing storage. Group SQLite DDL and data changes in the same transaction. Place any generated settings or media in the candidate directory, preserving readable originals and their IDs. If a candidate step fails or is interrupted, prepare a new slot again from the unchanged active pair. The current projection and file checks preserve existing columns and files byte-for-byte and permit additive changes. A future format that replaces existing representations needs a separately reviewed compatibility verifier before it can ship. The two schema-changing fixture steps are only enabled in isolated test builds.

The durable intent records the previous slot, candidate slot and whether the server was running. The stable entry can recover the selection from the pointer even if the candidate is unavailable. Before activation, a reboot selects the previous pair. Current update workers validate the candidate's HTTP service and graphical launcher before activation. A durable activation authorizes the checked candidate to receive writes. Subsequent boots select that pair. The [stable CLI repair](../../docs/LAUNCHER.md#repair-an-active-installation) validates an identical signed release or compatible newer package against the latest active data. Cleanup preserves the active pair and the most recent validated local recovery point. Older owner copies still follow the existing restore receipt and compatible-seed rules.

### Device storage and the schema-1 bridge

The .15 bridge keeps schema 1 and legacy routes. Build the next runtime with `tools.build_update build --device-schema` and name the bridge as its source. Do not select `--test-schema 2` for a device release. The v1 manifest authenticates the file `_internal/device-schema-v2` along with the runtime. Old fixture packages have no such marker. Preflight, the candidate worker, recovery and startup distinguish the layouts by the marker and exact SQLite fingerprints. An existing database never advances on ordinary startup. A new device starter creates the base and device tables in one transaction.

[device_schema.py](device_schema.py) adds the site identity, registration, permission, audience and receipt tables. The migration assigns no grants or audiences. See [registration](../features/devices/README.md) for the setup contract. [health.py](health.py) verifies the storage, media and story format internally. Its HTTP comparison separately checks the permitted projection. With no audience mapping and legacy access, it expects the prior active list and all tags. A mapping or `access_mode=targeted` limits the expected list to active shared records and their tags and display files. In `restricted` mode old management and preview routes must deny access. The probe never requests a private asset to prove its presence. These are installer checks, not authorization middleware.

### Prepare the verified .14 to .16 transition

This is a one-time managed upgrade before [ScreenAxis adoption](../windows_client/README.md#one-time-managed-transition). Keep [check 21](../../PLANS.md#f-update-a-site-and-recover-from-failure) open until the release-signed chain passes on the actual predecessor. Ordinary ScreenAxis updates use [format 2](#component-preflight) after adoption.

Run `python -B -X utf8 -m tools.prepare_bridge` on Windows in the [project environment](../../README.md#environment). Retain these exact inputs offline.

- `dist/screen-axis-14` holds the official Windows ZIP and signed .14 update for commit `b1694562338215c04d64066fb1a81f3998b39b0b`. The tool checks the original artifact hashes and verifies the signature and all .14 payload bytes against the approved public trust. The .14 update accepts .13 only. Never apply it to .14.
- `build/axis-bridge/c06b` holds the archived `runtime/Kiosk_v001` and `device-run/Kiosk_v001` program directories from `2204fc56496941bddb08a2107bce1187e9bd6b3b`. Both used CPython 3.14.5 and PyInstaller 6.22.3. The [.15 and .16 lab tests](../../docs/PROGRESS.md) verified these same runtime bytes. The workers receive trust from the permanent entry at launch. Their trees contain no trust file, lab starter, lab signatures or test database. Only the two program trees are read from this archive. A new checkout needs the preserved artifacts. Restore missing inputs from a verified archive. Never relabel current code or accept a regenerated inventory automatically.

The tool checks both complete canonical format 1 manifests against pinned hashes before staging. Each covers the public key ID, exact predecessor, build, schema, names, sizes and file hashes. It rejects the fixture schema and any additional file. Each run creates a separate `build/bridge-candidates/<id>` with `report.json` and one `<version>/program` and `<version>/manifest.json` per step. Only a successful exit and a verified report count. After interruption keep the partial directory out of use and start a fresh run. Recheck with `python -B -X utf8 -m tools.prepare_bridge --verify <id>`. The tool never opens a signing key, creates an update file or writes to an installation.

| From | To | Bundled Web | Program files | Unsigned manifest SHA-256 |
| --- | --- | --- | ---: | --- |
| .14 schema 1 | .15 schema 1 | .15 | 1,129 | `62bebe525375922f4bad66c3344ee82c135ec35a4b4a035ecd733573c51bc3bf` |
| .15 schema 1 | .16 device schema 2 | .15 | 1,130 | `8b58b2b6278e3fe1fcc5915576042e6da8a32701edd999951d30795dd442be8c` |

1. After separate authorization, verify the run again. Sign the .15 and then .16 canonical manifests with the .14 update signer as described below. Write each signature and public output to new paths **outside** the verified run. Compare the public parameters to the approved trust before packing. Never give the signing helper the checked-in trust file as an output. Pack each complete program with `tools.build_update pack`, its exact manifest and signature, and the original read-only public trust. Record the final package hashes. Any change to an EXE, including Authenticode, invalidates the pinned inventory and requires a separate review.
2. On isolated PC4 verify the actual .14 installation, its unchanged permanent entries and a protected recovery copy. Exercise [both server states and interruption](../../docs/TESTING.md#offline-update-checks). Apply .15 through the .14 worker and reopen the permanent entry. Verify schema 1, drafts, owner access, media and the .15 worker. Apply .16 through that worker. Verify the device marker and schema 2, the unchanged data projection and the permanent entry hashes after restart.
3. Before device enrollment stop managed .16 and use `adopt-managed` into an empty ScreenAxis .16 site with matching trust and a signed compatible baseline. Keep the source stopped and intact. Confirm the original owner, legacy access, content, drafts and renewed login. Check both retained Web selections for compatibility. Apply the format 2 .17 site server and Web .17 only after adoption. Web must exceed the highest retained version. Confirm the server restart, device reconnect and playback.
4. On interruption reopen the permanent entry and verify the selected pair and prior running state. After activation create a new post. Test [repair](../../docs/LAUNCHER.md#repair-an-active-installation) with current data, restore a verified copy to a separate empty destination and confirm later writes survive. After adoption use the site recovery path. Never write an old copy over a populated site or restart a stale source as the current site.

## Build and sign a release

Use the [environment recorded for the requested artifact](../../README.md#environment). These commands show the .14 release layout and its .13 source pair. Start from the exact published source commit when reproducing a release. Retain the verified published files independently. Create or export a release public trust file on the dedicated signing workstation. Private RSA keys stay in the Windows certificate store or signing hardware. With PowerShell 7, the signing helper can export the public components and sign the canonical manifest without exporting the private key.

```powershell
$key = .\tools\sign_update.ps1 -Thumbprint $releaseCertificateThumbprint -Trust $trust
$build = (git rev-parse HEAD).Trim()
python -m tools.build_update build --version 1.0.0-light.14 --build-id $build --runtime-out build/release-reproduction/runtime --work build/release-reproduction/work --installation dist/release-reproduction/Kiosk_v001 --trust $trust
python -m tools.build_update manifest build/release-reproduction/runtime/Kiosk_v001 $key build/release-reproduction/manifest.json --from 1.0.0-light.13:1
.\tools\sign_update.ps1 -Thumbprint $releaseCertificateThumbprint -Trust $trust -Manifest build/release-reproduction/manifest.json -Signature build/release-reproduction/manifest.sig
python -m tools.build_update pack build/release-reproduction/runtime/Kiosk_v001 build/release-reproduction/manifest.json build/release-reproduction/manifest.sig $trust dist/release-reproduction/SCREEN-AXIS-1.0.0-light.14.kiosk-update
```

Repeat `--from version:schema` for every independently verified source release. Use `--test-schema` only with isolated data and separate test signing keys. The signed canonical manifest binds the product, Windows x64 platform, release, Git build ID, source pairs, target schema and every payload file's size and SHA-256. Windows CNG verifies RSA PKCS#1 with SHA-256. Both permanent entry executables embed the chosen public trust file and pass it to their managed runtime. The adjacent JSON is a public copy for release tools. Changing it cannot change the runtime trust decision. [Microsoft CNG signature verification](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcryptverifysignature)

Rotate the public trust store through a separately verified installation maintenance action. Build new permanent entries with a dual-key trust file obtained on the signing workstation. Verify both public fingerprints through the release channel, and replace the two permanent entries and the companion public JSON while the launcher and updater are closed. Pilot a package signed by the new key before retiring the previous key. Use the same verified procedure to remove a revoked key. Runtime update payloads cannot alter permanent entry points.

The production public trust file is `tools/release-trust.json`. To back up an exportable release key, use the Windows certificate export wizard, choose PFX with AES-256/SHA-256 and enter a dedicated password in Windows. Keep the PFX in the approved private location outside source control, packages and installations. A local recovery test can open the PFX with `EphemeralKeySet`, sign a fresh challenge and verify with the permanent launcher's embedded key:

```powershell
.\Kiosk_v001_cli.exe --verify-release-proof $key $challengeFile $signatureFile
```

The challenge is the ASCII prefix `KioskLight-PFX-Proof` followed by 32 cryptographically random bytes. The signature is raw RSA PKCS#1 with SHA-256. For a cross-machine test, open the PFX on the trusted destination computer and return only the challenge signature. [Microsoft certificate backup and import](https://learn.microsoft.com/en-us/windows-server/identity/ad-cs/inspect-certificates-manage-certificate-stores)
