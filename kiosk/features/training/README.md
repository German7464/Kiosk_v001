# Guided practice

## Purpose

Offer one course on approved management devices. Both staff and administrators use the existing post list, editor, preview and delivery workflow. The short route starts at **My first publication**. Introduction, devices, delivery, media, materials, kiosk/TV and maintenance can also be opened individually. The eight modules contain 58 steps. An administrator can finish 50 exercises and eight interactive demonstrations on a fully equipped LAB. Staff see a demonstration in place of administrator log access. Discovery, approval, changes to permissions, player exit and maintenance use safe simulations. No step requires reading a notice for credit.

## Windows onboarding

The [desktop launcher](../../windows_client/README.md#desktop-host) loads the same Driver.js, spotlight, help, settings and journal validators before a site exists. `desktop_training.js` lists five topics with 14 role-filtered steps. Appearance and window state use real UI signals. The other actions use an isolated example, including network and approval decisions. The journal distinguishes demonstration from completion. Keep the step IDs aligned with `DESKTOP_STEPS` and provide all three translations in `desktop_text.py`. Safe text changes to existing instructions can use the [signed presentation contract](../../../docs/BUILD_AND_RELEASE.md).

`desktop_lessons.py` validates the version 1 cursor, skipped steps and appearance in the private Windows profile. The launcher can open the account course through the ordinary management login. The launcher does not award publication credit or import an anonymous run into another person's record. The two sets of progress remain separate. Existing owner results, practice stores, course versioning and public display routes are unchanged.

## Related files

- `chapters/*.py` and `course.py` define the ordered chapters and steps. `routes.py` owns the catalogue and checks the outer management session.
- `storage.py` stores the cursor, deduplicates events and resolves current achievements. `practice.py` dispatches a limited set of editor requests to a separate app context. `journal.py` and `core/diagnostic_training.py` write and validate the existing diagnostic records.
- `templates/training.html`, the shared admin templates, `static/js/training_menu.js` and `training.js` implement the course. [Driver.js and its adapter](DRIVER.md) handle the active step. The adapter limits focus, pointer, keys and form submission separately from the highlight.
- `tools/training_station.py`, `training_display.py`, `training_phone.py` and `training_launcher.py` are [LAB-only helpers](../../../docs/TESTING.md#guided-practice). The normal product has no command to take devices offline.
- `appearance.py`, `training_settings.html` and `training_settings.js` implement one dialog in the catalogue and in **More**. `training_help.js` adds progressive assistance. `training_basics.js` handles introduction, receipt comparison and local recovery.
- `editor_lessons.py` and `training_editor.js` supply the editable examples, portrait and landscape artwork and original three-note audio sample. They check draft and publication changes through the shared editor. `scenarios.py`, `training_scenarios.js` and the scene preview and player scripts provide restricted device, display and service exercises.

## Related database tables and files

`store/training/<site id>/progress.sqlite` stores `runs`, historical `marks`, per-run and step-version `outcomes`, `preferences`, bounded `recent` events and `watching` receipt references separately from diagnostic retention. Source fixtures without an installation use their instance root. Marks follow the account. The cursor and exercise follow the device and run. Changing topics from a paused run preserves its example. **Start** begins a new exercise. Continuing replaces the previous ticket and binds it to the current session. A new device can resume the topic and see credit, but has to supply its own material.

The v1 account marks stay readable as a historical breakdown. Matching step versions contribute to the catalogue across runs. A new run starts with empty results of its own. Its summary counts practical completions, readings, demonstrations, skips and outstanding steps separately. A finished cursor never resumes automatically. The new style schema has its own version. Preferences use the current site, account and approved device ID, independent of the run and browser origin. Both clients read them from the site over authenticated management. Reject malformed writes and fall back to Standard for invalid stored values. Changing the appearance leaves exercise results and the live content version alone.

Exercises have a separate database, uploads and draft storage. A run owns a synthetic staff principal, grants to exactly two practice screens, settings, post drafts and editor receipts, events and post access. Normal installations use two unconnected examples. A separate LAB site can supply dedicated recipients for one designated learner. Pausing keeps the draft. Finishing removes the run's temporary drafts, their assets, internal sessions and local IndexedDB work. An explicitly published example remains available until the learner removes it. No training data is written to the live content tables.

## Related routes and API endpoints

`GET /admin/training` renders contents. Its CSRF-protected POST starts, resumes or skips. POST `/admin/training/appearance` checks or dismisses the optional offer and accepts validated settings. The scoped POST `appearance` uses the exercise ticket and derived token. Scoped GETs serve synthetic images and audio, `scenario-kiosk`, `scenario-tv` and the authorized run lookup `scenario-log`. `/admin/training/<ticket>/` scopes the editor's existing `admin/posts` endpoints, GET `sample`, GET `status` and POST `event`. The opaque ticket requires the same account, installation, approved device and management session. A derived CSRF token cannot authorize normal writes. Invalid, stale or paused tickets cannot fall back to live routes. Private media and preview URLs stay scoped. Both the Windows host and Android WebView use the existing authenticated management transport. There is no public management API.

## Content version

A practice publication changes only the exercise site's own version. The server verifies grants and both recipients, rejects shared delivery and correlates the current post version with device receipts. A later explicit answer matching the second receipt clears a pending first-publication result only for the deferred post and version. The LAB watcher can record a late receipt after the learner leaves the page. It matches the exercise site, post and version and never marks a step on behalf of the learner. Displaying an image requires checking the actual player separately. Unconnected examples support preview and report delivery as unverified. Course progress never bumps the live version.

Adding a photo hides the original Add button. On returning to the photo or an already selected story mode, the course waits for the current draft and server confirmation before advancing. Back lets the learner review the result without another upload. A pending edit keeps unrelated actions blocked until confirmation or recovery.

## Kiosk mode and TV mode

There is no prompt or lesson script on any visitor page. The exercise reuses the kiosk and TV previews and real player controls inside a scoped practice frame. If the embedded player reports a blocked audio start, the learner can explicitly enable sound. The exercise requires the real player to report playback at the chosen level with a positive time position. A demonstration of leaving the display does not invoke protected kiosk exit. Only the dedicated LAB players may receive an exercise publication. The control player gets its own material.

## Admin panel

Use **Training** in management. The initial invitation can be dismissed. **More** opens contents, appearance, skip and pause actions. Opening appearance previews changes without committing them. Save writes once. Cancel restores the prior style. Movement between steps waits for the dialog while editor saves can continue. The introduction accepts a preview change followed by cancellation. A menu change before any run is stored without inventing a run ID. A resume restores the last local cursor. The chapter list separates read, done, skipped, pending, unavailable and interrupted steps. Staff can quote the run ID. Administrators can follow its link or filter **Diagnostics** by training and run, including the filtered log export. The run ID grants no access. Server results, interface events and receipt counts are distinct. Never add form values, device names, tickets or file names to training events.

## Changing a lesson

Add a small module with a stable chapter name, integer `VERSION` and ordered `STEPS`. Register it in `course.CHAPTERS`. Reuse the page names, semantic selectors and named checks in `training.js`. For a new operation add an explicit check, recovery path and server validation before enabling it. Give every instruction and outcome ru/en/de entries. For a simulated operation use `demo` or `staff_demo`, require an observable answer and label the limits in the lesson. Add gesture hints through `training_help.js`, localized labels in `appearance.py` and bounded motion in the spotlight stylesheet. A help animation must never dispatch a click, save a value or earn practice credit.

Keep a step ID for the same intent. For a replacement, retire its old pair in `core/diagnostic_training.RETIRED_STEPS` to preserve log visibility and bump only the affected chapter version. Pin unchanged steps to their existing integer `version` in the chapter when needed. A replacement for a reading must get a new version. Missing steps resolve to the nearest surviving ordinal. Run the [course and browser checks](../../../docs/TESTING.md#guided-practice) and confirm other chapters still retain credit. Deliver these resources together in the server component.
