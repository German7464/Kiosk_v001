# Architecture

SCREEN AXIS is one deployable Flask application with SQLite storage. The Windows launcher supervises Waitress. The admin, preview and live displays are browser routes that share templates, styles, translations and playback components.

## Entry points

| Entry | Where it goes |
| --- | --- |
| Source development | [run.py](../run.py) starts Flask. [serve.py](../serve.py) starts Waitress or the optional source launcher. |
| SCREEN AXIS Windows LAB | [screen_axis.py](../screen_axis.py) starts a supervisor and a [GUI-independent controller](../kiosk/windows_client/desktop_core.py). Isolated Qt WebEngine child processes own launcher, management and playback windows. [Windows lifecycle](../kiosk/windows_client/README.md#desktop-host) |
| Managed Windows .14 | [update_entry.py](../update_entry.py) selects the active program/data slot. The runtime starts [launcher/window.py](../kiosk/launcher/window.py) and its [Waitress worker](../kiosk/launcher/service.py), or runs a technical CLI command. |
| HTTP application | [create_app](../kiosk/app.py) configures the app, session key, SQLite, request hooks and static routes, then registers the [admin](../kiosk/features/admin/README.md) and [API](../kiosk/features/api/README.md) blueprints. Find the route, browser script and test in the [scenario map](README.md#task-map). |

## Separation rules

Keep reusable services in `kiosk/core`, database initialization and access in [database.py](../kiosk/database.py), and presentation in `kiosk/templates`, `kiosk/static` and `kiosk/translations`. The [update module](../kiosk/updates/README.md) owns slot selection, recovery and package verification.

## Data and resources

[Config](../kiosk/config.py) resolves separate writable data and bundled resource roots. Source mode uses the checkout. The development onedir build uses its executable folder for data and `_internal` for bundled resources. The managed starter leaves its permanent EXEs, `seed` and public trust sidecar in place. [Installation](../kiosk/updates/storage.py) resolves `store/active.json` to the active `store/slots/<id>/program` and `store/slots/<id>/data`. The active program's `_internal` contains templates, assets and translations.

| Relative to the writable data root | Data |
| --- | --- |
| `instance/kiosk.sqlite` | Administrator and sessions, posts, drafts, tags, settings and content versions |
| `instance/session.key` | Installation session key |
| `instance/uploads/` | Original files and private editor media |
| `kiosk/static/uploads/` | Published image and audio derivatives, served through checked media routes |
| `instance/launcher.json`, `instance/browser/`, `instance/logs/` | Windows configuration, browser profiles and diagnostics |

SQLite enables foreign keys per connection. Initialization creates missing tables and settings and closes the connection at the end of the Flask app context. For a managed installation, use the [verified recovery point](LAUNCHER.md#install-and-recover) to keep data and its program together.

## Content changes

Publication and tag handlers call `save_event_change`, which increments `content_version` and commits the same SQLite transaction. Display settings share that version counter. [watchDisplay](../kiosk/static/js/display_poll.js) compares revisions and applies committed snapshots. Drafts remain private. [Display behavior](WEB.md#from-save-to-display) and the [public API contract](../kiosk/features/api/README.md) describe the refresh and media boundaries.
