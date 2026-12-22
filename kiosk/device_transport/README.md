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
| `heartbeat` | `generation` or null, optional `report` | Manifest or `unchanged`, with `X-Axis-Version` |
| `fetch` | `generation`, `sha256`, `offset`, `length` | Exact range, HTTP 200, at most 1 MiB |

## Kiosk and TV

Both use the same signed page verification and cache. Use `profile` on cold start before opening a matching kiosk or TV snapshot. Keep the last authorized playback if the network is down or the certificate is unknown. Refuse changes, management and downloads until trust is verified. For `403 revoked_device`, stop playback and revoke all caches for that profile. For `409 stale_generation` obtain a new manifest. Respect `429 Retry-After`.

Run [live HTTPS tests](../../tests/test_device_transport.py) with `python -B -m unittest tests.test_device_transport` on Windows with the pinned dependencies. They use ephemeral signing fixtures and a disposable installation. A simulated machine binding change does not establish a physical portable copy result.

## Discovery

[discovery.py](discovery.py) uses [python-zeroconf](https://python-zeroconf.readthedocs.io/en/latest/api.html) for optional DNS-SD on IPv4. Call `advertise(host, port, server_id, name)` on the selected interface after starting HTTPS. Close the returned object before stopping or changing the server. Instance and host names use the site ID. The service type is `_screenaxis._tcp.local.`. TXT fields carry the ID and a UTF-8 display name limited to 250 bytes. These fields are visible to nearby listeners. Do not include private details.

Call `discover(timeout=5, interface=None)` off the UI thread, supplying the test interface when isolation matters. Results include name, server ID, address and port. Keep same-name results distinct and show their addresses. A result is an untrusted suggestion. Use verified HTTPS and the stored server ID and CA before changing an approved address. Manual entry remains available without multicast. Run `python -B -m unittest tests.test_device_discovery` for duplicate names, empty results, address changes and malformed fields.
