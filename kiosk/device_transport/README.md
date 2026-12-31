# Approved device transport

## Admission on grouped sites

An authenticated employee uses an already approved management client to compare the site and device proof. The review binds the purpose to the session. Display approval assigns Unassigned and management approval requires a fresh personal login. A companion uses its parent display proof. Revoking the companion preserves the display. Keep invitations, owner recovery and transfer review distinct.

The signed heartbeat negotiates the group feed model. A compatible client can request a personal display exit separately from management. Protect the device-specific recovery material at rest, never include it in diagnostics and rotate the challenge after a successful recovery. The server verifies credentials and current group policy for each online exit. See [device checks](../../docs/TESTING.md#group-feed-checks).

## Purpose and related files

On Windows the [embedded client](../windows_client/README.md#desktop-host) still goes through ManagementHost. The entry targets are the post list, post creation, training and Screens (optionally with one validated device ID). Every entry needs its own single-use URL and browser cookie. Closing the Qt editor stops the listener. A clean reopen on the same private workstation may reuse the in-memory upstream session subject to the normal device, credential and expiry checks.

[ManagementHost](management_host.py) serializes state-changing requests and cookie updates. Up to four static GETs use independent request locks and server nonces. A separate reader checks update status during slow asset loads. All readers use the same approved identity and signed transport. Static and status responses cannot replace the personal cookie. The launcher loopback has no path to forward arbitrary requests or to grant a public browser management access.

Connect one schema-2 installation to approved display clients on a separate HTTPS listener. The existing public Flask app and Waitress routes remain independent. [Server](server.py) calls [registration](../features/devices/README.md) and [synchronization](../features/devices/sync.py). The [Windows client](client.py) checks the selected site before calling the [cache](../display_cache/README.md). [Identity storage](identity.py) and the [wire contract](protocol.py) are shared by both Windows roles.

The site creates its own P-256 certificate authority. Its TLS leaf uses the fixed DNS subject alternative name `screenaxis.local`, independent of the actual TCP destination. No certificate goes into the system trust store. Each launch generates a fresh leaf key and seven-day certificate. The running server checks hourly and rotates them within one day of expiry. `server.renew(force=True)` rotates the leaf immediately. A different root requires new trust. Do not silently replace a lost or compromised site identity.

On the Windows server open **HTTPS key** to check the local expiry date. Enter the owner's credentials and choose **Replace key** for a planned rotation. [The panel](../windows_client/rotation.py) requests a new leaf key and certificate signed by the same site authority. Existing sessions and approved profiles remain usable. A failed issuance leaves the previous certificate in service until expiry. Check the system clock and free disk space before retrying. Changing the site authority itself requires a separate trust procedure. Run `python -B -m unittest tests.test_device_rotation` to check the keys presented over real TLS, management suspension, cache availability and reconnection.

Use a private directory per identity. `create=True` refuses to replace an existing identity. The normal open requires the saved file. Current-user [Windows DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) protects the private key and client profile or pairing secret, using a role and Windows machine binding as additional entropy. A portable copy on another machine must start with a new identity and approval. Do not open the former cache on failure. Cross-machine recovery needs a separate backup. The TLS adapter loads an encrypted temporary leaf key and removes the file. The CA private key stays out of PEM files.

## Related database tables and content version

The server checks `site_identity`, `users`, `user_roles`, `devices` and `pairing_requests`. Registration, renewal, address changes and cancellation do not change `content_version`. The heartbeat uses `settings`, authorized publications, tags, media, access rules and delivery receipts through `DeviceSync`. Transport never treats downloaded files as rendered content.

## Administration and setup

Construct `DeviceServer(app, sync, root, create=True)` with a managed installation, verified baseline pages and a private identity directory. Use `configure(name=..., username=..., password=...)` locally and then `start(host, port)`. The default is loopback on port 5443. Use a scoped lab interface for another computer. Stop the listener with `stop()`. A fresh site creates its owner. An established site requires the existing owner's credentials. `approve_local(client, username=..., password=..., name=..., language=...)` records a management device on the server computer and binds it to the loopback address. Local setup, approval and revocation are never remote registration routes.

For a display, create `DeviceClient(root, create=True)` once. Call `begin(host, port)` and show the six-character code and verification string. On the trusted server, call `pending(username=..., password=...)`, check the platform and compare the complete verification string with the physical device. A matching name is insufficient. Supply the verified string, chosen name, mode, language, volume and owner credentials to `approve(ticket_id, code, verification=..., ...)`. Reject a mismatch. Codes expire in five minutes and are single-use. The initiator can call `cancel()` before approval. Do not log the code, cancellation secret, private files or credentials.

`status()` returns `None` while pending and raises `TransportError("verification_required")` on initial approval. The administrator compares the verification string with the new display before approving. The Windows launcher calls `confirm(verification)` with its saved proof after authenticated status indicates approval. Only then can it use the approved profile. `pending` permits resuming that comparison after interruption. `relocate(host, port)` checks the same site, certificate and device before changing the saved address. Use one owning client per profile. Its bounded management readers are reserved for the read paths described above. `revoke(device_id, username=..., password=...)` disables the device. Restore access through a separate registration if needed.

## Related routes and API endpoints

Require TLS 1.2 or newer. Initial enrollment obtains a proposed CA from the TLS chain without sending application data. All HTTP requests validate the leaf and name against that CA. Enrollment still needs the out-of-band comparison. Display the first 24 lowercase hexadecimal characters of SHA-256 over the CA certificate DER followed by the device P-256 SubjectPublicKeyInfo DER. [Python TLS](https://docs.python.org/3/library/ssl.html) and [cryptography X.509](https://cryptography.io/en/latest/x509/tutorial/) provide certificate verification and issuance.

`GET /v1/identity` returns `server_id`, `name` and a single-use `nonce`. Each successful POST returns the next device-bound `X-Axis-Nonce`. The server consumes each challenge once, with a 90-second limit. On `401 invalid_nonce`, fetch a fresh identity, compare the pinned site and retry once. Use raw UTF-8 JSON with no duplicate fields, up to 8192 bytes. `X-Axis-Key` contains standard Base64 of the device public key DER. `X-Axis-Signature` contains Base64 of a [P-256 ECDSA](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ec/) SHA-256 DER signature over the ASCII prefix `screenaxis-v1\n<server_id>\n<action>\n<nonce>\n` followed by the exact body bytes. The device ID is derived from the verified key in the database.

| POST under /v1 | Request fields | Successful result |
| --- | --- | --- |
| `begin` | `platform` | `request_id`, `code`, `expires_at` in Unix seconds, `cancel_token` |
| `invitation` | `request_id`, `invitation` | Approved display profile, same format as `status` |
| `request-switch` | Destination `destination_id`, `name`, `request_id`, `verification` | `switch_id`, `expires_at` on the original site |
| `confirm-switch` | `switch_id` | `approved`, `destination_id`, `request_id`, `verification` |
| `cancel-switch` | `switch_id` | `cancelled` |
| `retire-switch` | `switch_id` | `retired` after withdrawing the old device and linked management access |
| `cancel` | `request_id`, `cancel_token` | `cancelled` |
| `status` | Empty object | `pending` or the assigned profile with device and server IDs, name, mode, language, volume and server version |
| `heartbeat` | `generation` or null, optional `report` | Manifest or `unchanged`, with `X-Axis-Version` and `X-Axis-Profile` |
| `fetch` | `generation`, `sha256`, `offset`, `length` | Exact range, HTTP 200, at most 1 MiB |
| `manage` | Signed binary request for the approved management app | Binary envelope containing the Flask status, selected headers and exact response bytes |

`X-Axis-Profile` carries the same device settings as `status` in Base64 of UTF-8 JSON. This lets a client update the name, volume, language or mode without a second poll. Changing mode requires a new display selection before showing the new mode.

## Approving a new display

Select the server on the new display. In an approved app the administrator opens **Publications → Screens → Connect a display**. Enter the screen code or take a photo using **Show QR code** on the display. Compare all six groups on both devices, assign a name, mode, language and volume, then approve. Confirm the match on the new display. Stop if anything differs.

The [management form](../features/admin/enrollment.py) at `/admin/screens/pair` requires a personal administrator session, its original management device and CSRF protection. Public browsers get 404. The [QR reader](../features/devices/pairing_qr.py) uses [ZXing-C++](https://pypi.org/project/zxing-cpp/) locally on the server for one JPEG, PNG or WebP of up to 12 MiB and 32 million pixels. Photos are used only for the current request. The exact text is `screenaxis-pair-v1:<server_id>:<request_id>:<XXX-XXX>:<verification>`. A mismatch in any field rejects the request. The QR contains no password, key or cancellation secret.

To issue an invitation choose **Invitation** on the Windows server. Sign in as owner, select a pending display, compare all verification groups and assign its settings. Issue a one-time code and share it only with the intended operator. Choose **Enter invitation** on that screen, confirm the match and enter the invitation. The [enrollment service](enrollment.py) accepts it only from the public key for that request. This flow grants playback only. A replacement invitation invalidates the previous one. An owner password change, server restart, cancellation or request closure invalidates the invitation.

The original request and invitation share a five-minute deadline and a persistent five-error limit. The service additionally rate-limits attempts and review lookups by source and device. An invitation is kept as a keyed digest in server memory. The management form uses a temporary review token tied to the administrator, device and launch session. After a lost approval reply check the status with the original keys before retrying. Never copy a code, review token or photo into a log.

On Windows run `python -B -m unittest tests.test_device_enrollment`. For the managed Chrome checks use `python -B -m tools.browser_checks --scenario management --case-arg pair`, then repeat with `--mobile`. The latter changes the viewport. Both use a generated JPEG and two disposable display profiles.

## Changing sites

The [transfer service](transfers.py) accepts switch actions only from the registered display on the original server. Keep its credentials separate from the new pairing profile. Ask the original owner to approve the exact destination request and verification string. Allow at most one open request per source device. Retrying the identical request returns its existing ID and deadline. The server keeps this approval in memory for up to five minutes. A different owner password, expiry, denial, server restart or device revocation invalidates it.

Confirm the transfer before and after preparing the new display. Verify all returned fields. A pending owner decision gives `403 switch_pending`. A declined or expired request gives `403 switch_closed`. The client must preserve its current selection until both sites approve and the new signed display is ready. Call `retire-switch` only after a durable selection change. Withdrawal on the original server requires a confirmed approval and the original display key. A lost retirement reply needs administrator review of the original site.

## Management app

On a remote display choose **Publications → Request access**. The [access panel](../windows_client/management.py) creates a separate protected management identity. On the trusted server open **Display requests → Publishing access** with owner credentials. Select the named device and compare all five words with the other screen. Confirm the match in the authenticated owner session. On Windows the remote client validates its pending words and parent binding, then opens personal sign-in. The same panel can decline a request or revoke only publishing access. The display keeps playing. Revoking the display also revokes its associated management device.

The [permission service](permissions.py) accepts `POST /v1/request-management` signed by a registered display, with a second key in `public_key` and its `proof`. The proof uses the standard signature format over `screenaxis-management-v1\n<server_id>\n<display_device_id>\n<Base64 management SPKI>`. The reply contains `request_id`, `words` and `expires_at`. Use `POST /v1/cancel-management` with that request ID and the display key to cancel. A request expires after five minutes, a word mismatch, cancellation or server restart. The server applies a per-source and per-display attempt limit. Reuse an existing pending request with the same keys after a connection loss.

The management key calls `status` to check for approval. Verify the returned `parent_device_id` against the display identity. An approved management key receives a separate `devices` record and a `management_parent.<id>` setting binding it to its display. Only the management key may invoke `manage`. The display's optional `management_allowed` status field indicates a linked approval and confers no additional permissions on the display key itself. Test this separation with `python -B -m unittest tests.test_device_permissions` and exercise the editor with `python -B -m tools.browser_checks --scenario management --case-arg companion --case-arg recovery`.

The [management host](management_host.py) runs on loopback only. Give `ManagementHost(client)` an approved management client. Open the single-use address returned by `start()` in an isolated Chrome profile for that device. The device-specific localhost hostname and saved port keep the editor's IndexedDB origin stable across launches. A port conflict must be resolved before reopening the same drafts. Never expose the entry URL or reuse a display profile. `stop()` closes the listener and discards the browser secret. A second launch can obtain a fresh `entry_url()`.

The app validates host, origin, fetch context and a private HttpOnly SameSite cookie at the loopback boundary. It retains the upstream Flask session cookie in memory. It never forwards the browser's cookie or stores a password. Request and response headers are allowlisted. The [server bridge](management.py) checks the signing device and its management flag before invoking the existing Flask routes with the verified device and random launch ID. [Account checks](../features/devices/management.py) independently bind personal login sessions to both IDs. Existing CSRF checks and editor receipts remain active.

`POST /v1/manage` uses `application/octet-stream`. Sign the complete body with the usual nonce and action. The first line is UTF-8 JSON metadata up to 8192 bytes, followed by LF and the exact HTTP payload. Requests include `session` (32 lowercase hex characters), `method`, `path`, `query` without the question mark, and `headers`. The 20 MiB upload cap also respects any lower site limit. Successful transport returns HTTP 200 with `status` and `headers` in the metadata and a response body up to 32 MiB. A failed transport returns the usual JSON error. Restore the original application status before returning to the editor. An interrupted mutation must be checked with the original operation ID.

Run `python -B -m unittest tests.test_device_management` and the isolated Chrome scenarios `python -B -m tools.browser_checks --scenario management` and `python -B -m tools.browser_checks --scenario management --case-arg recovery`. The first browser case exercises story media and both previews. The second covers offline draft recovery and a lost publication reply. Both use a disposable approved Windows management profile on schema 2 with the legacy public access mode.

## Kiosk and TV

Both use the same signed page verification and cache. Use `profile` on cold start before opening a matching kiosk or TV snapshot. Keep the last authorized playback if the network is down or the certificate is unknown. Refuse changes, management and downloads until trust is verified. For `403 revoked_device`, stop playback and revoke all caches for that profile. For `409 stale_generation` obtain a new manifest. Respect `429 Retry-After`.

Run [live HTTPS tests](../../tests/test_device_transport.py) with `python -B -m unittest tests.test_device_transport` on Windows with the pinned dependencies. They use ephemeral signing fixtures and a disposable installation. A simulated machine binding change does not establish a physical portable copy result.

## Discovery

[discovery.py](discovery.py) uses [python-zeroconf](https://python-zeroconf.readthedocs.io/en/latest/api.html) for optional DNS-SD on IPv4. Call `advertise(host, port, server_id, name)` on the selected interface after starting HTTPS. Close the returned object before stopping or changing the server. Instance and host names use the site ID. The service type is `_screenaxis._tcp.local.`. TXT fields carry the ID and a UTF-8 display name limited to 250 bytes. These fields are visible to nearby listeners. Do not include private details. The Windows site saves explicit permission for that site ID and endpoint. On restart it checks the saved choice before advertising. Discovery failure does not stop HTTPS or manual pairing.

Call `discover(timeout=5, interface=None)` off the UI thread, supplying the test interface when isolation matters. Results include name, server ID, address and port. Keep same-name results distinct and show their addresses. A result is an untrusted suggestion. Use verified HTTPS and the stored server ID and CA before changing an approved address. Manual entry remains available without multicast. Run `python -B -m unittest tests.test_device_discovery` for duplicate names, empty results, address changes and malformed fields.

## Encrypted site backup and recovery

[Backup](backup.py), [scheduling](schedule.py) and [recovery](recovery.py) support the separate schema-2 Windows lab installation. Build [the console utility](../../tools/site_recovery.py) alongside the display app with `python -B -m tools.build_display_lab <new-lab-name> --with-recovery`. Keep the matching signed runtime and the recovery utility from that build. Use a private terminal under the site owner's Windows account. Passwords are read interactively. Keep the backup passphrase separately from the archive and site. Loss of that passphrase prevents recovery.

Set `$site` to the existing `ScreenAxisData/site` directory and `$external` to an existing folder on another medium. From the recovery program's directory run the following commands as needed.

```powershell
.\ScreenAxisRecovery.exe --site $site create $external
.\ScreenAxisRecovery.exe --site $site schedule $external --hours 24
.\ScreenAxisRecovery.exe --site $site status
.\ScreenAxisRecovery.exe --site $site disable
```

The site checks for due work each minute while running. The schedule accepts intervals from one to 168 hours, checks the destination volume and directory identity and waits an hour after an error. A different logical volume alone cannot establish that the media are physically separate. Protect against loss of the original computer with removable or independent storage. The worker stores a DPAPI-protected derived key, schedule and destination locally. Disabling the schedule removes that record while retaining existing archives.

The archive holds a checked SQLite snapshot, media, pending draft assets, selected signed pages and the installation identity. It excludes browser profiles, login session keys, device private keys, logs and program binaries. The schedule and manual export both use [Argon2id](https://cryptography.io/en/latest/hazmat/primitives/key-derivation-functions/#argon2id) with 64 MiB, three iterations and four lanes. [AES-GCM](https://cryptography.io/en/latest/hazmat/primitives/symmetric-encryption/#cryptography.hazmat.primitives.ciphers.modes.GCM) uses fresh 96-bit nonces and full authentication tags. The identity has an additional encrypted envelope. A new copy becomes visible only after authentication and complete ZIP readback. The size limit is 32 GiB. Keep space for temporary verification files on the site.

### Transfer with the original Windows installation available

1. Stop the old server. Keep it stopped. Take a final backup, including any posts, account changes and signed pages added since the previous copy.
2. At the replacement machine, use `.\ScreenAxisRecovery.exe --site $newSite restore $archive`. Choose a destination that does not exist. Keep the fresh challenge visible.
3. On the original machine with the service stopped use `.\ScreenAxisRecovery.exe --site $site approve $challenge $newFile`. Enter the owner credentials. Return the resulting file to the replacement machine and supply its path at the prompt. Approval lasts five minutes. The original installation and keys must be trustworthy.
4. The tool authenticates the final approval, applies later device revocations, compares the data, rights and page selection, checks media references and disables prior local administration sessions before activating the directory. A stale copy requires a fresh backup. Old devices must reconnect to the restored site, whose TLS authority is retained. Set up local management again with the original site name and owner credentials. Do not start both copies.

### Lost or compromised original installation

Use `.\ScreenAxisRecovery.exe --site $newSite recover-isolated $archive` only for isolated recovery. Supply the passphrase and a fresh owner password. A new site ID and CA invalidate former device trust. The restored database revokes old devices, hides active posts, suspends staff roles, clears screen grants and selects restricted access. Review all records and permissions locally before republishing. Pair the required devices again. Both recovery modes leave existing directories untouched and discard old login sessions and pending pairings. Never substitute a stale backup for later writes.

From source use `python -B -m tools.site_recovery --resources <matching-resource-directory> --site <directory> <command>`. Run `python -B -m unittest tests.test_device_backup` with disposable data and lab keys.

## Signed application delivery

[Rollout](rollout.py) persists the reviewed manifest, signature and per-device progress under the private installation store. The authenticated heartbeat announces an active plan in `X-Axis-Software`. A display sends its app and applied page versions to `POST /v1/software`. A compatible offer contains the signed manifest, signature, operation ID and platform. `POST /v1/software-chunk` selects only the assigned device's own component. The transfer shares the [synchronization limits](../features/devices/README.md#display-synchronization). The device verifies the authorized signing key and exact bytes again. Ordinary HTTP browsers have no software route.

A site update starts client delivery only after the [trial](../windows_client/site_trial.py) confirms the server and selected pages. For a pages and client update without a server replacement, the plan records a pending page activation before switching. After interruption the HTTPS listener verifies the signed file and original selection, completes the switch once, checks the selected digest and releases delivery. An explicit operator pause remains in effect. A damaged staged file stops delivery.

Start with one available device on each platform. Require launch confirmation before assigning groups of up to three. Approval, loss of contact and a failed launch are separate outcomes. Pause the plan on failure. Review the problem on the [server](../windows_client/README.md#screen-updates). Retries resume at the client offset. After a successful launch the client retries its receipt until acknowledged. A closed operation can still acknowledge a matching late launch. The `settings` entry `software_pages.<device>` protects the minimum required page version, conservatively from approval until a subsequent confirmed launch or revocation. A corrupt page fallback cannot silently replace a required version. No application update increments the publication version. Run `python -B -m unittest tests.test_software_rollout tests.test_display_software` with Windows DPAPI.
