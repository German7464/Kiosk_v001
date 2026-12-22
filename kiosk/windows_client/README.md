# Windows display client

## Purpose

This is an isolated, unfinished loopback host for the [Windows display cache](../display_cache/README.md). It is not connected to the launcher. Only compilation and import have been checked. Do not treat it as an approved app or use it for real content.

## Related files

[Player](player.py) takes an already verified [Snapshot](../display_cache/snapshot.py). [Display polling](../static/js/display_poll.js) handles local change and withdrawal events. The caller must verify the machine, device, server and page trust before opening a snapshot. Never log the single-use entry URL or session cookie.

## Related database tables

The player does not open a database. Registration, rights, posts, settings and receipts remain on the server. The host must pass only the active authorized snapshot and explicitly stop playback on revocation.

## Routes and API endpoints

The intended flow exchanges a short-lived `/open/<token>` for a loopback session and redirects to the assigned mode. Local routes serve the signed documents and versioned static resources, authorized media, `/api/saved-display`, `/api/version`, `/api/local-events` and `/disconnected`. Validate host and origin checks, one-time entry, concurrent connections, byte ranges, stale snapshots, 410 and shutdown on Windows before integration.

## Content version

The player reads the snapshot versions without writing to the server. A local change wakes the regular display poll. A cache entry alone is not a playback confirmation.

## Kiosk, TV and administration

Kiosk uses `/kiosk` and `/kiosk/feed`. TV uses `/tv`. Each mode must deny the other mode. The player has no admin panel, personal login or setup route. The next verification is an isolated Waitress test with signed fixtures followed by managed Chrome.
