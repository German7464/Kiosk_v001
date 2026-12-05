# Server and browser checks

## Running checks

From the workspace root with the [local environment](../README.md#environment), run the Python suite and the standalone Node scripts.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
node tests/test_kiosk_request_security.js
node tests/test_tv_updates.js
node tests/test_story_player.js
```

For a focused run, give unittest qualified test names. In a Git checkout, apply `git diff --check` to the files in scope.

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_mvp_smoke tests.test_upload_limits
```

| Area | Focused checks |
| --- | --- |
| Startup, routes, cards, tags, settings | `tests.test_mvp_smoke` |
| Account setup, password reset and sessions | `tests.test_credentials`, `tests.test_session_security` |
| CSRF, throttling and kiosk unlock | `tests.test_request_security`, `test_kiosk_request_security.js` |
| File, image, form and request limits | `tests.test_upload_limits` |
| Feed gestures, timer, filters and active story continuity | `test_story_player.js`, target Chrome touch-input walkthrough |
| Slideshow changes, hiding posts and empty-state recovery | `test_tv_updates.js` |
| Benchmark reporting and cleanup | `tests.test_baseline_measurement` |

## Isolated data

Reuse the temporary app configuration in [test_mvp_smoke.py](../tests/test_mvp_smoke.py). Put the database, private and public uploads, and instance directory under a disposable root. `BASE_DIR` and `STATIC_FOLDER` must match the test files' layout. [BrowserClient](../tests/browser_client.py) reads a rendered session token for normal Flask test submissions. Use a raw test client to check that a missing token is rejected.

For visual checks use a synthetic JPG or PNG from [the local fixtures](../upload-test-data/_info/README.md). The [geometry and orientation patterns](../upload-test-data/display_patterns/_info/README.md) help check image scaling and portrait display.

## Browser walkthrough

For a run on PC4, PC5 or the Samsung phone, use the [browser test lab guide](LAB.md) to identify the target and confirm network or USB access.

1. Start a disposable server and open the kiosk cards and TV pages before editing.
2. On the Admin event form create a hidden card, attach an image and assign a tag. Confirm preview shows the image and the public API omits the card.
3. Make the card active. Observe a new version, the public card and its image, then verify both open pages update without manual reload.
4. Add a second card for slideshow work. Check one transition, then hide a card and verify the corresponding display change.
5. Check the targeted error or empty state and record the result with the viewport and browser used.

Report what each check established. Flask route results describe HTTP and application state, script tests cover browser logic in fixtures, and a real browser run establishes visible behavior. For documentation-only changes verify links, routes, symbols and runnable commands. [Task map](README.md#task-map)
