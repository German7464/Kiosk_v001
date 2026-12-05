# Web interface

## Route map

[create_app](../kiosk/app.py) registers the screens. They share [base.html](../kiosk/templates/base.html), [base.css](../kiosk/static/css/base.css), [posts.css](../kiosk/static/css/posts.css), and the effective interface language.

| Route | Template and script | Behavior |
| --- | --- | --- |
| `/kiosk` | [kiosk_home.html](../kiosk/templates/kiosk_home.html), [kiosk_home.js](../kiosk/static/js/kiosk_home.js), [kiosk_controls.js](../kiosk/static/js/kiosk_controls.js) | Branding, post feed link and password-protected fullscreen exit. |
| `/kiosk/feed` | `kiosk_feed` in [app.py](../kiosk/app.py), [kiosk_events.html](../kiosk/templates/kiosk_events.html), [kiosk_events.js](../kiosk/static/js/kiosk_events.js) | Full-frame vertical feed, horizontal story swipes, tag search, idle autoplay and per-browser audio. The former `/kiosk/events` URL returns 404. |
| `/tv` | [tv.html](../kiosk/templates/tv.html), [tv.js](../kiosk/static/js/tv.js) | Wide image and text layout, timed playback and TV fullscreen. The set and order come from the same unfiltered snapshot as the kiosk. |
| `/preview` | [preview.html](../kiosk/templates/preview.html), [preview.js](../kiosk/static/js/preview.js) | Display links and version. |
| `/admin/events` and editor | [admin_events.html](../kiosk/templates/admin_events.html), [admin_event_form.html](../kiosk/templates/admin_event_form.html), [admin_event_preview.js](../kiosk/static/js/admin_event_preview.js) | Post editing and visual previews for kiosk and TV, including story playback. |

## Moving through posts

The Chrome scroll container uses CSS Scroll Snap with up to three slots. Only the center slot mounts [the story player](../kiosk/static/js/story_player.js). The neighbors prepare a lightweight photo and its fill from thumbnails. Their fills move with the preview during a drag. When the swipe finishes, the selected neighbor's existing canvas moves into the center before the full-resolution image replaces its thumbnail. Swipe up or press Down for the next post. Swipe down or press Up for the previous one. The list wraps, and a single post stays in place. A swipe of at least 48 CSS pixels uses its larger axis. On a story, swipe left or press Right for the next photo, and swipe right or press Left for the previous one. The selected slide gets a fresh five seconds while the same MP3 keeps playing. A swipe does not reveal the controls.

The story progress line divides the available width into equal segments. Completed segments are filled, the current one animates over five seconds, and upcoming slides remain dimmed. A single-photo story uses one full-width segment. [Telegram's story layout reference](https://github.com/DrKLO/Telegram/blob/master/TMessagesProj/src/main/java/org/telegram/ui/Stories/StoryLinesDrawable.java#L64)

The alternatives evaluated were [Swiper vertical mode](https://swiperjs.com/swiper-api) and [Embla's vertical axis and loop](https://www.embla-carousel.com/docs/v8/api/options). Swiper uses loop rules tied to the mounted slide count. Embla can disable looping when there is too little slide content. Neither removes Kiosk's need to share state between filtering, live updates, and mounting one active player. [Chromium's native scroll and snap](https://developer.chrome.com/docs/modern-web-guidance/guides/ui-components/carousel) keeps native touch momentum and avoids a new offline asset.

After 120 seconds of inactivity a 30-second warning appears. When it finishes, the feed starts autoplay from the current post, including rewinding its slides while keeping the open audio element. Activity cancels autoplay and starts a fresh idle interval. Open dialogs, settings and the volume slider suspend the interval. [post_timing.js](../kiosk/static/js/post_timing.js) shares the TV's reading calculation for ordinary photos. A story gets at least five seconds per photo or the reading time when it is longer. Only the kiosk filter affects its set. It clears if the tag is removed.

## Controls over the photo

Tap the frame to show the caption and three controls. Tap it again or wait about 4.5 seconds to hide them. Tab reveals controls for keyboard navigation. **More** opens a scrollable reading dialog. The search matches part of a tag name without regard to case. The selected tag is marked in the results. Closing search preserves the selection, and **Reset tags** restores all published posts. The settings menu opens home, fullscreen controls or administrative sign-in. The top version badge and the thin story progress bar stay visible.

The speaker opens a vertical slider with zero at the bottom. The existing `kiosk.postSound` local storage entry still supplies the volume and legacy mute state. A legacy muted profile opens at zero and the slider can restore playback. Raising the slider or opening it with a blocked track and a positive level lets Chrome retry the MP3 as a user gesture. Chrome launched by Kiosk uses the persistent [installation profile](LAUNCHER.md#settings-and-data). [Chrome autoplay policy](https://developer.chrome.com/blog/autoplay)

The local [Fluent SVGs and MIT license](../kiosk/static/img/fluent/LICENSE.txt) are from [Microsoft Fluent System Icons 1.1.347](https://github.com/microsoft/fluentui-system-icons/tree/1.1.347). The caption, progress and menus overlay the frame. The kiosk viewport resizes with the Chrome keyboard, with a scrollable results area and credential form. The home layout adapts to narrow portrait and short landscape viewports.

## Fitted photos and blur fill

[createPhotoFrame](../kiosk/static/js/photo_frame.js) is shared by ordinary photos and story slides. Kiosk and TV fit the foreground inside the available space. When the aspect ratios differ, a thumbnail paints a darkened, blurred canvas with a longest edge of 160 pixels. A missing thumbnail falls back to the loaded foreground. A failed foreground uses the neutral placeholder and discards the old fill. A matching aspect ratio skips the canvas. Canvas work is limited to the visible photo and the two kiosk neighbor previews. The story prefetches at most the next frame. Add `?fill=soft` to either display URL to use a 20-pixel color backdrop with interpolation on lower-powered devices. Browsers without canvas filters use this path automatically. [CSS object-fit](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/object-fit)

## From save to display

Event, tag and settings mutations advance the same content version in their SQLite transaction. [watchDisplay](../kiosk/static/js/display_poll.js) retains the last valid snapshot and uses a randomized delay for refreshes. The feed keeps the current post ID across reorder and filter changes when that ID is still available. Text-only and unrelated changes preserve a mounted story's position and audio. Media changes replace its player. The watchdog retries an initial failure and subsequent outages.

## Kiosk credentials

The same [controls template](../kiosk/templates/kiosk_controls.html) and script serve the home and feed. The fullscreen action uses `POST /admin/fullscreen/validate` and leaves the admin session unchanged. The admin action under settings signs in through `POST /admin/kiosk/login` and creates the standard admin session. Both use the session CSRF token and share the existing short request limits.

[kiosk_auth.py](../kiosk/core/kiosk_auth.py) persists the failed-check count and blocked-until time in SQLite by connection source address. The kiosk endpoints share a single three-attempt budget. After each group the next check waits 10 seconds, then 1, 5, 10, 30 and 60 minutes. The final delay repeats. Valid credentials reset the progression. Reloading or creating a new browser session does not clear a source's block. A malformed request, expired CSRF token or rejected rate-limit reservation does not count as a failed credential check. Different LAN source addresses have separate counters. Clients sharing an address behind a proxy or NAT share the address budget. The regular HTML admin login continues to use the standard account and source limiter. [OWASP login throttling](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#login-throttling)

## Interface text and layout

[core/i18n.py](../kiosk/core/i18n.py) loads `ru`, `en` and `de` from [translations](../kiosk/translations/). Check long text, both orientations, keyboard focus, the empty state, and a missing image. [Browser walkthrough](TESTING.md#browser-walkthrough)
