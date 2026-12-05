# Public API Feature

## Purpose

Provides read-only public JSON endpoints for MVP display clients.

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

- `GET /api/version`
- `GET /api/events`
- `GET /api/events/<id>`
- `GET /api/tags`
- `GET /api/display` returns `content_version`, active `events` with their tags, and global `tags` from one SQLite read transaction. Existing endpoints retain their response shapes.

Event objects on all three event-bearing endpoints include `story_slides` and `story_audio`. A playlist contains ordered objects with `image_kiosk` and `image_tv`, starting with the event cover. A plain single-image event has an empty list. `story_audio` is a public MP3 URL or `null`. Existing event fields still describe the cover and event metadata. The playlist omits private image originals.

## How the Feature Updates Content Version

This feature does not update content version. It only reads the current version from `settings`.

## How the Feature Is Shown in Kiosk Mode

Kiosk mode polls `/api/version` at 5-second intervals. The home screen compares with the version in the rendered page, then reloads after a random delay of up to 10 seconds when the version changes. The events screen loads `/api/display` initially and after a detected change. It records the version attached to the applied snapshot.

## How the Feature Is Shown in TV Mode

TV mode loads `/api/display` initially, then polls `/api/version` at 10-second intervals. A version change triggers a staggered snapshot refresh and retains the current card when it still exists. Display requests have a five-second timeout and run one at a time. A failed initial load is retried and a later request failure preserves the last applied cards for the current page lifetime.

## How the Feature Is Shown in Preview Mode

Preview mode uses `/api/version` every 5 seconds to show the current content version with the same random 0 to 10 second staggered update delay.

## How the Feature Is Managed in Admin Panel

The admin panel manages events and tags through admin routes. This feature only exposes read-only public data.

When changing the display contract, check active, hidden and empty results, public media paths, and content version advancement after an administrative change. Follow the [web route map](../../../docs/WEB.md#route-map) and [smoke tests](../../../tests/test_mvp_smoke.py).
