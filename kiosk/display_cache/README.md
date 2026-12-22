# Windows display cache

## Purpose

Keep one approved screen playing from a verified local set while an update is in progress. A set contains the complete signed page package, public settings and appearance, the authorized posts and their media. One local pointer selects the current and previous sets. The cache owns no listening socket, credentials, heartbeat timer or browser profile.

## Related files

- [cache.py](cache.py) stages missing objects, records withdrawals and atomically selects a verified set.
- [manifest.py](manifest.py) defines the client and server contract, object limits and Windows package verification.
- [snapshot.py](snapshot.py) exposes a checked read-only view to the player.
- [Reusable pages](../features/api/README.md#reusable-display-pages) defines the localized documents and local polling behavior.
- [Cache tests](../../tests/test_display_cache.py) exercise the real page builder, isolated Windows signing keys, cold reads and interrupted transfers.

## Related database tables

The client uses private files. The server projects settings, events, event stories, presentation data and tags using the current device and recipient permissions. No user database or private image originals are copied.

## Related routes

The local player selects the matching language and screen under `/web/<version>/`. Pass a package-relative name such as `ru/tv.html`, `en/feed.html` or `static/css/display_controls.css` to `Snapshot.page(name)` for bytes. Check the URL version against the selected snapshot. Serve only the URLs accepted by `Snapshot.media(url)`, which returns a verified local path. Derive the media type from the public URL. Use no-store responses and never expose the cache directory by path. A missing resource raises `KeyError`.

## Related API endpoints

The player returns `Snapshot.version` for `/api/version` and `Snapshot.display` for `/api/saved-display?screen=tv` or `screen=kiosk` in the matching mode. The display shape follows the authorized projection of `/api/display?screen=…&include=settings`. The client does not fetch public display data as a substitute for authorized delivery.

## Transport and trust

Create one `DisplayCache(root, server_id=..., device_id=..., screen=..., verify_pages=...)` per approved installation and mode in private local storage. Verify the device binding before opening it, including on cold start. A portable copy on another computer must be paired again. Never share the same directory across devices or modes.

Use `signed_pages(keys, installed)` for the required verification callback. Supply trusted release keys distributed with the client and checked component versions including the server version. Neither pairing nor the heartbeat supplies release keys. The callback takes the complete signed package bytes and expected web version. It verifies the signature, exact pages-only component, dependencies, version and payload digest before returning the inner ZIP bytes. The cache also checks the ZIP inventory and every page resource. Cold recovery repeats both checks. A valid outer digest alone cannot authorize code.

Receive the manifest only from the authenticated, device-bound HTTPS heartbeat. Decode JSON with duplicate-key rejection and cap the response before parsing. For an unchanged response reuse the live set only if its generation is applied. On a failed transfer or a fallback, request the complete manifest again.

| Manifest field | Contract |
| --- | --- |
| `server_id`, `device_id`, `screen` | Two 32-character lowercase hexadecimal identities and either `tv` or `kiosk`, all matching the approved profile. |
| `generation` | A positive, increasing safe integer for this device. A retry must reproduce the same manifest. A rights or page change also advances the generation. |
| `display` | One coherent display snapshot, including settings, appearance, visible events and tags. |
| `web_version`, `pages` | The release version and a descriptor for the whole signed pages-only package. |
| `media` | One descriptor for each URL returned by `media_urls(display)`. Include optimized photo variants, thumbnails, story frames, MP3 and site icon. No additional URLs are allowed. |

Each descriptor contains `size` in bytes and a lowercase `sha256` digest. Pass the manifest and a generation-bound fetch function to `cache.apply(manifest, fetch, cancelled=..., progress=...)`. The fetch function takes `(sha256, offset, length)` and returns exactly that range as bytes. Verify the peer, response status, range and size in the transport. Enforce timeouts, rate limits and retry delays there. Stop on a stale generation and ask for the next manifest. A network exception or a true cancellation predicate preserves the partial file. Progress receives completed and expected bytes for the remaining transfer, including `(0, 0)` for an unchanged set.

One writer requests at most 1 MiB at a time. Defaults cap the normalized manifest at 8 MiB, the signed package at 40 MiB, each media file at 128 MiB, the URL count at 8,192 and one set at 8 GiB. Keep an additional 64 MiB free by default. Storage must accommodate the working set, its predecessor and changed bytes during staging. Bytes common to multiple URLs or sets are stored once by digest.

## Recovery and withdrawal

Open `cache.current()` once on cold start. Hold the returned snapshot for local requests. Use the snapshot from a successful `apply` after switching. Repeat `current()` after a failed transfer or invalidated snapshot. It verifies the files again and tries the previous set on corruption. A missing, revoked or unusable set yields `None`. A corrupt authorization record or a binding mismatch raises `UpdateError`. Stop playback on missing authority. Never scan stored objects to bypass a missing selection.

Before any transfer, the cache permanently narrows the allowed post IDs of both older sets to the newly authorized list. Withdrawn posts, their exclusive tags and media cannot return through fallback. A previously held snapshot becomes invalid when the allowed IDs change. The host must immediately refresh or stop the running browser on withdrawal, including when a download fails. On authenticated revocation stop the browser, mark the profile revoked and call `revoke()` on all of that device's cached modes. Revocation interrupts downloads and blocks future reads and writes across restarts. A network error alone is not revocation.

## How the feature updates content version

The cache does not edit server data. An ordinary set preserves `content_version`, including during a page-only change. A filtered recovery view uses a stable local version so an already running page detects the withdrawal. A receipt is eligible only after the actual player applies a complete set with `snapshot.applied` true. Report the intended publication versions and `snapshot.generation`, never a temporary recovery version.

## How the feature is shown in kiosk mode

Serve the localized home and feed with the kiosk snapshot and its authorized assets. Return to connection setup if the device has no valid pairing.

## How the feature is shown in TV mode

Serve the localized TV document and matching TV snapshot. Keep the last complete permitted playlist while changed bytes arrive.

## How the feature is managed in the admin panel

The operator approves or revokes the device and publishes posts through server controls. There is no separate cache editor or local management session.
