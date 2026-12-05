# Web interface

## Route map

[create_app](../kiosk/app.py) registers the screens. They share [base.html](../kiosk/templates/base.html), [base.css](../kiosk/static/css/base.css), [posts.css](../kiosk/static/css/posts.css), and the effective interface language.

| Route | Template and script | Behavior |
| --- | --- | --- |
| `/kiosk` | [kiosk_home.html](../kiosk/templates/kiosk_home.html), [kiosk_home.js](../kiosk/static/js/kiosk_home.js), [kiosk_controls.js](../kiosk/static/js/kiosk_controls.js) | Branding, post feed link and password-protected fullscreen exit. |
| `/kiosk/events` | [kiosk_events.html](../kiosk/templates/kiosk_events.html), [kiosk_events.js](../kiosk/static/js/kiosk_events.js) | Vertical circular feed, one tag at a time, idle autoplay and per-browser audio. |
| `/tv` | [tv.html](../kiosk/templates/tv.html), [tv.js](../kiosk/static/js/tv.js) | Wide image and text layout, timed playback and TV fullscreen. The set and order come from the same unfiltered snapshot as the kiosk. |
| `/preview` | [preview.html](../kiosk/templates/preview.html), [preview.js](../kiosk/static/js/preview.js) | Display links and version. |
| `/admin/events` and editor | [admin_events.html](../kiosk/templates/admin_events.html), [admin_event_form.html](../kiosk/templates/admin_event_form.html), [admin_event_preview.js](../kiosk/static/js/admin_event_preview.js) | Post editing and visual previews for kiosk and TV, including story playback. |

## Moving through posts

The Chrome scroll container uses CSS Scroll Snap with up to three slots. Only the center slot mounts [the story player](../kiosk/static/js/story_player.js). The neighboring slots show lightweight photo previews. On a completed native scroll, the feed advances by one item in that direction, wraps by index and re-centers without animation. Arrows, arrow keys and autoplay use the same positions and settling behavior. With two posts, either neighbor shows the other post while the gesture direction still determines the transition. A single post disables both arrows. The text area can scroll independently when it overflows. Swipe over the photo area to move between posts.

The alternatives evaluated were [Swiper vertical mode](https://swiperjs.com/swiper-api) and [Embla's vertical axis and loop](https://www.embla-carousel.com/docs/v8/api/options). Swiper uses loop rules tied to the mounted slide count. Embla can disable looping when there is too little slide content. Neither removes Kiosk's need to share state between filtering, live updates, and mounting one active player. [Chromium's native scroll and snap](https://developer.chrome.com/docs/modern-web-guidance/guides/ui-components/carousel) keeps native touch momentum and avoids a new offline asset.

After 120 seconds of inactivity a 30-second warning appears. When it finishes, the feed starts autoplay from the current post, including rewinding its slides while keeping the open audio element. Activity cancels autoplay and starts a fresh idle interval. Open dialogs suspend the interval. [post_timing.js](../kiosk/static/js/post_timing.js) shares the TV's reading calculation for ordinary photos. A story gets at least five seconds per photo or the reading time when it is longer. Only the kiosk filter affects its set. It clears if the tag is removed.

Sound is stored in browser local storage as a volume and mute flag for the current origin. A blocked autoplay leaves the story moving and the sound button enables the track on a user gesture. Windows volume is separate. Chrome launched by Kiosk uses the persistent [installation profile](LAUNCHER.md#settings-and-data). [Chrome autoplay policy](https://developer.chrome.com/blog/autoplay)

## From save to display

Event, tag and settings mutations advance the same content version in their SQLite transaction. [watchDisplay](../kiosk/static/js/display_poll.js) retains the last valid snapshot and uses a randomized delay for refreshes. The feed keeps the current post ID across reorder and filter changes when that ID is still available. Text-only and unrelated changes preserve a mounted story's position and audio. Media changes replace its player. The watchdog retries an initial failure and subsequent outages.

## Kiosk credentials

The same [controls template](../kiosk/templates/kiosk_controls.html) and script serve the home and feed. The fullscreen action uses `POST /admin/fullscreen/validate` and leaves the admin session unchanged. The gear signs in through `POST /admin/kiosk/login` and creates the standard admin session. Both use the session CSRF token and share the existing short request limits.

[kiosk_auth.py](../kiosk/core/kiosk_auth.py) persists the failed-check count and blocked-until time in SQLite by connection source address. The kiosk endpoints share a single three-attempt budget. After each group the next check waits 10 seconds, then 1, 5, 10, 30 and 60 minutes. The final delay repeats. Valid credentials reset the progression. Reloading or creating a new browser session does not clear a source's block. A malformed request, expired CSRF token or rejected rate-limit reservation does not count as a failed credential check. Different LAN source addresses have separate counters. Clients sharing an address behind a proxy or NAT share the address budget. The regular HTML admin login continues to use the standard account and source limiter. [OWASP login throttling](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#login-throttling)

## Interface text and layout

[core/i18n.py](../kiosk/core/i18n.py) loads `ru`, `en` and `de` from [translations](../kiosk/translations/). Check long text, both orientations, keyboard focus, the empty state, and a missing image. [Browser walkthrough](TESTING.md#browser-walkthrough)
