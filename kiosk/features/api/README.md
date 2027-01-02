# Public API Feature

## Public and registered feeds

For grouped sites the public display API and media routes expose the explicitly approved open-group version only. If staff change a public item, the browser keeps its previous approved edition. Withdrawal and group closure revoke the public route. Reopening does not grant approval. Both registered playback modes use the [device feed](../devices/README.md#group-feeds) and its media authorization. Tags are filtered against the visible list. Visitor search does not change order or content version. Keep private previews and the management catalog behind the signed client boundary.

## Purpose

Provides public JSON snapshots and best-effort local diagnostic reporting for display clients.

## Related Files

- `kiosk/features/api/routes.py`
- `kiosk/features/api/pages.py`, `tools/build_pages.py`, `kiosk/static/js/display_pages.js` and `display_poll.js`
- `kiosk/features/api/__init__.py`
- `kiosk/app.py`
- `kiosk/database.py`

## Related Database Tables

- `settings`
- `content_versions`
- `events`
- `event_story_slides`
- `event_story_audio`
- `tags`

## Related Routes

- The live displays use `/tv`, `/kiosk` and `/kiosk/feed`. Their reusable assets use `/web/<version>/static/…`. Uploads and application data are never served through that prefix.

## Related API Endpoints

- `GET /api/version` returns the current `content_version` and applied `appearance` from the same SQLite read transaction. The independent `web_version` and `web_integrity` identify the control stylesheet for the compatible player. The existing loopback challenge and proof remain unchanged. Clients tolerate a missing web version.
- `GET /api/events`
- `GET /api/events/<id>`
- `GET /api/tags`
- `GET /api/display` returns `content_version`, active `events` with their tags, global `tags` and applied `appearance` from one SQLite read transaction. With `?screen=kiosk` or `?screen=tv`, only posts assigned to that screen are included. An unknown screen returns 400. Legacy rows appear on both screens.
- Add `&include=settings` to a screen request for the public venue labels, icon, language and timing needed to replay an authorized snapshot. Without this option the original payload shape is preserved.
- `appearance` contains the applied palette and flags for standard decorations and a dark surface. Theme names, IDs, saved edits and the theme library are available in admin settings.
- Authored stories include optional `duration_ms` (1,000–60,000, fallback 5,000) and `caption` on each frame. `story_audio_clip` has `start` and `end` in source milliseconds, `offset` in milliseconds of silent lead-in on the story timeline, and `loop`. Clients use five-second frames and full-track loop for older stories without timing metadata. Drafts are excluded from public routes.
- `POST /api/display/diagnostics` accepts up to 512 bytes of JSON with a session-bound `X-CSRF-Token`. Modern payloads include `device` (32 lowercase hex digits generated in the browser), `screen` (`kiosk` or `tv`), and `view` (null when nothing is playing). A view includes the same screen, positive integer `post`, `position`, `total`, and optional paired `slide` and `slides`.
- Failures include `error` from the allowlist `image_failed`, `audio_failed`, `update_failed`, `connection_lost`, `connection_restored`, a 32-digit hex `event_id`, and the original UTC `time` with milliseconds. The two connection events carry the same 32-digit hex `operation` for an outage. Events older than 30 days or more than five minutes ahead of the server clock return 422. The rate limits are 60 messages per screen and source, 180 per source, and 600 total per minute. Accepted replays return 204. Unavailable storage returns 503 for retry. A 403 after a session change lets the display refresh its token through `GET /api/display/diagnostics` with a no-store response.
- The previous `{view, error?}` shape uses the same source and global rate limits, with one additional legacy bucket per source. Screen messages are self-reported. The review marks the last message stale after two minutes. The store accepts an allowlist of technical fields.

Event objects on all three event-bearing endpoints include `story_slides` and `story_audio`. A playlist contains ordered public derivatives `image_kiosk`, `image_tv` and `image_thumb`, starting with the event cover. A plain single-image event has an empty list. `story_audio` is a public MP3 URL or `null`. A public media request requires a live published reference. Private original filenames are omitted from event objects. JSON responses use `Cache-Control: no-store`.

## Shared display access

The [visibility rules](../devices/visibility.py) preserve legacy access on unmapped sites. An existing `post_access` map or an explicit `targeted` or `restricted` value in `settings.access_mode` narrows browser snapshots to active rows with `shared=1`. A screen filter also limits tags to the matched posts. A device ID in the query grants no rights. Only the authenticated [device service](../devices/README.md) can return a recipient selection. An empty map in either scoped mode exposes no posts. An unknown mode denies post reads.

The list, detail, tags, TV empty state and [public media](../../core/media.py) check permission in the same [SQLite read transaction](https://www.sqlite.org/lang_transaction.html) as the corresponding lookup. Apply the same rule to every frame, thumbnail and soundtrack, including HEAD and byte-range requests. Application assets are separate from uploaded files. A shared file remains public while any active shared post still references it. These checks follow [OWASP authorization guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html).

On a schema-2 test database `preview_legacy_access(database)` proposes only proven active screen assignments and flags uncertain rows for review. It does not write or expand the map. In `restricted` mode the server denies the old admin, kiosk authentication, diagnostics and preview paths before form or session handling. The public kiosk omits password controls. New empty Windows display sites start restricted. Existing sites require the [local owner review and transition](../devices/README.md#restricting-browser-access). Installing an update alone leaves their access policy unchanged.

Run `python -B -m unittest tests.test_public_access tests.test_device_health` for direct requests and a live [installer probe](../../updates/health.py). On Windows run `python -B -m tools.browser_checks --scenario public-access` for the TV, feed, tag filter, private links and screenshots. Both use isolated records, including a hidden post, a draft, an assigned story and a row without an assignment.

On Windows, run `python -B -m tools.check_packaged_access build/axis-e15/check/starter` with a clean schema-2 test starter produced by `tools.build_update build --device-schema` under `build`. Use a lab trust file and the local story fixtures. The [packaged check](../../../tools/check_packaged_access.py) creates two disposable installations and runs the packaged `--restore-copy` operation. It verifies rejection of an unknown access mode before activation, then restores restricted records and starts the installed worker on loopback. Requests cover an existing session, a private draft file, diagnostics, media ranges and display filters. Check `test.log` and `run.json` in the printed run folder for the build, trust and executable digests, HTTP results and cleanup. This covers the restore probe only. Verify each signed upgrade on its actual predecessor separately.

## How the Feature Updates Content Version

This feature does not update content version. It only reads the current version from `settings`.

## Reusable display pages

The Windows player can advertise local kiosk exit on Home and the feed, including the empty state. [Shared polling](../../static/js/display_poll.js) shows the action only when supported. It requests the [protected Windows prompt](../../windows_client/README.md#protected-exit) through the player's same-origin session. The public server exposes no local exit endpoint. A valid empty saved collection on TV or kiosk indicates no assigned publications. An empty filter result on a nonempty collection has separate guidance. Neither case changes content version.

The saved TV card and kiosk feed report the active post only after the required photo is decoded. A text-only card, the kiosk home screen and an empty collection need no image. A loading hint appears after 1.2 seconds. A request or decode still pending at 12 seconds enters the existing backoff. Changing the post cancels the old timers. The player checks the post, slide image, revision, generation and Web version again after two animation frames before sending a receipt. A receipt records application of a collection. It cannot certify every slide or the physical monitor.

Run `python -m tools.build_pages build/pages.zip` to render TV, feed and home for each supported language with neutral settings, no session tokens and no publications. The ZIP includes only referenced static assets and a versioned size and SHA-256 inventory. It must arrive inside a trusted distribution before installation. The local player serves the selected document and its versioned assets, the matching saved data at `/api/saved-display?screen=tv` or `kiosk`, and the corresponding media. This saved-data route belongs to the player or isolated test fixture. It is absent from the public server.

The shared poll compares page and content identities before skipping a refresh. It staggers both changes once and does not request the playlist for a page-only change. The first compatible pair differs only in `display_controls.css`. Browser [subresource integrity](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Subresource_Integrity) checks the incoming file before use. Stage it with inactive media. At the boundary, change the loaded [media list](https://developer.mozilla.org/en-US/docs/Web/API/MediaList/mediaText) and temporarily [disable the previous stylesheet](https://developer.mozilla.org/en-US/docs/Web/API/StyleSheet/disabled). Keep its link attached until the readiness property and layout pass. Disabling the link itself can detach the old sheet in Android WebView and force a request for a version the player no longer serves. On failure, restore the previous sheet before painting. A failed version waits at least one minute before another attempt. Superseded candidates are discarded. The player and editor DOM stay in place. Changes to scripts or markup require a compatible player upgrade.

## How the Feature Is Shown in Kiosk Mode

Kiosk mode polls `/api/version` at 5-second intervals. The home screen compares with the version in the rendered page, then reloads after a random delay of up to 10 seconds when the version changes. The feed loads `/api/display?screen=kiosk` initially and after a detected change. It records the version attached to the applied snapshot.

The live home reload applies only to content changes. A page-only switch waits for 4.5 seconds of inactivity and closed panels and dialogs. A held gesture, paused story or idle warning also postpones the feed switch.

## How the Feature Is Shown in TV Mode

TV mode loads `/api/display?screen=tv` initially, then polls `/api/version` at 10-second intervals. A version change triggers a staggered snapshot refresh and retains the current card while it remains available on TV. Display requests have a five-second timeout and run one at a time. A failed initial load is retried and a later request failure preserves the last applied cards for the current page lifetime.

Saved TV pages use a venue-only header by default on Android. On Windows the Qt playback host restores the content version, current post position, ID and exit button after loading the verified page, including offline. A trusted click requests the same protected exit as Esc. This does not modify signed page files. Ordinary browser TV pages retain the button where fullscreen is supported.

TV switches compatible page styles after both media and caption completion or while empty. Hidden tabs defer activation. A single completed photo can accept the switch without a new timer.

Saved displays can opt into loopback notifications with `local_events: true`. The client host sends a local `changed` or `revoked` event on `/api/local-events`. A change wakes the same poll without a second timer or network heartbeat. Revocation or HTTP 410 closes the stream, clears playback and opens the disconnected screen. Ordinary server pages never open this stream.

## How the Feature Is Shown in Preview Mode

Preview mode uses `/api/version` every 5 seconds to show the current content version with the same random 0 to 10 second staggered update delay.

## How the Feature Is Managed in Admin Panel

The admin panel manages events and tags through admin routes. The launcher can copy [display diagnostics](../../../docs/LAUNCHER.md#local-diagnostic-journal).

When changing the display contract, check active, hidden and empty results, public media paths, and content version advancement after an administrative change. Follow the [web route map](../../../docs/WEB.md#route-map) and [smoke tests](../../../tests/test_mvp_smoke.py).
