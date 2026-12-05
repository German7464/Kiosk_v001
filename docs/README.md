# Kiosk Light v1 scenario map

Start with [AGENTS.md](../AGENTS.md) and the [branch workflow](CODEX_WORKFLOW.md).

## Task map

| Scenario | Entry point | Implementation | Verification |
| --- | --- | --- | --- |
| Open the Windows EXE, control the server, or recover administrator access | `Kiosk_v001.exe` | [Windows launcher guide](LAUNCHER.md) | `tests.test_launcher`, `tests.test_credentials` |
| Sign in and manage credentials | `/admin/login` | `login_post` and `admin_required` in [admin/routes.py](../kiosk/features/admin/routes.py) | `tests.test_credentials`, `tests.test_session_security` |
| Add, reorder, replace, or remove event photos and MP3 | New or Edit Post under `/admin/events` | [Event form](../kiosk/templates/admin_event_form.html) → `setupStoryEditor` in [admin_story_editor.js](../kiosk/static/js/admin_story_editor.js) → `save_event_form` in [admin/routes.py](../kiosk/features/admin/routes.py) → `save_event_story` in [admin/story.py](../kiosk/features/admin/story.py) | `tests.test_event_stories`, `tests.test_upload_limits` |
| Preserve saved event media after a failed upload or database save | Event form submission | `prepare_story_uploads` in [admin/story.py](../kiosk/features/admin/story.py), `media_change` in [media.py](../kiosk/core/media.py) | `tests.test_event_stories.EventStoryTests.test_failed_upload_and_database_write_leave_original_story` |
| Load updated event photos and sound | `/api/events`, `/api/events/<id>`, `/api/display` | `active_events` and `row_to_event` in [api/routes.py](../kiosk/features/api/routes.py), `read_story_media` in [database.py](../kiosk/database.py), `watchDisplay` in [display_poll.js](../kiosk/static/js/display_poll.js) | `tests.test_event_stories`, `node tests/test_tv_updates.js` |
| Swipe between photos, play a story, or switch TV cards | `/kiosk/feed`, `/tv` | `renderEvent` in [kiosk_events.js](../kiosk/static/js/kiosk_events.js), `applyTvEvent` in [tv.js](../kiosk/static/js/tv.js), shared `mountStory` in [story_player.js](../kiosk/static/js/story_player.js) | `node tests/test_story_player.js`, [device walkthrough](../kiosk/features/admin/README.md#event-stories) |
| Edit branding, language, tags, or visibility | `/admin/settings`, `/admin/tags`, `/admin/events` | [Admin reference](../kiosk/features/admin/README.md) | `tests.test_mvp_smoke`, `tests.test_upload_limits` |
| Swipe, drag, scroll, filter, reveal controls, or let the feed play automatically | `/kiosk/feed` | `trackPointer`, `finishPointer`, `settleFeed`, `showChrome`, `renderTags`, `scheduleAutoplay` in [kiosk_events.js](../kiosk/static/js/kiosk_events.js) | `node tests/test_story_player.js`, [input walkthrough](TESTING.md#feed-playback-and-input) |
| Pause on a frame or copy its playback details | `/kiosk/feed`, gear → Information | `updatePlaybackPause` in [kiosk_events.js](../kiosk/static/js/kiosk_events.js), `setPaused` and `snapshot` in [story_player.js](../kiosk/static/js/story_player.js), `createFeedInformation` in [feed_information.js](../kiosk/static/js/feed_information.js) | `node tests/test_story_player.js`, [input walkthrough](TESTING.md#feed-playback-and-input) |
| Fit a photo, blur the side areas, or continue after a media error | `/kiosk/feed`, `/tv` | `createPhotoFrame` in [photo_frame.js](../kiosk/static/js/photo_frame.js), [blur fill reference](WEB.md#fitted-photos-and-blur-fill) | Show wide, tall and square photos, then block a story photo in browser DevTools. |
| Copy the latest post context and diagnose a failed slide | **Copy diagnostics** in the launcher | `createDisplayDiagnostics` in [display_diagnostics.js](../kiosk/static/js/display_diagnostics.js), `report_display_diagnostics` in [api/routes.py](../kiosk/features/api/routes.py), `DiagnosticJournal.summary` in [diagnostics.py](../kiosk/core/diagnostics.py) | `tests.test_diagnostics`, [launcher guide](LAUNCHER.md#local-diagnostic-journal) |
| Sign in from the gear or exit fullscreen | Kiosk home or post feed | [kiosk_controls.js](../kiosk/static/js/kiosk_controls.js), `kiosk_login` and `fullscreen_validate` in [admin/routes.py](../kiosk/features/admin/routes.py) | `tests.test_request_security`, `node tests/test_kiosk_request_security.js` |
| Keep local volume and mute settings in launcher Chrome | Volume in post feed → close and reopen Chrome | `KioskBrowser.open` in [browser.py](../kiosk/launcher/browser.py), `changeSound` in [kiosk_events.js](../kiosk/static/js/kiosk_events.js) | [Chrome profile verification](LAUNCHER.md#isolated-verification) |
| Recover display updates after a network error | `/kiosk`, `/kiosk/feed`, `/tv`, `/preview` | `watchDisplay` in [display_poll.js](../kiosk/static/js/display_poll.js) | `node tests/test_tv_updates.js` |

See the [public API reference](../kiosk/features/api/README.md), [architecture](ARCHITECTURE.md), [changelog](CHANGELOG.md), and [verification history](TZ_PROGRESS.md).

See [local tests](TESTING.md), the [browser test lab](LAB.md), the [web route map](WEB.md#route-map), and [loopback performance](PERFORMANCE.md).
