# Guided practice

## Purpose

Offer one course on approved management devices. Both staff and administrators use the existing post list, editor, preview and delivery workflow. The short route starts at **My first publication**. Introduction, devices, delivery, media, materials, kiosk/TV and maintenance can also be opened individually. Operation of physical controls, enrollment, changes to access, settings and updates are explanations. Reading them does not establish that the owner performed them.

## Related files

- `chapters/*.py` and `course.py` define the ordered chapters and steps. `routes.py` owns the catalogue and checks the outer management session.
- `storage.py` stores the cursor, deduplicates events and resolves current achievements. `practice.py` dispatches a limited set of editor requests to a separate app context. `journal.py` and `core/diagnostic_training.py` write and validate the existing diagnostic records.
- `templates/training.html`, the shared admin templates, `static/js/training_menu.js` and `training.js` implement the course. [Driver.js and its adapter](DRIVER.md) handle the active step. The adapter limits focus, pointer, keys and form submission separately from the highlight.
- `tools/training_station.py`, `training_display.py`, `training_phone.py` and `training_launcher.py` are [LAB-only helpers](../../../docs/TESTING.md#guided-practice). The normal product has no command to take devices offline.

## Related database tables and files

`store/training/<site id>/progress.sqlite` stores `runs`, `marks`, bounded `recent` events and `watching` receipt references separately from diagnostic retention. Source fixtures without an installation use their instance root. Marks follow the account. The cursor and exercise follow the device and run. Changing topics from a paused run preserves its example. **Start** begins a new exercise. Continuing replaces the previous ticket and binds it to the current session. A new device can resume the topic and see credit, but has to supply its own material.

Exercises have a separate database, uploads and draft storage. A run owns a synthetic staff principal, grants to exactly two practice screens, settings, post drafts and editor receipts, events and post access. Normal installations use two unconnected examples. A separate LAB site can supply dedicated recipients for one designated learner. Pausing keeps the draft. Finishing removes the run's temporary drafts, their assets, internal sessions and local IndexedDB work. An explicitly published example remains available until the learner removes it. No training data is written to the live content tables.

## Related routes and API endpoints

`GET /admin/training` renders contents. Its CSRF-protected POST starts, resumes or skips. `/admin/training/<ticket>/` scopes the editor's existing `admin/posts` endpoints, GET `sample`, GET `status` and POST `event`. The opaque ticket requires the same account, installation, approved device and management session. A derived CSRF token cannot authorize normal writes. Invalid, stale or paused tickets cannot fall back to live routes. Private media and preview URLs stay scoped. Both the Windows host and Android WebView use the existing authenticated management transport. There is no public management API.

## Content version

A practice publication changes only the exercise site's own version. The server verifies grants and both recipients, rejects shared delivery and correlates the current post version with device receipts. The LAB watcher can record a late receipt after the learner leaves the page. It matches the exercise site, post and version and never marks a step on behalf of the learner. Displaying an image requires checking the actual player separately. Unconnected examples support preview and report delivery as unverified. Course progress never bumps the live version.

Adding a photo hides the original Add button. On returning to the photo or an already selected story mode, the course waits for the current draft and server confirmation before advancing. Back lets the learner review the result without another upload. A pending edit keeps unrelated actions blocked until confirmation or recovery.

## Kiosk mode and TV mode

There is no prompt or lesson script on any visitor page. The exercise reuses the kiosk and TV previews. Only the dedicated LAB players may receive an exercise publication. The control player gets its own material.

## Admin panel

Use **Training** in management. **More** opens contents, skip and pause actions. A resume restores the last local cursor. The chapter list separates read, done, skipped, pending, unavailable and interrupted steps. Staff can quote the run ID. Administrators can follow its link or filter **Diagnostics** by training and run, including the filtered log export. The run ID grants no access. Server results, interface events and receipt counts are distinct. Never add form values, device names, tickets or file names to training events.

## Changing a lesson

Add a small module with a stable chapter name, integer `VERSION` and ordered `STEPS`. Register it in `course.CHAPTERS`. Reuse the page names, semantic selectors and named checks in `training.js`. For a new operation add an explicit check, recovery path and server validation before enabling it. Give every instruction and outcome ru/en/de entries. Use `read` for explanations.

Keep a step ID for the same intent. For a replacement, retire its old pair in `core/diagnostic_training.RETIRED_STEPS` to preserve log visibility and bump only the affected chapter version. Missing steps resolve to the nearest surviving ordinal. Run the [course and browser checks](../../../docs/TESTING.md#guided-practice) and confirm other chapters still retain credit. Deliver these resources together in the server component.
