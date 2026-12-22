# Approved device transport

## Purpose and related files

Connect one schema-2 installation to approved display clients on a separate HTTPS listener. The existing public Flask app and Waitress routes remain independent. [Server](server.py) calls [registration](../features/devices/README.md) and [synchronization](../features/devices/sync.py). The [Windows client](client.py) checks the selected site before calling the [cache](../display_cache/README.md). [Identity storage](identity.py) and the [wire contract](protocol.py) are shared by both Windows roles.

The site creates its own P-256 certificate authority. Its TLS leaf uses the fixed DNS subject alternative name `screenaxis.local`, independent of the actual TCP destination. No certificate goes into the system trust store. Each launch generates a fresh leaf key and seven-day certificate. The running server checks hourly and rotates them within one day of expiry. `server.renew(force=True)` rotates the leaf immediately. A different root requires new trust. Do not silently replace a lost or compromised site identity.

Use a private directory per identity. `create=True` refuses to replace an existing identity. The normal open requires the saved file. Current-user [Windows DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) protects the private key and client profile or pairing secret, using a role and Windows machine binding as additional entropy. A portable copy on another machine must start with a new identity and approval. Do not open the former cache on failure. Cross-machine recovery needs a separate backup. The TLS adapter loads an encrypted temporary leaf key and removes the file. The CA private key stays out of PEM files.

## Related database tables and content version

The server checks `site_identity`, `users`, `user_roles`, `devices` and `pairing_requests`. Registration, renewal, address changes and cancellation do not change `content_version`. The heartbeat uses `settings`, authorized publications, tags, media, access rules and delivery receipts through `DeviceSync`. Transport never treats downloaded files as rendered content.

## Administration and setup

Construct `DeviceServer(app, sync, root, create=True)` with a managed installation, verified baseline pages and a private identity directory. Use `configure(name=..., username=..., password=...)` locally and then `start(host, port)`. The default is loopback on port 5443. Use a scoped lab interface for another computer. Stop the listener with `stop()`. A fresh site creates its owner. An established site requires the existing owner's credentials. `approve_local(client, username=..., password=..., name=..., language=...)` records a management device on the server computer and binds it to the loopback address. Local setup, approval and revocation are never remote registration routes.

For a display, create `DeviceClient(root, create=True)` once. Call `begin(host, port)` and show the six-character code and verification string. On the trusted server, call `pending(username=..., password=...)`, check the platform and compare the complete verification string with the physical device. A matching name is insufficient. Supply the verified string, chosen name, mode, language, volume and owner credentials to `approve(ticket_id, code, verification=..., ...)`. Reject a mismatch. Codes expire in five minutes and are single-use. The initiator can call `cancel()` before approval. Do not log the code, cancellation secret, private files or credentials.

`status()` returns `None` while pending and raises `TransportError("verification_required")` on initial approval. After comparing the verification string with the trusted server, an explicit action on the client calls `confirm(verification)`. Only then can it use the approved profile. `pending` permits resuming that comparison after interruption. `relocate(host, port)` checks the same site, certificate and device before changing the saved address. Use one client instance per profile and serialize its calls. `revoke(device_id, username=..., password=...)` disables the device. Restore access through a separate registration if needed.

## Related routes and API endpoints

Require TLS 1.2 or newer. Initial enrollment obtains a proposed CA from the TLS chain without sending application data. All HTTP requests validate the leaf and name against that CA. Enrollment still needs the out-of-band comparison. Display the first 24 lowercase hexadecimal characters of SHA-256 over the CA certificate DER followed by the device P-256 SubjectPublicKeyInfo DER. [Python TLS](https://docs.python.org/3/library/ssl.html) and [cryptography X.509](https://cryptography.io/en/latest/x509/tutorial/) provide certificate verification and issuance.

`GET /v1/identity` returns `server_id`, `name` and a single-use `nonce`. Each successful POST returns the next device-bound `X-Axis-Nonce`. The server consumes each challenge once, with a 90-second limit. On `401 invalid_nonce`, fetch a fresh identity, compare the pinned site and retry once. Use raw UTF-8 JSON with no duplicate fields, up to 8192 bytes. `X-Axis-Key` contains standard Base64 of the device public key DER. `X-Axis-Signature` contains Base64 of a [P-256 ECDSA](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ec/) SHA-256 DER signature over the ASCII prefix `screenaxis-v1\n<server_id>\n<action>\n<nonce>\n` followed by the exact body bytes. The device ID is derived from the verified key in the database.

| POST under /v1 | Request fields | Successful result |
| --- | --- | --- |
| `begin` | `platform` | `request_id`, `code`, `expires_at` in Unix seconds, `cancel_token` |
| `cancel` | `request_id`, `cancel_token` | `cancelled` |
| `status` | Empty object | `pending` or the assigned profile with device and server IDs, name, mode, language, volume and server version |
| `heartbeat` | `generation` or null, optional `report` | Manifest or `unchanged`, with `X-Axis-Version` and `X-Axis-Profile` |
| `fetch` | `generation`, `sha256`, `offset`, `length` | Exact range, HTTP 200, at most 1 MiB |
| `manage` | Signed binary request for the approved management app | Binary envelope containing the Flask status, selected headers and exact response bytes |

`X-Axis-Profile` carries the same device settings as `status` in Base64 of UTF-8 JSON. This lets a client update the name, volume, language or mode without a second poll. Changing mode requires a new display selection before showing the new mode.

## Management app

On a remote display choose **Publications → Request access**. The [access panel](../windows_client/management.py) creates a separate protected management identity. On the trusted server open **Display requests → Publishing access** with owner credentials. Select the named device and compare all five words with the other screen. Confirm the match and enter the owner password to grant access. The remote user confirms the comparison, then signs in with a personal account. The same panel can decline a request or revoke only publishing access. The display keeps playing. Revoking the display also revokes its associated management device.

The [permission service](permissions.py) accepts `POST /v1/request-management` signed by a registered display, with a second key in `public_key` and its `proof`. The proof uses the standard signature format over `screenaxis-management-v1\n<server_id>\n<display_device_id>\n<Base64 management SPKI>`. The reply contains `request_id`, `words` and `expires_at`. Use `POST /v1/cancel-management` with that request ID and the display key to cancel. A request expires after five minutes, a word mismatch, cancellation or server restart. The server applies a per-source and per-display attempt limit. Reuse an existing pending request with the same keys after a connection loss.

The management key calls `status` to check for approval. Verify the returned `parent_device_id` against the display identity. An approved management key receives a separate `devices` record and a `management_parent.<id>` setting binding it to its display. Only the management key may invoke `manage`. The display's optional `management_allowed` status field indicates a linked approval and confers no additional permissions on the display key itself. Test this separation with `python -B -m unittest tests.test_device_permissions` and exercise the editor with `python -B -m tools.browser_checks --scenario management --case-arg companion --case-arg recovery`.

The [management host](management_host.py) runs on loopback only. Give `ManagementHost(client)` an approved management client. Open the single-use address returned by `start()` in an isolated Chrome profile for that device. The device-specific localhost hostname and saved port keep the editor's IndexedDB origin stable across launches. A port conflict must be resolved before reopening the same drafts. Never expose the entry URL or reuse a display profile. `stop()` closes the listener and drops its session. A second launch can obtain a fresh `entry_url()`.

The app validates host, origin, fetch context and a private HttpOnly SameSite cookie at the loopback boundary. It retains the upstream Flask session cookie in memory. It never forwards the browser's cookie or stores a password. Request and response headers are allowlisted. The [server bridge](management.py) checks the signing device and its management flag before invoking the existing Flask routes with the verified device and random launch ID. [Account checks](../features/devices/management.py) independently bind personal login sessions to both IDs. Existing CSRF checks and editor receipts remain active.

`POST /v1/manage` uses `application/octet-stream`. Sign the complete body with the usual nonce and action. The first line is UTF-8 JSON metadata up to 8192 bytes, followed by LF and the exact HTTP payload. Requests include `session` (32 lowercase hex characters), `method`, `path`, `query` without the question mark, and `headers`. The 20 MiB upload cap also respects any lower site limit. Successful transport returns HTTP 200 with `status` and `headers` in the metadata and a response body up to 32 MiB. A failed transport returns the usual JSON error. Restore the original application status before returning to the editor. An interrupted mutation must be checked with the original operation ID.

Run `python -B -m unittest tests.test_device_management` and the isolated Chrome scenarios `python -B -m tools.browser_checks --scenario management` and `python -B -m tools.browser_checks --scenario management --case-arg recovery`. The first browser case exercises story media and both previews. The second covers offline draft recovery and a lost publication reply. Both use a disposable approved Windows management profile on schema 2 with the legacy public access mode.

## Kiosk and TV

Both use the same signed page verification and cache. Use `profile` on cold start before opening a matching kiosk or TV snapshot. Keep the last authorized playback if the network is down or the certificate is unknown. Refuse changes, management and downloads until trust is verified. For `403 revoked_device`, stop playback and revoke all caches for that profile. For `409 stale_generation` obtain a new manifest. Respect `429 Retry-After`.

Run [live HTTPS tests](../../tests/test_device_transport.py) with `python -B -m unittest tests.test_device_transport` on Windows with the pinned dependencies. They use ephemeral signing fixtures and a disposable installation. A simulated machine binding change does not establish a physical portable copy result.

## Discovery

[discovery.py](discovery.py) uses [python-zeroconf](https://python-zeroconf.readthedocs.io/en/latest/api.html) for optional DNS-SD on IPv4. Call `advertise(host, port, server_id, name)` on the selected interface after starting HTTPS. Close the returned object before stopping or changing the server. Instance and host names use the site ID. The service type is `_screenaxis._tcp.local.`. TXT fields carry the ID and a UTF-8 display name limited to 250 bytes. These fields are visible to nearby listeners. Do not include private details.

Call `discover(timeout=5, interface=None)` off the UI thread, supplying the test interface when isolation matters. Results include name, server ID, address and port. Keep same-name results distinct and show their addresses. A result is an untrusted suggestion. Use verified HTTPS and the stored server ID and CA before changing an approved address. Manual entry remains available without multicast. Run `python -B -m unittest tests.test_device_discovery` for duplicate names, empty results, address changes and malformed fields.
