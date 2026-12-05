# Web interface

## Route map

[create_app](../kiosk/app.py) registers the screens. They share [base.html](../kiosk/templates/base.html), [base.css](../kiosk/static/css/base.css) and the effective interface language.

| Route | Template and script | Behavior |
| --- | --- | --- |
| `/kiosk` | [kiosk_home.html](../kiosk/templates/kiosk_home.html) and [kiosk_home.js](../kiosk/static/js/kiosk_home.js) | Branding, event entry and fullscreen controls. The unlock form submits credentials with a CSRF header. |
| `/kiosk/events` | [kiosk_events.html](../kiosk/templates/kiosk_events.html) and [kiosk_events.js](../kiosk/static/js/kiosk_events.js) | Event cards, navigation, tag filters and return to the kiosk home after inactivity. |
| `/tv` | [tv.html](../kiosk/templates/tv.html) and [tv.js](../kiosk/static/js/tv.js) | Slideshow, image fallback, fullscreen and refresh coordinated with transitions. |
| `/preview` | [preview.html](../kiosk/templates/preview.html) and [preview.js](../kiosk/static/js/preview.js) | Navigation to display pages and Admin, with a content version badge. |
| `/admin/events` and edit screens | [admin_events.html](../kiosk/templates/admin_events.html), [admin_event_form.html](../kiosk/templates/admin_event_form.html) and [admin_event_preview.js](../kiosk/static/js/admin_event_preview.js) | Editing and view-only previews of a card. See [Admin](../kiosk/features/admin/README.md#events-tags-and-settings). |

## From save to display

A successful event or tag mutation or settings save advances `content_version`. The next `GET /api/version` exposes the committed value. The TV polls every ten seconds and the other display pages every five seconds. Their templates configure a randomized delay of up to ten seconds before applying a change.

`pollKioskVersion` reloads the card and tag data and retains a valid filter. `pollTvVersion` and `applyTvData` update the slideshow around a transition. The kiosk home reloads the page to apply server-rendered settings. Preview refreshes its version badge. Check the first load independently from a later refresh when diagnosing a disconnected screen. The current polling code uses a successful initial version as its comparison baseline.

## Interface text and layout

[core/i18n.py](../kiosk/core/i18n.py) loads `ru`, `en` and `de` from [translations](../kiosk/translations/). The app takes `interface_language` from SQLite and falls back to English, then to the key for missing text. Server-rendered text and `data-*` attributes carry labels into the browser scripts.

Keep localization keys and DOM attributes synchronized with their consumers. When modifying layout check long card text, portrait and landscape viewports, keyboard focus, the empty state, and a missing image. [Browser walkthrough](TESTING.md#browser-walkthrough)
