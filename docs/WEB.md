# Web interface

## Route map

[create_app](../kiosk/app.py) registers the screens. They share [base.html](../kiosk/templates/base.html), [base.css](../kiosk/static/css/base.css), [posts.css](../kiosk/static/css/posts.css), and the effective interface language.

| Route | Template and script | Behavior |
| --- | --- | --- |
| `/kiosk` | [kiosk_home.html](../kiosk/templates/kiosk_home.html), [kiosk_home.js](../kiosk/static/js/kiosk_home.js), [kiosk_controls.js](../kiosk/static/js/kiosk_controls.js) | Branding, post feed link and password-protected fullscreen exit. |
| `/kiosk/feed` | `kiosk_feed` in [app.py](../kiosk/app.py), [kiosk_events.html](../kiosk/templates/kiosk_events.html), [kiosk_events.js](../kiosk/static/js/kiosk_events.js) | Full-frame feed with touch, mouse, wheel and keyboard input, hold-to-pause, tag search and a playback information dialog. The former `/kiosk/events` URL returns 404. |
| `/tv` | [tv.html](../kiosk/templates/tv.html), [tv.css](../kiosk/static/css/tv.css), [tv.js](../kiosk/static/js/tv.js) | Adaptive photo and caption areas, timed reading and TV fullscreen. The playlist uses the TV assignment and the shared publication order. |
| `/preview` | [preview.html](../kiosk/templates/preview.html), [preview.js](../kiosk/static/js/preview.js) | Display links and version. |
| `/admin#account` | [admin_home.html](../kiosk/templates/admin_home.html) | Current username, credential changes, sign-out and a shortcut to create a post. The shared menu opens kiosk, feed and TV individually. |
| `/admin/settings#system-settings` | [admin_settings.html](../kiosk/templates/admin_settings.html) | System identity, language, kiosk home text and logo. The page has a separate section for appearance. |
| `/admin/posts` and editor | [admin_events.html](../kiosk/templates/admin_events.html), [admin_event_form.html](../kiosk/templates/admin_event_form.html), [admin_event_preview.js](../kiosk/static/js/admin_event_preview.js) | [Post and story editor](../kiosk/features/admin/README.md#publication-editor), draft previews and screen targeting. The former `/admin/events` prefix returns 404. |

## Moving through posts

The Chrome scroll container uses CSS Scroll Snap with up to three slots. Only the center slot mounts [the story player](../kiosk/static/js/story_player.js). The neighbors prepare a lightweight photo and its fill from thumbnails. Their fills move with the preview during a drag. When the swipe finishes, the selected neighbor's existing canvas moves into the center before the full-resolution image replaces its thumbnail.

Swipe or left-drag up, scroll down, or press Down to advance posts. Swipe or left-drag down, scroll up, or press Up to go back. The list wraps, and a single post stays in place. Movement locks to the dominant axis after 10 CSS pixels and commits at 48 CSS pixels. Escape or a canceled pointer gesture returns the scroller to the current post. On a story, swipe or left-drag left, scroll horizontally forward, or press Right for the next photo. Reverse the input for the previous photo. One wheel or trackpad burst performs one change. The selected slide gets a fresh five seconds while the same MP3 keeps playing. Releasing a drag or hold leaves control visibility alone.

The story progress line divides the available width into equal segments. Completed segments are filled, the current one animates over five seconds, and upcoming slides remain dimmed. A single-photo story uses one full-width segment. [Telegram's story layout reference](https://github.com/DrKLO/Telegram/blob/master/TMessagesProj/src/main/java/org/telegram/ui/Stories/StoryLinesDrawable.java#L64)

The alternatives evaluated were [Swiper vertical mode](https://swiperjs.com/swiper-api) and [Embla's vertical axis and loop](https://www.embla-carousel.com/docs/v8/api/options). Swiper uses loop rules tied to the mounted slide count. Embla can disable looping when there is too little slide content. Kiosk shares pointer handling between touch and mouse, uses the browser scroller for the three slots, and keeps content and player state in the existing feed. [Chromium scroll and snap](https://developer.chrome.com/docs/modern-web-guidance/guides/ui-components/carousel)

After 120 seconds of inactivity a 30-second warning appears. When it finishes, the feed starts autoplay from the current post, including rewinding its slides while keeping the open audio element. Activity cancels autoplay and starts a fresh idle interval. Open dialogs, settings and the volume slider suspend the interval. [post_timing.js](../kiosk/static/js/post_timing.js) shares the TV's reading calculation for ordinary photos. A story gets at least five seconds per photo or the reading time when it is longer. Only the kiosk filter affects its set. It clears if the tag is removed.

## Controls over the photo

Tap or click the frame to show the caption and the controls stacked vertically halfway down the right edge. The volume and settings panels open to the left of the buttons. Repeat the tap or wait about 4.5 seconds to hide the controls. Tab reveals controls for keyboard navigation. **More** opens a scrollable reading dialog. The search matches part of a tag name without regard to case. The selected tag is marked in the results. Closing search preserves the selection, and **Reset tags** restores all published posts. The settings menu opens Information, home, fullscreen controls or administrative sign-in. The top version badge and the thin story progress bar stay visible.

**Repeat current post**, below the gear on the live feed, holds the current post across vertical navigation and autoplay. A photo keeps its current media. A story restarts from its first slide with a fresh soundtrack clock on each cycle. Horizontal frame gestures, audio volume and playback pause remain available. Turn repeat off to return to the ordinary idle countdown and navigation. Reloading or losing the selected post from the current filter turns repeat off.

### Playback pause and information

Hold the frame for 300 ms with a finger or the left mouse button to freeze the current slide, its progress, the audio and any active post autoplay interval. Release to continue from the same time. Space on the feed toggles a keyboard pause. Escape cancels a held pointer, and losing pointer capture or window focus releases it. Audio resumes if the pause interrupted an already playing track.

**Information** under the gear freezes playback and captures the build version, applied content version, local capture time, post ID and position, selected tag, slide timing, loaded image dimensions and media state. The file names are the stored media identifiers. The audio row reads the active media element for its position, duration, level and state when opening. **Copy details** copies the captured text, including on local HTTP through the selection fallback. If the browser denies copying, it leaves the text selected for manual copying. Closing the dialog resumes the existing player and starts a fresh idle interval. An explicit keyboard pause is retained. The newest content snapshot received during the pause applies on resume.

The speaker opens a vertical slider with zero at the bottom. The existing `kiosk.postSound` local storage entry still supplies the volume and legacy mute state. A legacy muted profile opens at zero and the slider can restore playback. Raising the slider or opening it with a blocked track and a positive level lets Chrome retry the MP3 as a user gesture. Chrome launched by Kiosk uses the persistent [installation profile](LAUNCHER.md#settings-and-data). [Chrome autoplay policy](https://developer.chrome.com/blog/autoplay)

The local [Fluent SVGs and MIT license](../kiosk/static/img/fluent/LICENSE.txt) are from [Microsoft Fluent System Icons 1.1.347](https://github.com/microsoft/fluentui-system-icons/tree/1.1.347). The caption, progress and menus overlay the frame. The kiosk viewport resizes with the Chrome keyboard, with a scrollable results area and credential form. The home layout adapts to narrow portrait and short landscape viewports.

## Fitted photos and blur fill

[createPhotoFrame](../kiosk/static/js/photo_frame.js) is shared by ordinary photos and story slides. Kiosk and TV fit the foreground inside the available space. When the aspect ratios differ, a thumbnail paints a darkened, blurred canvas with a longest edge of 160 pixels. A missing thumbnail falls back to the loaded foreground. A failed foreground uses the neutral placeholder and discards the old fill. A matching aspect ratio skips the canvas. Canvas work is limited to the visible photo and the two kiosk neighbor previews. The story prefetches at most the next frame. Add `?fill=soft` to either display URL to use a 20-pixel color backdrop with interpolation on lower-powered devices. Browsers without canvas filters use this path automatically. [CSS object-fit](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/object-fit)

## TV playback and captions

The TV uses a viewport-sized grid. Branding, the content version, and fullscreen share the header. The current post's position in the active playlist and its persistent ID appear next to the version, for example `3/36 · ID 42`. The indicator follows playlist changes and is hidden when no posts are active. The photo and caption sit side by side in landscape and stack in square or portrait windows. With an empty caption the photo uses the full content area. Both content tracks have bounded sizes, and the reading window clips the moving text. Short captions are centered vertically and stay still. Paragraph breaks and long unbroken words wrap within the text track.

[playTvCaption](../kiosk/static/js/tv_caption.js) measures the overflow after wrapping. The first lines hold for two seconds, then the text moves once at a duration of 60 seconds per 130 words. The fully visible last lines hold for at least three seconds. A 100-word caption takes approximately 51 seconds. Resize, orientation, and fullscreen changes remeasure the overflow at the current reading progress. [Android TV layout guidance](https://developer.android.com/training/tv/playback/compose/layouts) · [Roll timing](https://helpx.adobe.com/premiere/desktop/add-text-images/insert-images-and-graphics/create-credit-rolls.html)

[advanceTvWhenReady](../kiosk/static/js/tv.js) waits for both clocks. A regular photo uses the configured TV interval, or ten seconds by default. A story uses the saved duration of each frame, with five seconds as the default. It holds the last frame if the caption needs more time. The finished caption holds its last lines while any story frames remain. The kiosk's reading limits in [post_timing.js](../kiosk/static/js/post_timing.js) apply to the feed. A snapshot that updates another post preserves the active photo, caption progress, and audio. Changes to the current text restart its reading timer, and changes to the current media restart its media timer.

The TV uses the device volume controls. When autoplay is allowed, the story plays its saved MP3 excerpt after any configured delay. An excerpt plays once or repeats within the frame sequence according to its saved setting. Frame changes keep the audio running, and the end of the last frame stops sound even if the caption is still moving. A TV playlist with one story starts the next cycle at the first photo and the start of the excerpt, applying the delay again. Moving to another post releases the previous audio. Browser autoplay rejection leaves the story silent and both clocks running. The kiosk speaker supports a gesture-based retry. [Chrome autoplay policy](https://developer.chrome.com/blog/autoplay) · [TV walkthrough](TESTING.md#tv-photos-and-caption-playback)

## From save to display

Event, tag and settings mutations advance the same content version in their SQLite transaction. [watchDisplay](../kiosk/static/js/display_poll.js) retains the last valid snapshot and uses a randomized delay for refreshes. The feed keeps the current post ID across reorder and filter changes when that ID is still available. Text-only and unrelated changes preserve a mounted story's position and audio. Media changes replace its player. The watchdog retries an initial failure and subsequent outages.

## Kiosk credentials

The same [controls template](../kiosk/templates/kiosk_controls.html) and script serve the home and feed. The fullscreen action uses `POST /admin/fullscreen/validate` and leaves the admin session unchanged. The admin action under settings signs in through `POST /admin/kiosk/login` and creates the standard admin session. Both use the session CSRF token and share the existing short request limits.

[kiosk_auth.py](../kiosk/core/kiosk_auth.py) persists the failed-check count and blocked-until time in SQLite by connection source address. The kiosk endpoints share a single three-attempt budget. After each group the next check waits 10 seconds, then 1, 5, 10, 30 and 60 minutes. The final delay repeats. Valid credentials reset the progression. Reloading or creating a new browser session does not clear a source's block. A malformed request, expired CSRF token or rejected rate-limit reservation does not count as a failed credential check. Different LAN source addresses have separate counters. Clients sharing an address behind a proxy or NAT share the address budget. The regular HTML admin login continues to use the standard account and source limiter. [OWASP login throttling](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#login-throttling)

## Interface text and layout

[core/i18n.py](../kiosk/core/i18n.py) loads `ru`, `en` and `de` from [translations](../kiosk/translations/). Check long text, both orientations, keyboard focus, the empty state, and a missing image. [Browser walkthrough](TESTING.md#browser-walkthrough)

The admin home, post list, global tags, diagnostics and password change share a navigation menu. System settings below Appearance use the same menu and preserve a separate save action for branding. The direct login page follows the feed's credential dialog layout and submits through the original direct login route. Each password visibility control is local to its form field. [Admin controls and logo cropping](../kiosk/features/admin/README.md#how-the-feature-is-managed-in-admin-panel)

Kiosk home scales its vertical spacing and logo to short viewports so the feed action is visible with the default text. Long titles and descriptions can wrap and scroll.

## Installation appearance

Open **Appearance** in `/admin/settings` and choose a preset under **Built-in themes**. The options are Classic, Dark, Orange, Ocean, Forest, Plum, Graphite and Sand. **Create a copy** opens a preset for editing. Saved custom themes appear under **My themes** and can be renamed, duplicated, applied or deleted. **Restore Classic** applies the original theme. Deleting the active custom theme applies Classic in the same transaction. The system title, language and icon use their own save action.

The preview uses the kiosk home, feed and TV templates and an admin sample built from the same controls. The main controls set the page background, decoration mode, accent, primary button gradient, text and font. **More colors** sets the panel and field background, secondary text, borders, links, button labels and focus. Colors must be six-digit hex values and fonts come from a fixed collection with local fallbacks. Saving keeps the selected theme in the library. Applying copies the saved palette to the installation and advances the content version. Editing a currently active theme leaves the applied snapshot in place until the next application.

[base.html](../kiosk/templates/base.html) sets the applied CSS variables before the first paint. The existing display poll updates the variables on open displays. The feed and TV keep their player and visual layout while the theme changes. The feed caption, floating controls and on-photo labels keep their high-contrast media colors. Publication previews and admin pages use the same initial palette. Settings work offline, including [appearance in the Windows launcher](LAUNCHER.md#appearance).

The editor uses 4.5:1 for normal text and 3:1 for significant borders and focus outlines when flagging colors to review. Contrast feedback is advisory when saving or applying a valid palette. The Classic decorative colors and kiosk home layout are retained. [WCAG text contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) · [WCAG non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html)
