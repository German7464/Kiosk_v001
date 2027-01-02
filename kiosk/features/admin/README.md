# Admin Feature

## Management appearance

The [management components](../../static/css/admin_sections.css) style account and session actions, tag editing, diagnostic reports and related forms. Tag search distinguishes an empty directory from zero matches. [Diagnostic filters](../../static/js/admin_filters.js) start collapsed in narrow panels unless extra criteria are active. The server still handles filtering, pagination and downloads.

The content and team views use the site palette. The workspace records which fields differ from SCREEN AXIS so the original panel shades remain intact for unchanged fields. The [inert panel sample](../../templates/admin_panel_sample.html) uses the same stylesheet with synthetic data. Changing the draft palette updates the selected preview. Applying a theme uses the existing settings transaction and version rules.

## Content and tools panel

Management opens the account home at `/admin`. The [shared sidebar](../../static/js/admin_sidebar.js) remembers the collapsed desktop state locally. At 820 CSS pixels and below it starts closed without overwriting the desktop preference. Escape closes the profile first and then collapses the menu. The launcher publication shortcuts still target the panel and editor directly. On new sites the [panel](../../templates/content_panel.html) opens at `/admin/posts`. Administrators can switch to `/admin/screens`. [The controller](../../static/js/content_panel.js) uses the [panel styles](../../static/css/content_panel.css), the existing editor and the protected TV and kiosk preview. The profile shows the login and role. Its dropdown is the only sidebar location for Profile management and Devices and sessions, including unread counts. Administrators can still reach recovery, credential generation, device access and ownership transfer through Screen service on a device in Screens and users.

[Workspace operations](workspace.py) read the authorized catalog through GET `/admin/workspace/status` without extending the idle session. POST `/admin/workspace/action` accepts a CSRF-protected JSON command with a snapshot revision. The server rechecks the actor, group, objects and revision inside one write transaction. A stale selection returns 409. Screen and user forms reuse POST `/admin/screens` with a workspace revision. New users and screens default to group 0 for administrators. Staff pairing uses the current work group from the database, regardless of submitted group.

A post has an owning group, an independent event ID and a shared initial edition ID. Only published posts are visible across groups to staff. Hiding keeps the row in its group. Detaching removes it from playback and preserves the catalog record. Restoring to its own group keeps its ID. Copying elsewhere preserves referenced media and allocates an independent ID. Permanent deletion retires the selected records and drafts. The player keeps independent copies. Each workspace command uses one content-version transaction. Group deletion transfers members and materials before removing the source. Site-wide management timeout and account changes use existing session rules.

## Group management

On grouped sites, open the panel from Management inside a bound client. Add screen uses `/admin/screens/pair`. Account management links to `/admin/sessions` and `/admin/sessions/pair`. [Personal sessions](personal.py) track lock state, notices and revocation by login and device. The status route does not count as activity. A password-only resume requires an existing locked session, unchanged credentials and valid device admission. Switching discards that local session.

The panel at `/admin/screens` uses [people.py](people.py) and [admin_groups.html](../../templates/admin_groups.html). System administrators manage all roles. Administrators manage ordinary users, screens, published material and groups. Ownership transfer requires another active system administrator. Password generation records only a digest. The local owner can review an existing restricted site at `/admin/screens/review`.

[Publications](publications.py) expose published versions for copying across groups. Save a separate hidden placement or publish the copy. Media references survive deletion of either placement. [Conflicts](conflicts.py) keep concurrent drafts for explicit recovery. A group selection carries the policy revision and the post version. Editing preserves placement and author. Publishing records the last editor. Only administrators grant a browser version, change common ordering or manage the tag directory. Staff can associate existing tags. The legacy recipient workflow below applies before transition. Draft saves leave playback unchanged. See [delivery](../devices/README.md#group-feeds).

## Purpose

Provides admin authentication, posts, stories, tags, system branding, language selection and installation-wide appearance.

After an unsuccessful sign-in the site language is used for the inline error. The form shows only the submitted login on that response, focuses the empty masked password field and gives no indication whether that account exists. A fresh visit clears both fields.

Approved management sessions also expose [guided practice](../training/README.md). Practice reuses the post views in a separate request context and keeps editor recovery separate from live drafts.

The post editor labels the basic photo or text mode and the timed story with music. A single TV target opens the TV preview. Select the destination itself, not just the type filter. A draft can have no targets. A rejected photo or MP3 leaves the previous media and fields available for correction. A lost response instead keeps the operation ID for reconciliation. The publish result links to the delivery report, where a screen acknowledgement can be checked separately.

A pending delivery in [the editor](../../templates/admin_event_form.html) loads [admin_delivery.js](../../static/js/admin_delivery.js). This updates only the count for the published revision while the editor is visible. Editing and autosaving do not change the published recipients. The first request runs after four seconds and the delay grows to thirty seconds. Stop on completion, revoked access, a different revision or a changed recipient count. Transient errors keep the last count and retry. The full [screen status](../devices/README.md#delivery-confirmation) remains available. Changing a published post immediately hides the earlier confirmation and displays the unpublished state. A reopened draft starts with the same warning, even before JavaScript starts. A late receipt still refers to the published version and cannot mark an edit as sent. A lost publish response keeps its separate verification path.

An administrator can search for a tag in **Tags and order**. An unmatched name exposes **Create and select tag**. This changes the shared tag list immediately, selects the tag, then saves the draft. Staff can assign available tags. Practice and staff cannot create tags inline. POST `/admin/tags/create` requires the existing administrator session and CSRF check. An explicit editor selection with JSON response returns the existing tag on a retry of the same name. Only a new tag increases the content version.

`admin_removal.js` opens a shared confirmation with the selected post or tag, the consequences and focus on **Cancel**. Hiding keeps the post. Deleting a post also deletes its drafts. Deleting a tag detaches it from posts. The current forms carry their viewed version. Post removal also compares a digest of current draft revisions under the write lock. Stale confirmations return 409 with a link back to the current list. These refusals leave the content version unchanged.

## Related Files

- `admin_maintenance.html`, `admin_maintenance.js` and `admin_editor_recovery.js` coordinate the update modal and per-tab IndexedDB recovery.
- `editor_receipts.py` records draft and publish outcomes transactionally in the `settings` namespace `editor-operation:` for 30 days. The authenticated `GET /admin/posts/<id>/result/<operation>` matches the administrator, post and operation. It does not replay a mutation or increment the content version.

Local editor copies contain the draft model and selected media files. Their keys scope access to this installation, administrator, post and browser tab. Recovery checks the original draft and published-post versions and keeps divergent copies available for download. Reopening offers recovery without publishing or uploading automatically.

If a draft, upload or publication reply is lost, the editor automatically looks up the original operation once and checks its kind and post. A recorded publication opens the saved result. A recorded draft uses the matching revision. While the outcome is uncertain, the editor offers **Check result** and blocks repeat submissions. An empty receipt leaves the local work available for an explicit retry. The [browser checks](../../../tools/browser_checks/editor-recovery.cjs) exercise this behavior over both direct and approved management connections.

- `kiosk/features/admin/routes.py`
- `kiosk/features/admin/logo.py`, `kiosk/static/js/admin_logo.js`, `kiosk/static/css/admin_logo.css`
- `kiosk/templates/admin_workspace.html`, `kiosk/templates/admin_navigation.html`, `kiosk/static/css/admin_workspace.css`
- `kiosk/static/js/admin_display_navigation.js`, `kiosk/static/js/admin_password.js`
- `kiosk/features/admin/story.py`
- `kiosk/features/admin/drafts.py`
- `kiosk/core/story_audio.py`
- `kiosk/static/js/admin_story_editor.js`
- `kiosk/static/js/admin_story_timeline.js`
- `kiosk/static/js/story_player.js`
- `kiosk/features/admin/__init__.py`
- `kiosk/templates/admin_home.html`
- `kiosk/templates/admin_login.html`
- `kiosk/templates/admin_password_field.html`
- `kiosk/templates/admin_events.html`
- `kiosk/templates/admin_event_form.html`
- `kiosk/templates/admin_event_preview_modal.html`
- `kiosk/templates/admin_tags.html`
- `kiosk/templates/admin_tag_form.html`
- `kiosk/templates/admin_event_tags.html`
- `kiosk/templates/admin_settings.html`
- `kiosk/features/admin/appearance.py`, `kiosk/core/appearance.py`
- `kiosk/templates/appearance_editor.html`, `kiosk/templates/kiosk_home.html`, `kiosk/templates/kiosk_events.html`, `kiosk/templates/tv.html`, `kiosk/templates/admin_home.html`, `kiosk/templates/admin_workspace.html`
- `kiosk/static/js/appearance.js`, `kiosk/static/js/appearance_editor.js`, `kiosk/static/css/appearance_editor.css`
- `kiosk/templates/kiosk_home.html`
- `kiosk/core/images.py`
- `kiosk/core/i18n.py`
- `kiosk/core/security.py`
- `kiosk/core/credentials.py`
- `kiosk/core/request_security.py`
- `kiosk/templates/admin_security_error.html`
- `kiosk/server.py`
- `serve.py`
- `kiosk/database.py`
- `kiosk/app.py`
- `kiosk/static/img/screen-axis.png` and `kiosk/static/img/screen-axis.ico`
- `kiosk/static/js/admin_event_preview.js`
- `kiosk/static/js/admin_frame_crop.js`
- `kiosk/static/js/vendor/cropper-1.7.0.min.js` and its MIT license
- `kiosk/static/js/vendor/interact-1.10.27.min.js` and its MIT license
- `kiosk/static/css/cropper-1.7.0.min.css`
- `kiosk/static/js/admin_audio_editor.js`
- `kiosk/static/css/post_editor.css`
- `kiosk/static/js/admin_flash.js`
- `kiosk/static/js/kiosk_home.js`
- `kiosk/translations/ru.json`
- `kiosk/translations/en.json`
- `kiosk/translations/de.json`

## Related Database Tables

- `admin_sessions` holds revocable administrator session IDs and their issue and activity times.

- `users`
- `events`
- `tags`
- `event_tags`
- `event_story_slides`, `event_story_audio`
- `post_drafts`, `post_presentation`
- `settings`
- `appearance_themes`
- `content_versions`

## Related Routes

- `GET /admin`
- `GET /admin/login`
- `POST /admin/login`
- `POST /admin/logout` signs out the current session. An optional destination must match the kiosk home, live feed or TV route. The display dialog requests a 204 confirmation before navigating.
- `GET /admin/password/change` redirects to `/admin#account`.
- `POST /admin/password/change` checks the current password and requires `action=username` or `action=password`. It changes only the requested credential.
- `POST /admin/fullscreen/validate`
- `GET /admin/posts`
- `GET /admin/posts/create`
- `POST /admin/posts/create`
- `GET /admin/posts/<id>/edit`
- `POST /admin/posts/<id>/edit`
- `POST /admin/posts/<id>/delete`
- `POST /admin/posts/<id>/toggle`
- `POST /admin/posts/<id>/move`
- `POST /admin/posts/<id>/draft` and `/draft/discard`
- `GET /admin/posts/<id>/draft/media/<source>/<variant>`
- `GET /admin/posts/<id>/preview/<kiosk|tv>`
- `POST /admin/posts/<id>/publish`
- `GET /admin/tags`
- `POST /admin/tags/create`
- `GET /admin/tags/<id>/edit`
- `POST /admin/tags/<id>/edit`
- `POST /admin/tags/<id>/delete`
- `GET /admin/posts/<id>/tags`
- `POST /admin/posts/<id>/tags`
- `GET /admin/settings`
- `POST /admin/settings`
- `GET /admin/settings/logo/original`
- `POST /admin/settings/appearance`
- `GET /admin/settings/appearance/preview/<home|kiosk|tv|admin|panel>`

## Related API Endpoints

The public `GET /api/version` and `GET /api/display` provide the applied palette. The theme editor's JSON POST requires administrator authentication and the session's `X-CSRF-Token`.

- `GET /api/display?screen=kiosk` and `GET /api/display?screen=tv`
- `GET /api/events` and `GET /api/events/<id>`

## How the Feature Updates Content Version

Publishing, deleting, hiding, showing or moving a post increments `settings.content_version` and inserts a row into `content_versions`. Draft operations and previews leave the public version unchanged. Tag and system settings actions continue to increment the version. Applying a different appearance, including deleting an active custom theme, advances the version in the same transaction. Saving or renaming a theme leaves the applied snapshot and content version intact.

## How the Feature Is Shown in Kiosk Mode

Kiosk mode receives published posts assigned to the kiosk, optimized kiosk images, and assigned tags through its display snapshot. The kiosk home uses the saved title, label, heading, description, icon and language.

## How the Feature Is Shown in TV Mode

TV mode receives published posts assigned to TV and optimized TV images through its display snapshot. The TV screen uses the saved system title and interface language.

## How the Feature Is Managed in Admin Panel

The admin panel uses Flask session authentication. Its navigation links to Account, Posts, Tags, System settings and Diagnostics. The display links offer to keep the session or sign out before opening the selected screen. Open a post's action menu for tags, visibility, order and deletion. Edit and Preview remain visible on the row, and Create post is available in Posts. The publication editor and its player continue to use their existing layouts.

The direct login page at `/admin/login` uses its own handler and resumes supported destinations after sign-in. In **Account**, **Change username** and **Change password** open separate forms. Both request the current password and warn that a successful change requires signing in again. The server ignores password fields submitted with a rename and ignores a submitted username during a password change. Validation reopens the relevant form with feedback by the affected field. Visibility checkboxes start unchecked. Closing a form clears the entries and restores masking.

### System logo

In System settings, choose an image or use **Crop logo** on the installed logo. Drag the selection, zoom by pinching or using the controls, then apply it to the form preview. **Reset** selects the full source. **Cancel** returns to the previous selection. **Save settings** publishes the result and moves focus to the confirmation beside Save. Logo-processing errors appear in the logo section and leave the published logo in place. The authenticated source route provides an orientation-corrected PNG. Its selection coordinates are relative to the source, so the browser preview and server output use the same frame.

The `settings` table continues to reference the uploaded original and public PNG. The optional `site_icon_crop` value reopens the applied frame. Legacy logos keep working and can use their published PNG as the editing source when the original is missing. A concurrent change to the installed logo requires reopening the settings form before recropping it.

## Appearance

The theme library lives in `appearance_themes`. The built-in palettes come from `kiosk/core/appearance.py`. The applied ID and a palette snapshot are stored together under `settings.active_appearance`. The web renderer and the offline launcher use SCREEN AXIS when a valid saved selection is unavailable. Existing Classic and custom selections keep their stored palettes. Restore Classic still selects Classic. Both kiosk and TV use the palette on the first paint and update it from the display poll without remounting their player. Protected publication previews use the applied theme.

The Appearance section below System settings edits a copy of a built-in theme or a saved custom theme. Its five previews reflect the selected palette and unsaved edits. Feed and TV use a silent snapshot of the published content for their screen, with the same filtering and ordering as `GET /api/display?screen=kiosk|tv`. Reopening a tab loads a fresh snapshot. Home and Admin use the current browser viewport proportions. Admin shows the current account workspace in a read-only frame. Appearance has its own save action and updates live screens only when applied. See the [editor and display behavior](../../../docs/WEB.md#installation-appearance).

## Publication editor

Open **Posts** at `/admin/posts`, then create a post or edit an existing entry. Direct editor links resume after sign-in. The retired `/admin/events` prefix returns HTTP 404. The list identifies each published post's display assignment and marks an open draft. **Preview** on the list displays the stored publication. The editor's **Preview** saves the current draft and opens the kiosk or TV player with those changes.

A **Post** contains a single photo, text, or both. A **Story** contains one to 20 photos. Both formats show the active photo on the main stage and use the same **Edit photo** tool. A story adds two tracks below the stage, with consecutive frames on top and the optional MP3 excerpt below. Use the ruler or empty track area to scroll, the scale selector to change zoom, and the photo-track button to add several images. Drag a frame grip to see its insertion point. Pull the right handle or enter a duration between 1 and 60 seconds. Later frames move together and retain their durations. On a focused thumbnail, Left and Right select a neighbor and Alt + an arrow moves the frame. The frame panel also offers move buttons, crop, replacement, overlay text and removal. The publication caption and display targets apply to the whole post or story. Switching from story to post keeps the selected crop and rotation and asks for confirmation when other frames or story settings would be lost.

The timeline uses local MIT-licensed Interact.js 1.10.27 from npm (tarball SHA-1 `16499aba4987a5ccfdaddca7d1ba7bb1118e14d0`). Frame order, timing and audio validation use Kiosk's own model. [Interact.js snapping](https://interactjs.io/docs/snapping/) · [OpenCut Classic timeline](https://github.com/OpenCut-app/opencut-classic/blob/main/apps/web/src/timeline/components/index.tsx) · [Premiere ripple edits](https://helpx.adobe.com/premiere/desktop/edit-projects/trim-clips/perform-ripple-edits.html)

In **Edit photo**, drag the crop handles, pinch or use the mouse wheel to zoom, and use the zoom buttons or focus the canvas and use arrows, plus and minus on a keyboard. The collapsible crop panel accepts exact percentages in rotated coordinates. **Apply** updates the working photo immediately, **Cancel** returns to the previous crop, and **Reset** starts from the full, upright source. The dialog keeps the current crop across viewport changes. The editor uses MIT-licensed Cropper.js 1.7.0 from the npm release (tarball SHA-1 `5e247697c66b162a80e5f198c6eee1f374bf18ee`). The vendor assets are packaged locally. [Cropper.js demo and Photo Editor](https://fengyuanchen.github.io/cropperjs/v1/) · [Photo Editor source](https://github.com/fengyuanchen/photo-editor) · [Crop data and transforms](https://github.com/fengyuanchen/cropperjs/tree/v1#getdatarounded)

The default target for a new publication is **Kiosk and TV**. The target is independent of visibility and tags. Kiosk and TV filter the active playlist through `/api/display?screen=kiosk` and `/api/display?screen=tv` before fetching photos or audio. A post that leaves the active playlist advances to a remaining neighbor or clears the display. Changes to other posts keep the current player. The unqualified display snapshot and `/api/events` remain available for existing clients.

### Drafts and publication

Controls stay unavailable while the editor loads. A delayed retry link provides a way back if the script fails. When a short outage ends and the same authenticated server and compatible editor are ready, the connection warning closes and focus returns to the previous control. Sign-in, a changed build, an actual maintenance operation and failure to preserve edits still require their own recovery paths. A connection check never publishes or resends a draft.

Changing the display type can remove incompatible recipients. The editor calls this out before publication. On a new combined site the local management window can also show why its first selected TV has no playback receipt yet. This uses the existing delivery status and only the active authorized local management session. Remote users, lessons and other sites do not receive this hint.

The editor saves after a short pause and offers explicit **Save draft**, **Retry**, and **Discard draft**. Administrators have one new draft and one draft per existing post. Media is uploaded one file per request, so a failed item can be retried without replaying successful items in the same selection. Each request still uses the installation's existing upload limits. The editor resumes the saved draft and media after reload or server restart. Concurrent views use a revision check. If a publication changed in another editor, discard the stale draft before starting from the new version.

`post_drafts` stores the draft revision, base publication timestamp, and editing fields. Draft media lives under `instance/uploads/post-drafts/<administrator-id>/<post-id>/`, served only by authenticated draft routes. ID `0` is the new-post slot. `post_presentation` stores the display mask, format, frame settings, and audio excerpt for a publication. The cover, additional photos, original media and audio continue to use `events`, `event_story_slides`, and `event_story_audio`. Databases without presentation rows keep both-screen placement and original playback until edited.

**Publish** shows a busy indicator as soon as it is pressed and locks a second submission until the server responds. It first saves the draft, then writes the active publication, tags, media references and content version in one transaction. Editing an existing publication keeps its ID. Pillow corrects EXIF orientation before the editor receives its working source and before Flask applies the recorded quarter-turn and crop for display. The source remains available for later edits. If an older photo lacks its original, the editor uses the first available TV, kiosk or thumbnail variant as its working source. An available published variant is reused in previews when the transform is unchanged. Previously published media remains in service until a successful commit. A failed operation cleans newly generated files and retains the draft for retry. Successful publication or discard removes the associated staged assets. The previous multipart POST handlers for create and edit still exist at their new URLs for compatibility.

### Sound and real preview

The real preview starts muted. The toolbar indicates whether sound can be switched on or off, reports blocked or failed playback, and changes its expansion label when the view changes. The kiosk preview repeats a finished story so sound can still be started after its first pass. This does not change public kiosk timing or the saved device volume.

Use **Add MP3** on the empty audio lane. The original waveform appears below the photos. Select the waveform or music-track button for **Replace music**, **Remove music** and **Repeat excerpt**. Replacing the file aligns the photos with the beginning of the replacement and keeps the repeat setting.

Drag the two-headed handle to move the whole photo row along the source waveform, or type the first photo's position in seconds. Use the ruler and scale selector to locate a passage in a long file. The frame handles still reorder and resize individual photos, and the frames remain contiguous. A newly added excerpt follows the photo row automatically up to the end of the source file. The right handle on the waveform shortens the excerpt and snaps to nearby frame boundaries. Drag it to the last frame boundary to restore automatic length when the source extends that far. The displayed start, end and duration describe the selected MP3 passage. A manually shortened excerpt retains its duration when the row moves within the file. With either handle focused, Left and Right nudge by 0.1 seconds and Shift + an arrow nudges by one second.

Use **Play story**, the restart button, the ruler or the playhead to check transitions with sound. With repeat on, each repetition appears as a separate shaded section and stops at the last photo. Ten five-second photos with a 30-second excerpt show one 30-second section and one 20-second repeat. With repeat off, the second section is shown as silence. Starting playback at 38 seconds in that example seeks eight seconds into the repeated excerpt.

The existing `audio_clip` JSON stores `start`, `end`, optional `offset` and `loop` in the same format as before. An optional `fit` flag records automatic length. The published clip still has concrete source bounds. Existing trims and full-track loops open as saved. For older tracks with a delay, the photo row starts before the selected excerpt on the source scale, and the lead-in is marked as silence. Caption edits preserve the stored playback. No SQLite migration is needed.

Kiosk swipes change only the photo. Holds and Space pause the display clock and sound together. Leaving a post releases its player. TV stops audio at the final photo boundary, retains the final frame while the caption finishes, and resets both tracks on a new cycle. Photos continue through unavailable audio and blocked autoplay. [Premiere source and program monitors](https://helpx.adobe.com/premiere/desktop/get-started/source-and-program-monitor-adjustments/about-source-monitor-and-program-monitor.html)

Draft preview uses an authenticated same-origin iframe with the actual kiosk and TV templates. It has a portrait kiosk viewport, a 16:9 TV viewport and an expanded view. The admin preview toolbar can explicitly enable sound when browser policy blocks autoplay. The real TV screen still has no sound button. The iframe reads the saved draft snapshot once. It does not publish, increment the content version, use the kiosk's stored volume, or report as a display.

### Local timeline examples

Run `python -m tools.seed_story_timeline --serve` from the checkout and open `http://127.0.0.1:5081/admin/posts`. The command prompts for a demo administrator password on first use. Add `--reset-demo-password` to set the isolated demo password again. The database and copied media are under `build/story-timeline-demo`. Running the command again keeps the existing sample IDs and edits. The five samples from `upload-test-data` cover an ordinary photo post, a silent story, a 30-second story with a 5-second silent lead-in, a repeating excerpt, and a long TV caption.

The timing sample has two 15-second frames and uses seconds 70–95 of an MP3 with a five-second lead-in. It opens with the first photo at 1:05 on the source scale and the selected audio at 1:10. The second frame starts at story time 15 seconds and sound stops at 30. Use `/kiosk/feed` and `/tv` on the demo server to verify the matching published screen layouts.

## Uploaded media retention

Event and icon uploads prepare files before saving their references and the content version together in SQLite. A failed save discards the new files. A public media request requires an active publication that still references the file, or the current system icon. Hide, replace and delete withdraw that access even if a file remains on disk. A shared active reference still serves the file. The authenticated published preview and editor have protected media routes for hidden posts. Previously downloaded copies remain with their recipients. Audio playback excerpts use the published MP3.

Run `python -m tools.report_orphan_media PATH_TO_STOPPED_INSTALLATION_COPY` from the source checkout to list unreferenced generated files in JSON. The command opens SQLite in read-only mode and lists candidates without removing them. Run against a stopped or disposable copy for a stable view. Historical candidates remain available for a separate cleanup decision.

## Session Security

The **Diagnostics** entry at `/admin/diagnostics` shares the launcher's local review data. Both the selected report at `/admin/diagnostics/reports/<report_id>` and all ZIP download methods at `/admin/diagnostics/download/<kind>` require the same live administrator session as the home page. Diagnostic actions do not change the content version, posts, display order or network settings. See [retention, filtering and ZIP contents](../../../docs/LAUNCHER.md#local-diagnostic-journal).

Without an explicit `SECRET_KEY` configuration override, startup generates a cryptographically random installation key in `instance/session.key`. A complete temporary file is atomically linked into place without overwriting an existing key, including concurrent startup. The filesystem must support hard links; failures stop startup. Empty, malformed, or inaccessible keys stop startup with a sanitized error. Temporary files are removed when possible. No fallback secret is used. The ignored instance directory must remain private to the operating-system account; Windows access follows its directory ACLs.

Keep this file private and preserve it across restarts. Do not commit or publish it. Losing or replacing it invalidates sessions. The first upgrade from the shared development key requires signing in again. Explicit test keys do not create a key file. Debug mode is disabled by default. Session-key initialization does not modify database schema, password hashes, public API formats, or content version, and has no kiosk or TV UI changes. The credential increment below removes default-account creation and blocks legacy default credentials.

## Personal access and screen selection

The [management boundary](../devices/management.py) accepts only a currently approved management device in the trusted transport context. Login uses `users`, `user_roles` and `admin_sessions`. The user session also binds to the device and the current app session. Password changes end that user's sessions without modifying other users or display credentials. Legacy sites retain their local owner login. No route activates restricted access.

On an isolated schema-2 site in restricted mode the [Screens panel](devices.py) uses `GET` and CSRF-protected `POST /admin/screens`. Administrators can create a staff account, assign screens, create groups, rename screens, change kiosk or TV mode, request a retry or explicitly revoke a screen. Staff see their own posts and assigned screens. Staff cannot change system settings, other accounts, global order or grants. An administrator can manage all posts and must explicitly select public browsers to make a post public.

The [editor](../../templates/admin_event_form.html) includes a selection of named screens, their count, and shortcuts by group and platform. New personal drafts default to the current assignments. Editing keeps the previous recipients. The editor saves IDs in the draft and previews the selected list before sending. The kiosk and TV filters still limit eligible recipients. A group expands to the visible matching IDs. Later membership changes cannot add unseen recipients to the send.

The [recipient rules](../devices/recipients.py) recheck the device, account, session, ownership, publication revision, grants and active screens inside the existing publication transaction. Delivery writes `post_access` and `post_recipients` together with the story and the operation receipt. A conflict preserves the draft and the concurrent publication. An accepted publication increments the content version once. Configuration and [application receipts](../devices/receipts.py) leave it unchanged. The post list links to `/admin/screens?event=<id>` for confirmations. A screen must report applying the current authorized set. Browser views and repeated reports do not count.

The Screens panel limits a staff member's totals and details to current grants. The administrator retains the full view of eligible recipients. A retry or a settings change leaves the post version unchanged. Revoking a display also disables its linked management key. Staff account creation shares the password work limit and computes the password hash before taking the write lock.

The approved management app also exposes kiosk exit controls at `/admin/screens` on schema-2 legacy sites. Ordinary HTTP sessions cannot use this route. On the chosen kiosk, confirm the administrator password and issue a one-time [exit code](../devices/README.md#protected-kiosk-exit). Record it securely while it is visible. The page hides the code after one minute. Refresh until the screen acknowledges the code before disconnecting. A new code replaces the old one on delivery. The code works once within seven days, including offline. Consumption and expiry keep exit protection active. Issue another code and reconnect the kiosk to prepare the next exit. This action never grants management rights.

Use `python -B -m unittest tests.test_recipients tests.test_device_receipts` and `python -B -m tools.browser_checks --scenario recipients` on synthetic data. The browser check uses a managed Chrome profile and the HTTPS management transport. Add `--mobile` for a narrow emulated viewport. The [two-screen check](../devices/README.md#display-synchronization) covers the application counts and linked devices through the same editor.

## Local Administrator Setup and Credential Sessions

A new installation has no users. Use the launcher's **Administrator** tab, or run `python serve.py --setup-admin` or `Kiosk_v001_cli.exe --setup-admin` from a local terminal. The command asks for the password twice without echo, requires 12 to 128 characters, and creates `admin` only while the users table is empty. An immediate SQLite transaction serializes competing setup commands. Setup is refused once any account exists.

`--reset-admin-password` now asks for a replacement password twice without echo instead of printing a generated temporary password. It resets the existing administrator record, including after a rename, and revokes its sessions. It does not create an account or start the server or browser. Missing terminal, unsafe password input, cancellation, validation failure, and storage failures return a nonzero exit code. No password is accepted as an argument, read from a pipe, or printed. The filesystem and operating-system account remain the local authorization boundary.

Startup never replaces existing password hashes. Existing `admin/admin` is rejected by login and fullscreen validation; its administrative sessions are rejected until explicit local reset. Login pages explain missing setup or blocked default credentials in the selected interface language. Use the local Administrator tab for setup and password recovery.

### Management session and screen assignment

On a restricted site the administrator sets the site-wide inactivity limit under **Screens → Management session**. The allowed range is 1–120 minutes. The CSRF-protected session action on `POST /admin/screens` writes `settings.management_idle_minutes` and removes expired sessions, including when raising the limit. The setting does not advance content version. Staff cannot change it. The launcher and management pages share one personal session on a private Windows workstation. Public kiosk and TV pages never receive it. Issuing exit codes, restoring management access and sensitive update steps retain explicit credential checks.

Use `GET /admin/screens?assign=<device>` to open the existing-publication picker after approval or later. The CSRF-protected assign action on `POST /admin/screens` requires administrator access and the reviewed publication versions. [Recipient rules](../devices/README.md#delivery-confirmation) preserve other destinations. A stale selection returns HTTP 409. Filter results, current assignments and delivery confirmations describe separate states.

Every protected administrative request checks the current user, credential token and a server-side `admin_sessions` record. Sessions expire after 10 minutes without protected activity by default, with an absolute eight-hour ceiling. Automatic status and delivery polls do not extend idle time. Trusted input allows the next editor status request to report interaction with a CSRF token. Windows keeps no personal login on disk. The server checks both [idle and absolute expiry](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html). Sign-out revokes the record in SQLite, including copies of that session cookie. Credential changes and local reset revoke all earlier sessions. Older cookie formats require a fresh sign-in.

The session table is an additive change within managed SQLite schema 1. Credentials do not increase the content version. Existing content, media and administrator accounts are retained. Sign-out and expiry preserve local editor recovery data. Reopen the original address in the same private profile and sign in to continue the draft.

## CSRF Protection and Authentication Limits

All unsafe administrative requests, including login, logout, password change, and fullscreen validation, require the current session CSRF token. HTML POST forms submit a hidden `csrf_token`; the kiosk fullscreen fetch sends `X-CSRF-Token` from the page meta tag. Tokens are random per session and change after login/logout/password-change session clearing. Reload a stale form before retrying. Successful fullscreen JSON remains `{"success": true}`; existing unsuccessful credential JSON remains `{"success": false}`. CSRF errors return 403 and throttled checks return 429, with `success: false` and a translated `error` in fullscreen responses. Other administrative errors render a translated page. Public API JSON formats and routes are unchanged. HTML responses use `Cache-Control: no-store` so pages containing session tokens are not shared through caches. Cookies explicitly use HttpOnly and SameSite=Lax; this does not replace LAN transport protection.

Login, fullscreen validation and current-password requests share a sliding window of 10 attempts per source-address/username pair and 40 per source address in one minute. Password work for the existing account also has two concurrent slots and 30 checks per minute across sources. Excess requests return 429 with `Retry-After`. Password hashing runs outside SQLite's write lock. Invalid CSRF requests are rejected before authentication.

The limiter holds at most 2048 counter entries, prunes expired entries, and rejects new sources when full rather than evicting live counters. It uses monotonic time, reserves attempts before hashing passwords, and never stores passwords. Only the socket peer address is trusted; forwarded-address headers are ignored. Clients behind the same proxy/NAT share the source budget. Counters are local to one application process and reset on process restart; multiple server processes, distributed attackers, persistent throttling, and trusted-proxy deployment need separate design. This matches the current single-process Waitress setup and is not a claim of complete brute-force or denial-of-service protection.

These changes do not alter schema or content version. Existing passwords and media remain unchanged. Tests use real rendered tokens without disabling production protection, and exercise every administrative POST route, multipart upload, sessions, concurrency, timer expiry, bounded counters, and kiosk JavaScript error handling.

## Request and Image Limits

The default limits are `MAX_CONTENT_LENGTH` of 20 MiB per request, `MAX_UPLOAD_FILE_BYTES` of 16 MiB per image, `MAX_IMAGE_PIXELS` of 25,000,000, `MAX_FORM_PARTS` of 100 and `MAX_FORM_MEMORY_SIZE` of 256 KiB. Values are positive integer application configuration overrides; invalid values stop startup before database initialization. Multipart parser buffering can also reject a request at the form-memory bound. Text fields are additionally checked by UTF-8 byte length. Both Waitress entrypoints enforce the request-body bound before application processing; its rejection uses the standard server response.

Event images and system icons share bounded stream copying and decode JPEG, PNG and WebP uploads before generating derivatives. MP3 uploads use bounded copying and MPEG Layer III frame validation. Limits return 413 and invalid images return 400. Files rejected during processing are removed. Existing media is retained across startup.

These are owner-selected provisional image safety limits, not tested video profiles, total storage quotas, or a guarantee against aggregate memory exhaustion. Video remains unimplemented. No database schema or public API success format changes are introduced.

For isolated credentials, media and browser checks, follow the [testing guide](../../../docs/TESTING.md). See the [request controls](../../core/request_security.py) for the shared request and credential checks.

## Before retiring a browser profile

Use the original browser, profile and site address for each incomplete edit. Keep its local data and original tab until the editor has checked any pending save. Sign in again when prompted. Restore local changes, check the text, frames, photos and sound, then finish the draft or publish to the intended recipients. If a reply was lost, let the editor look up the original operation before selecting Retry. Verify the saved post or server draft in the approved application with the same account. Keep any unsaved source files and the original profile if verification fails. Browser storage belongs to its original origin. An approved application cannot pick it up automatically. Retire access only after every author has accounted for their work.

## Panel refresh and account saves

The panel polls every 15 seconds while idle. It keeps existing controls in place when the revision and visible delivery and screen states are unchanged. Account dialogs use the shared password visibility control. The server validates the administrator before hashing outside the write transaction and checks permissions and revision again inside it. A panel request to `POST /admin/screens` with `workspace_revision` and `workspace_snapshot=1` receives the updated role-scoped panel with caching disabled. Older clients can still request the acknowledgement alone.
