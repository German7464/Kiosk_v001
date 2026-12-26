# Training spotlight

The management pages load [Driver.js 1.14.0](https://github.com/nilbuild/driver.js/releases/tag/1.14.0)
locally. The version was checked against the [configuration reference](https://driverjs.com/docs/configuration),
the distributed declarations and the implementation in `dist/driver.js.mjs`.
The [npm tarball](https://registry.npmjs.org/driver.js/-/driver.js-1.14.0.tgz)
had SHA-256 `e4f1149ac943492ab6666bf1068fd67c8249112d8187cfeea20fad72b3b19ac7`.
Its SHA-512 matched the integrity field from the [registry](https://registry.npmjs.org/driver.js/1.14.0).

| Unmodified npm entry | Local file under kiosk/static | SHA-256 |
| --- | --- | --- |
| package/dist/driver.js.iife.js | js/driver.js | `9ef0eb2b57694145f881c225e61c988df73c03da36f3b2b176de744c17cf1e0d` |
| package/dist/driver.css | css/driver.css | `9b47907a54c7629054ff09e5fbb7bcd139d672f69efd39df47862f337a3f9a9e` |
| package/license | [js/vendor/driver-1.14.0.LICENSE](../../static/js/vendor/driver-1.14.0.LICENSE) | `ec3ce3a08736fefd6a03a6d5b52b0705e6919fe06de9d7bd3fb63dcfb492d76d` |

Keep the MIT notice with the shipped resources. Use the existing server resource
inventory in `tools/build_display_lab.py`. The signed player pages for kiosk
and TV do not need a management tour.

## Adapter

Load `driver.css` and `training_spotlight.css`, then `driver.js` and
`training_spotlight.js`. For one resolved step call
`TrainingSpotlight.show({targets, anchor, card, onLost, onExit})`.
Keep the returned cleanup function. Call it when pausing, replacing or
leaving the step. The adapter starts one Driver step and attaches the supplied
card as a DOM node to its popover. It disables library navigation so only
the course can advance after checking the result. The application supplies
translations and control handlers. A null anchor centers an explanation.
Use an anchor inside the open dialog for preview and crop actions.

Choose the anchor for visibility and pass each permitted control separately
in `targets`. Include the actual file input with its visible picker button.
Avoid entire forms, dialogs and fieldsets in the interaction list. Associated
labels of individual inputs and the card participate automatically. Driver
handles the cutout and initial placement. The adapter limits the card to
the visible viewport, enforces input, focus and explicit submit boundaries
and restores the page on teardown. Server authorization remains mandatory.
If startup throws or `onLost` runs, resolve the current step again or offer
recovery. Escape invokes `onExit`.

Run the isolated interaction check from the assigned checkout with
`python -B -m tools.browser_checks --scenario smoke --script tests/training_spotlight.cjs`.
The fixture exercises mouse, touch emulation, keyboard, native forms and
dialogs, file cancellation, nested scrolling, removal and the fallback
without native inert. The emulated viewport check cannot establish WebView
or physical keyboard behavior on a phone.

## Personal appearance and help

The contents and active lesson use one native dialog in `training_settings.html`.
The outer authenticated management session supplies `appearance.PRESETS`,
validated version 1 preferences and translated strings. The menu POST and
the ticket-scoped POST write to the same installation, account and device
row in the progression ledger. No live setting, content version or browser
origin determines this preference. An incompatible schema, unknown field
or invalid value restores the standard preset on read.

The dialog previews a draft and only commits after an acknowledged save.
Cancel rolls back the preview. The current Driver instance stays mounted.
The [configuration API](https://driverjs.com/docs/configuration) and
`refresh()` adjust padding, while the path opacity is updated in place
because the bundled implementation sets it when creating its SVG.
Only that path dims the lesson. At zero with the frame off, a dashed
marker remains. The adapter positions the arrow using the final fitted
popover and target rectangles. In compact layouts the inline sample shows
the same values. Keep `TrainingSettings.whenClosed()` ahead of automatic
navigation while allowing existing server writes to settle.

`TrainingHelp.watch` binds to the current step's AbortSignal. It schedules
an extra cue, a direction and a replayable gesture. A step may supply a
`gesture` of `click`, `type`, `slide`, `drag`, `crop` or `pick` to override
the semantic defaults. Provide the localized action in `appearance.py`
when adding a new gesture. Keep it pointer-transparent and bounded,
without synthetic input, progress writes or motion when reduced motion
is requested. Hint and demonstration events are distinct from completion.

Use `python -B -m unittest tests.test_training_appearance` and
`python -B -m tools.browser_checks --scenario smoke --script tests/training_settings.cjs`
for schema validation and a disposable Chrome fixture with screenshots.
The latter simulates the preference endpoint. Confirm saving and reloading
on the [integrated station](../../../docs/TESTING.md#guided-practice) separately.
