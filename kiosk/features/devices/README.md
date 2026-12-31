# Device registration

## Group feeds

For a fresh site or a confirmed transition, [feeds.py](feeds.py) defines membership, permissions and immutable edition identifiers. [preferences.py](preferences.py) applies group defaults to inheriting displays. Each registered TV or kiosk has one device_group_members row. Each person has one work group. The permanent group with id 0 is Unassigned. The settings namespace axis stores the model, work and placement keys, role extensions, visibility, editions and policy revision. Existing user_roles, post_access, events and media storage stay in use. The recipient tables below describe the legacy path.

The content panel uses `group-feeds-v2` for storage and retains the existing device heartbeat format. Playback, ordering, editing and employee exit are scoped to one group. The public browser still requires explicit approval for each version. The settings keys `axis.symbol.<group>` and `axis.detached.<post>` hold group icons and catalog-only status. See [panel actions](../admin/README.md#content-and-tools-panel).

On pre-transition v1 sites, all open groups share one ordered list. Closed groups include only their own published entries. Deduplicate equal editions only during playback. Hidden drafts, frozen browser versions and management devices are excluded. TV and kiosk share membership. Moving a person changes edit and exit rights. Moving a screen invalidates its feed without moving content. Opening or closing groups increments content version and invalidates outstanding policy selections. Closing a group revokes browser approvals.

[Group delivery](group_delivery.py) derives totals from current registration and the expected feed signature. Include offline screens and count an application only against the matching current generation. A previous receipt cannot confirm a changed feed. [Display exit](display_exit.py) checks personal credentials and current group access independently of management. Administrators may exit any display. Staff must be in the same group. Only the earlier v1 model also accepts two open groups. Keep the existing per-kiosk emergency code and a per-device owner challenge available separately. See [checks](../../../docs/TESTING.md#group-feed-checks).

## Delivery confirmation

This section documents the pre-transition assignment path. Group sites use the [current rules](#group-feeds) above.

After registration, [recipient selection](recipients.py) lists active published posts eligible for the new screen's TV or kiosk mode. An administrator can add the screen to a selection from [Screens](../admin/README.md#management-session-and-screen-assignment). Each accepted revision preserves authorship, existing recipients and public visibility. The transaction advances the content version once for the selection. Stale, empty or duplicate selections fail together. A subsequent application receipt still belongs to the exact authorized revision.

The approved management route `GET /admin/screens?event=<post>&delivery=<revision>` reads counts for a single active publication. The read uses the same session, device, ownership, assignment and screen-mode checks as the report. It returns only version, selected and applied counts, with no caching or extension of idle sign-in. A revision mismatch returns 409. This is a read of existing `delivery_receipts`. It changes neither content versions nor the kiosk or TV payload. See the [editor](../admin/README.md) for retry behavior.

## Windows approval session

The Windows launcher can obtain the current pending requests and an in-memory approval callback from `review_pending` after authenticating the owner. Each decision rechecks the owner credential stamp, authorization, reviewed request, displayed proof and pairing code in the original registration transaction. A launcher owner session requires an active record in `admin_sessions` and an approved local management identity. A standalone password-based callback retains its two-minute limit. One successful approval consumes the grant. Closing the form discards it. New requests require another review. There is no new external endpoint or password store.

On the shared management pages, the Android WebView adapter submits ordinary device and pairing forms. The browser submission guard runs after the adapter and respects cancelled submissions. Only one handler owns the busy state. A failed request must permit retry without retaining a visible password. Run `node tests/test_admin_devices.js` and `node tests/test_password_fields.js` when changing the forms or submission adapter.

## Purpose

Set up the local site identity, authorize local management and approve display devices on verified schema 2. The schema-1 server keeps its existing access rules. [Device transport](../../device_transport/README.md) provides the separate HTTPS service, key storage and device authentication.

## Related files

- [registration.py](registration.py) checks the owner, issues pairing requests, records approval and revokes devices.
- [Device schema](../../updates/device_schema.py) defines the reviewed structure. [Credentials](../../core/credentials.py) resolves the local owner and checks existing passwords.
- [Registration tests](../../../tests/test_device_registration.py) and [migration tests](../../../tests/test_device_schema.py) use disposable databases. Run `python -B -m unittest tests.test_device_registration tests.test_device_schema`.

## Related database tables

`site_identity` holds one server ID, name and public key. `users`, `settings` and `user_roles` identify the existing owner. `pairing_requests` stores the requesting public key, platform, keyed code digest, request lifetime, attempt count and terminal result. `devices` records the approval, mode, language, volume and revocation. Registration creates no publication rights or group memberships.

## Related routes and API endpoints

The public Flask app exposes no pairing endpoints. See the [HTTPS API](../../device_transport/README.md#related-routes-and-api-endpoints). Use one `Registration` instance per installation and a separate SQLite connection per request. Set `row_factory = sqlite3.Row`, enable foreign keys and finish any earlier transaction before calling the service. It verifies the schema fingerprint and owns the transaction for each change.

Supply a stable, private, per-installation pairing key of at least 32 random bytes, kept separately from the database. Losing it invalidates pending codes and cancellation tokens. Never log or retain the supplied owner password, plaintext pairing code or cancellation token. The transport must authenticate the server, verify possession of each submitted device key and supply the trusted request source. Restrict `configure` and `approve_local` to the local setup interface. Key bytes in this module are opaque. Their format, cryptographic verification and safe storage belong to the trusted caller.

## Content version

Setup, requests, approval and revocation leave `content_version` unchanged. The synchronization service must recheck device status independently of content changes and stop serving revoked devices.

## Kiosk and TV

The client passes the selected server ID, platform and verified public key to `begin`. A mismatched server or previously registered key is rejected. Show the returned code in the form `XXX-XXX` and keep the cancellation token private to the initiating client. The code expires at 300 seconds. A caller can cancel an open request with its ID and cancellation token. The device retains its assigned kiosk or TV mode, language and volume in its registration record. Both display modes start without management access.

Each public key can receive at most five requests in five minutes, even across a service restart. The in-memory limiter also caps attempts at five per source and key and thirty per source in five minutes. Five incorrect code entries lock that request persistently. Only an unexpired pending request can be approved. The approval and request closure commit together.

## Administration

The [display approval paths](../../device_transport/README.md#approving-a-new-display) use the same request, expiry, display settings and registration transaction for local codes, owner-issued invitations and the signed management channel. These operations never create a management role.

On a clean site, `configure` creates the first owner using the existing username and password rules. On an established site it checks the current owner's credentials and verifies the same account again under the write lock. Repeating the same setup is safe. Changing the server key through setup is rejected. Use `approve_local` for the local Windows management device without requiring a previously paired screen.

The owner reviews the requested platform and public key fingerprint from `pending`, selects that request and confirms its code, name, mode, language and volume with `approve`. The client cannot request management through this operation. `revoke` records the withdrawal and disables management. An existing revoked key cannot be approved again. The owner operations are for explicit actions and share a bounded credential check budget. Avoid polling them with a password.

Separate [management approval](../../device_transport/permissions.py) binds an additional management key to an existing display through `settings.management_parent.<management ID>`. Access requires both devices to remain approved. Revoking a display from registration or the Screens panel revokes its associated management device in the same transaction. Withdrawing the management key alone leaves playback available. Standalone local management does not need a parent.

## Protected kiosk exit

The [owner's Screens panel](../admin/README.md#personal-access-and-screen-selection) issues a one-time code to authorize a protected exit on a selected kiosk. Windows keeps the active kiosk protected while waiting for a code. [Exit code handling](exit_code.py) uses 16 random decimal digits with leading zeros preserved. Only a random identifier, verifier, seven-day expiry and last known delivery state go to `settings` under `kiosk_exit.<device ID>`. Use [PBKDF2-HMAC-SHA256](https://docs.python.org/3/library/hashlib.html#hashlib.pbkdf2_hmac) with the ASCII identifier as salt, [600,000 iterations](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#pbkdf2) and 32 output bytes. The one-time value and the administrator password never enter display data or client storage.

The approved kiosk receives a Base64-encoded JSON object in `X-Axis-Kiosk-Exit` on a successful HTTPS heartbeat. It carries `id`, `expires`, `verifier` and `used`. A subsequent signed heartbeat can include `exit_code` containing the identifier and used flag. Ignore stale receipts. This traffic is independent of content changes and playback counts. TV and public browsers receive no exit code.

The [Windows client](../../device_transport/exit_access.py) protects its local verifier and attempt counter with DPAPI. Three failures start a persistent delay. The successful action must spend the code durably before releasing the screen. A repeated delivery does not reset attempts or reactivate a used code. The app cannot change the exit policy of an unreachable kiosk until the device reconnects. Verify with `python -B -m unittest tests.test_exit_access tests.test_recipients`.

## Display synchronization

In the isolated restricted mode, [management.py](management.py) binds personal sessions to a verified app session. [recipients.py](recipients.py) resolves `device_groups`, `device_group_members` and `device_grants` and enforces the final delivery list. See the [editor and Screens panel](../admin/README.md#personal-access-and-screen-selection) for personal access, publication, delivery totals and administrative controls. An explicit retry advances the device generation on the next heartbeat, preserving the content version and allowing cached objects to be reused.

[sync.py](sync.py) projects settings, appearance, the current posts, tags and authorized media into the [cache contract](../../display_cache/README.md). [Tests](../../../tests/test_device_sync.py) call the service in a Flask application context. Never take a device ID directly from unverified client input.

Construct `DeviceSync(installation, bundled_pages)` with a signed baseline pages-only package matching the running resources. `heartbeat(device_id, generation)` returns the complete authorized manifest or a short unchanged response. A generation in `settings` is separate from the publication version. The service uses current `devices`, `post_access` and `post_recipients` records to narrow the legacy projection when an access map or a restricted mode is present. An optional validated report goes to [receipts.py](receipts.py). It updates the device status in `settings`. Only a matching applied generation with all bytes complete and no error can write `delivery_receipts` for current recipients. Legacy views never count. The first receipt is retained. The screen list treats a report at least 120 seconds old as offline.

`fetch(device_id, generation, sha256, offset, length)` reads only a granted resource under the current selection. Each call checks revocation, generation, resource identity and bounds. Defaults allow four concurrent operations, an aggregate 8 MiB/s token budget and 1 MiB per range. Honor retry delays on 429. Refresh a stale generation after 409. Stop the player on authenticated revocation. See [Windows session tests](../../../tests/test_display_session.py) for live HTTPS verification.

On a Windows development computer with the story fixtures installed, run `python -B -m tools.browser_checks --scenario delivery`. The [test site](../../../tools/browser_checks/delivery.py) uses a temporary database, test signing keys and two approved Windows clients on loopback. The [Chrome check](../../../tools/browser_checks/delivery.cjs) publishes through an approved management app while the kiosk is stopped. It checks TV application, cold kiosk catch-up, a caption edit, retry, rename, mode change, withdrawal and revocation. The ordinary run drives contact explicitly. Add `--case-arg automatic` to run the caption edit under the clients' staggered 30-second heartbeat, time visible changes separately from receipts and verify reuse of media. These profiles share one computer. Record physical devices and site load separately.

## Restricting browser access

New empty Windows display sites start in restricted mode. This does not migrate an installed pilot or open a public port. For an existing schema 2 test site, first [finish any old browser drafts](../admin/README.md#before-retiring-a-browser-profile). Verify the local management profile and the recovery copy. Stop other editing. In **Display requests → Browser access**, enter the local owner's credentials and review the proposed reach of every post. The [transition](transition.py) keeps existing assignments. For an unmapped legacy site it retains proven active kiosk and TV visibility and assigns the matching currently registered displays. Ambiguous or hidden rows receive no new access. Review them individually later. Existing screen filters still apply.

Confirm in the authenticated owner session. A changed review or missing local approval cancels the transaction. The database atomically updates `post_access`, `post_recipients` and `settings.access_mode`, ends current `admin_sessions` and advances the content version once. Sign in again in an approved app. Ordinary HTTP retains shared `/kiosk`, `/kiosk/feed`, `/tv` and their filtered data and resources. The browser has no management password dialog, private preview, software endpoint or kiosk exit authority.

If the local management profile is lost or revoked, close the editor and use **Display requests → Restore local access** on the server. Confirm the warning with local owner credentials. This creates a separate key and profile, replaces only the local management approvals, and keeps paired displays and their linked permissions. The old browser profile stays on disk. Check saved work and sign in again. This recovery requires the existing owner's password and an intact server identity. See [encrypted recovery](../../device_transport/README.md) for loss of the server.
