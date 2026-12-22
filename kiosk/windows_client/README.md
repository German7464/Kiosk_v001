# Windows display client

## Purpose

Play the [Windows display cache](../display_cache/README.md) with the shared browser player. Start one OfflinePlayer per approved screen. It binds only to a random loopback port and accepts no remote administration.

## Related files

[Player](player.py) takes an already verified [Snapshot](../display_cache/snapshot.py). [Display polling](../static/js/display_poll.js) handles local change and withdrawal events. The caller must verify the machine, device, server and page trust before opening a snapshot. Never log the single-use entry URL or session cookie.

## Related database tables

The player does not open a database. Registration, rights, posts, settings and receipts remain on the server. The host must pass only the active authorized snapshot and explicitly stop playback on revocation.

## Routes and API endpoints

The host exchanges a short-lived `/open/<token>` for a loopback session and redirects to the assigned mode. Local routes serve the signed documents and versioned static resources, authorized media, `/api/saved-display`, `/api/version`, `/api/local-events` and `/disconnected`. Use the entry URL from `start()` within 60 seconds. A new `entry_url()` invalidates the previous unused URL. The HTTP-only session allows up to two concurrent notification streams. Wrong hosts and cross-origin requests return 403. Call `replace(snapshot)` when the authorized set changes, `revoke()` on confirmed revocation and `stop()` on shutdown. Authenticated requests for revoked data return 410.

## Content version

The player reads the snapshot versions without writing to the server. A local change wakes the regular display poll. The additional `local_revision` identifies the actual authorized display data. A change to permissions can remove a post without an edit to the global content version. A page-only switch keeps this revision unchanged. The saved display response includes `local_volume` from 0 to 100. TV and kiosk apply it before the first soundtrack. The kiosk volume control can adjust it during use. A cache entry alone is not a playback confirmation.

## Kiosk, TV and administration

Kiosk uses `/kiosk` and `/kiosk/feed`. TV uses `/tv`. Each mode must deny the other mode. The player has no admin panel, personal login or setup route. [Waitress checks](../../tests/test_offline_player.py) use freshly signed fixtures. The [managed Chrome scenario](../../tools/browser_checks/offline.cjs) uses a separate test controller for switching sets and never serves the original page routes. Run `python -B -m tools.browser_checks --scenario offline --close-timeout 15` on Windows with the local story fixtures.
