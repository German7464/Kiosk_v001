# SCREEN AXIS admin panel concepts

## Purpose

Open [workspace.html](workspace.html) directly in Chrome for the current single prototype, based on the first concept. Both sections use the same prominent group selector, two panes and one selection control. Small screens switch between the current group and the full list. The phone button opens an independent snapshot of the current workspace. The avatar offers demo roles and a separate reset command.

### Current workspace

- **Groups.** Choose an icon when creating or editing a group. The adjacent menu shows its current totals, display defaults and the site-wide management timer. The permanent Unassigned group keeps its identity. Deleting any other populated group requires a destination. Each group shows only its own posts.
- **Posts.** Create, edit and screen pairing show the integration destination and context instead of a second editor. Catalog search finds independent editions. The plus button restores a removed post to its own group or makes an independent copy elsewhere.
- **Selection and removal.** Ctrl or Command toggles an item and Shift selects a range. Removing placements keeps the catalog entry and offers undo. Permanent deletion from either pane removes selected IDs everywhere after confirmation, keeps independent copies and clears undo. Both actions support multiple selection.
- **Screens and users.** Group moves apply inherited settings. Warnings distinguish a lost connection from a reported error. The menu shows details, block or unblock for users and revocation for screens. Deleting an account keeps its posts. Protected profiles remain inspectable. Status is local sample data, never a live connection indicator for an actual machine.
- **Kiosk and TV preview.** Click a post or use its menu to open the Posts preview. In selection mode the same click toggles selection. The HTML includes Russian markup rendered from [the preview dialog](../../../kiosk/templates/admin_event_preview_modal.html), [kiosk](../../../kiosk/templates/kiosk_events.html) and [TV](../../../kiosk/templates/tv.html). The [adapter](studio/preview.js) supplies a synthetic snapshot via the frame's `srcdoc`. The prototype loads the existing [preview controller](../../../kiosk/static/js/admin_event_preview.js), player scripts and styles from the checkout. The sample stories cycle local pictures. No account or media service is needed.
- **Related files.** [Data](studio/data.js), [panes](studio/panes.js), [forms](studio/forms.js), [management](studio/management.js), [commands](studio/actions.js), [desktop styles](studio/workspace.css) and [responsive styles](studio/responsive.css) share the sample assets, model and base styles below.
- **Database, routes, APIs and content version.** No database access, application requests or version updates. All changes are local to the page and disappear on reload. The admin panel models selected tasks from `/admin/posts` and `/admin/screens`. Live publishing, authorization, delivery and the full story editor are outside the mockup.

### Integration map

These are references to the assigned working tree, including group functionality under development. The offline page never submits these requests. Resolve actual IDs inside an approved management session. Do not send sample identifiers or bypass permissions, version checks, CSRF or pairing verification.

| Intent | Existing application entry point | Integration boundary |
| --- | --- | --- |
| Create or edit | [Post routes](../../../kiosk/features/admin/routes.py) · GET `/admin/posts/create?group={group_id}` or `/admin/posts/{event_id}/edit` | Keep the editor, draft recovery, tags, media, preview, publication and delivery checks. |
| Delete a post | POST `/admin/posts/{event_id}/delete` | Check ownership, action version and draft set. Catalog-only detachment and bulk deletion need explicit product support. Hiding a post is separate. |
| Register a display | [Pairing](../../../kiosk/features/admin/enrollment.py) · GET and POST `/admin/screens/pair` | Use the approved management binding, review the code or QR and verify the resulting group. Use `move_screen` if needed. |
| Display and group configuration | [Screens](../../../kiosk/features/admin/devices.py) · GET and POST `/admin/screens` · `group`, `rename`, `defaults`, `edit`, `move_screen` | [Preferences](../../../kiosk/features/devices/preferences.py) inherit mode, language and volume together. Theme has its own override. Icons, group deletion with transfer and isolated-only feeds are design proposals. The product still supports open groups. |
| Screen status and recovery | [Device template](../../../kiosk/templates/admin_devices.html) · `/admin/screens` | Read contact, current post, applied generation, free space, transfer and error from the latest available report. Reuse `retry`, `exit_code`, `recover_display` and `revoke` with their existing confirmations. Revocation does not erase offline content. |
| Accounts and access | [Accounts](../../../kiosk/features/admin/people.py) and [group controls](../../../kiosk/templates/admin_groups.html) · POST `/admin/screens` | Reuse create, edit_account, block, unblock and delete_account, including credential, successor and role checks. Review access and transfer requests here. Never infer user presence from the account flag. |
| Management sessions | [Sessions](../../../kiosk/features/admin/personal.py) · `/admin/sessions`, `/admin/sessions/status`, `/admin/sessions/action` | The site-wide `session` action on `/admin/screens` sets 1–120 idle minutes for management only. It does not control kiosk playback. |

## Original four concepts

Compare four ways to manage a group’s display order and a common catalog on a PC, tablet or phone. These Russian prototypes use the same sample content. Their ranking is a design recommendation for routine operations, pending operator feedback.

Open [01-workspace.html](01-workspace.html) directly in Chrome. The numbered menu switches concepts. The phone button on a wide screen opens a separate narrow instance. The initials open the demo role selector and reset command. Reloading a page resets its data.

| Rank | Concept | Best task | Trade-off |
| --- | --- | --- | --- |
| 1 | [Workspace](01-workspace.html) | Verify a destination and preview while arranging its queue. | Three areas need space. The phone splits the queue and catalog into tabs. |
| 2 | [Library](02-library.html) | Find a post by its picture and assign it to the current group. | Comparing queues requires switching groups. |
| 3 | [Board](03-board.html) | Compare a few queues and copy content between groups. | More groups require horizontal scrolling. |
| 4 | [Matrix](04-matrix.html) | Audit where each material appears. | Order and preview require opening the group. A phone shows one set of group switches per material. |

## How to compare

1. Add the lunch menu to the Moscow office. Use the catalog plus button, the board’s group picker or a matrix cell. Confirm the destination and try Undo.
2. Open the item’s menu to move it up. On a PC drag the handle. Dragging to a different group adds an assignment and retains the original. The first two layouts offer explicit multi-selection, Ctrl or Command toggles and Shift ranges.
3. Preview TV and kiosk frames. Switch to games, then check the kiosk preview. Remove a placement and verify that the source remains available.
4. Filter screens to the offline device, inspect its settings and try moving it. Switch roles and compare the available controls.

## Related files

The four HTML entry points share [base styles](panel.css), [layout rules](layouts.css), [small-screen behavior](mobile.css), [sample data](model.js), [rendering](views.js), [dialogs](dialogs.js) and [input handling](controls.js). The project provides the SCREEN AXIS icon.

## Original comparison boundaries

- **Related database tables and content version**. No database calls or version updates. All changes are held in memory for the current page.
- **Related routes and API endpoints**. No Flask routes or APIs are called. The design explores tasks from `/admin/screens` and `/admin/posts`. No connection, publication or delivery receipt is simulated as a real server response.
- **Kiosk and TV modes**. Both show example frames only. Game covers illustrate a potential kiosk feature. No executable games, media playback, deployment or device changes are included.
- **Admin panel**. Roles, group settings, membership and ordering are local design examples. The catalog models references, with a separate copy on group edit. Shared preview combines open groups in sample order. Before implementation reconcile edition ownership, access control, shared ordering, drafts, publishing and receipts with the actual admin and device rules.

## Local assets

[Inter](https://github.com/rsms/inter) © 2016 The Inter Project Authors. Latin and Cyrillic variable fonts from [Fontsource](https://www.npmjs.com/package/@fontsource-variable/inter/v/5.2.6), distributed under the [SIL Open Font License](assets/LICENSE.txt).

The example photographs come from [Unsplash](https://unsplash.com/license). Source images are [city.jpg](https://images.unsplash.com/photo-1486406146926-c627a92ad1ab), [skyline.jpg](https://images.unsplash.com/photo-1513326738677-b964603b136d), [meeting.jpg](https://images.unsplash.com/photo-1524758631624-e2822e304c36), [team.jpg](https://images.unsplash.com/photo-1521737711867-e3b97375f902), [lunch.jpg](https://images.unsplash.com/photo-1512621776951-a57141f2eefd), [coffee.jpg](https://images.unsplash.com/photo-1495474472287-4d71bcdd2085), [pack.jpg](https://images.unsplash.com/photo-1586528116311-ad8dd3c8310d), [game.jpg](https://images.unsplash.com/photo-1550745165-9bc0b252726f), [forest.jpg](https://images.unsplash.com/photo-1470770841072-f978cf4d019e), [stage.jpg](https://images.unsplash.com/photo-1470229722913-7c0e2dbbafd3), [work.jpg](https://images.unsplash.com/photo-1504307651254-35680f356dfd), [mountains.jpg](https://images.unsplash.com/photo-1464822759023-fed622ff2c3b), [lights.jpg](https://images.unsplash.com/photo-1519608487953-e999c86e7455).
