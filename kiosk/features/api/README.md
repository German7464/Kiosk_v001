# Public API Feature

## Purpose

Provides public JSON snapshots and best-effort local diagnostic reporting for display clients.

## Related Files

- `kiosk/features/api/routes.py`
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

- No HTML routes.

## Related API Endpoints

- `GET /api/version` returns the current `content_version` and applied `appearance` from the same SQLite read transaction.
- `GET /api/events`
- `GET /api/events/<id>`
- `GET /api/tags`
- `GET /api/display` returns `content_version`, active `events` with their tags, global `tags` and applied `appearance` from one SQLite read transaction. With `?screen=kiosk` or `?screen=tv`, only posts assigned to that screen are included. An unknown screen returns 400. Legacy rows appear on both screens.
- `appearance` contains the applied palette and flags for standard decorations and a dark surface. Theme names, IDs, saved edits and the theme library are available in admin settings.
- Authored stories include optional `duration_ms` (1,000–60,000, fallback 5,000) and `caption` on each frame. `story_audio_clip` has `start` and `end` in source milliseconds, `offset` in milliseconds of silent lead-in on the story timeline, and `loop`. Clients use five-second frames and full-track loop for older stories without timing metadata. Drafts are excluded from public routes.
- `POST /api/display/diagnostics` accepts up to 512 bytes of JSON with a session-bound `X-CSRF-Token`. Modern payloads include `device` (32 lowercase hex digits generated in the browser), `screen` (`kiosk` or `tv`), and `view` (null when nothing is playing). A view includes the same screen, positive integer `post`, `position`, `total`, and optional paired `slide` and `slides`.
- Failures include `error` from the allowlist `image_failed`, `audio_failed`, `update_failed`, `connection_lost`, `connection_restored`, a 32-digit hex `event_id`, and the original UTC `time` with milliseconds. The two connection events carry the same 32-digit hex `operation` for an outage. Events older than 30 days or more than five minutes ahead of the server clock return 422. The rate limits are 60 messages per screen and source, 180 per source, and 600 total per minute. Accepted replays return 204. Unavailable storage returns 503 for retry. A 403 after a session change lets the display refresh its token through `GET /api/display/diagnostics` with a no-store response.
- The previous `{view, error?}` shape uses the same source and global rate limits, with one additional legacy bucket per source. Screen messages are self-reported. The review marks the last message stale after two minutes. The store accepts an allowlist of technical fields.

Event objects on all three event-bearing endpoints include `story_slides` and `story_audio`. A playlist contains ordered public derivatives `image_kiosk`, `image_tv` and `image_thumb`, starting with the event cover. A plain single-image event has an empty list. `story_audio` is a public MP3 URL or `null`. A public media request requires a live published reference. Private original filenames are omitted from event objects. JSON responses use `Cache-Control: no-store`.

## How the Feature Updates Content Version

This feature does not update content version. It only reads the current version from `settings`.

## How the Feature Is Shown in Kiosk Mode

Kiosk mode polls `/api/version` at 5-second intervals. The home screen compares with the version in the rendered page, then reloads after a random delay of up to 10 seconds when the version changes. The feed loads `/api/display?screen=kiosk` initially and after a detected change. It records the version attached to the applied snapshot.

## How the Feature Is Shown in TV Mode

TV mode loads `/api/display?screen=tv` initially, then polls `/api/version` at 10-second intervals. A version change triggers a staggered snapshot refresh and retains the current card while it remains available on TV. Display requests have a five-second timeout and run one at a time. A failed initial load is retried and a later request failure preserves the last applied cards for the current page lifetime.

## How the Feature Is Shown in Preview Mode

Preview mode uses `/api/version` every 5 seconds to show the current content version with the same random 0 to 10 second staggered update delay.

## How the Feature Is Managed in Admin Panel

The admin panel manages events and tags through admin routes. The launcher can copy [display diagnostics](../../../docs/LAUNCHER.md#local-diagnostic-journal).

When changing the display contract, check active, hidden and empty results, public media paths, and content version advancement after an administrative change. Follow the [web route map](../../../docs/WEB.md#route-map) and [smoke tests](../../../tests/test_mvp_smoke.py).
