# Architecture

## Approach

Kiosk_v001 is planned as a modular monolith. The application should stay in one deployable Flask project while keeping routes, business logic, database access, templates, static files, and translations separated.

## Planned Folder Structure

```text
kiosk/
  app.py
  config.py
  extensions.py
  database.py
  core/
  features/
  templates/
  static/
  translations/
instance/
logs/
docs/
requirements.txt
run.py
```

## Separation Rules

- `core` contains application setup, configuration, server startup helpers, and shared utilities.
- `features` contains major feature modules. Each major feature module has one `README.md`.
- `templates` contains HTML templates only.
- `static` contains CSS, JavaScript, uploaded public assets, and interface assets.
- `database.py` contains database connection and initialization helpers when SQLite work begins.
- `instance` contains local runtime data such as the SQLite database when database work begins.
- `logs` contains local application logs when logging work begins.
- `translations` contains interface translation files.
- Business logic must not be placed inside templates.
- Database logic must not be mixed with routes.
- Kiosk, TV, preview, and admin modes should reuse shared logic where possible.

## Entry points

- [run.py](../run.py) creates the Flask app and starts its development server.
- [serve.py](../serve.py) parses the CLI. [server.py](../kiosk/server.py) starts Waitress with the request body limit. Use `--no-client` for a server-only launch.
- [app.py](../kiosk/app.py) defines `create_app`. It loads `Config` and overrides, prepares session security and SQLite, installs request hooks and registers the Admin and API blueprints. The factory also defines the public screen and static routes.

Follow the owner of the input from the [Admin](../kiosk/features/admin/README.md), [public API](../kiosk/features/api/README.md) or [web route map](WEB.md#route-map) before changing behavior.

## Data and resources

| Data | Owner and default path |
| --- | --- |
| Accounts, event cards, tags and settings | `instance/kiosk.sqlite` |
| Installation session key | `instance/session.key` |
| Original images, audio and icons | `instance/uploads/original/` |
| Public image derivatives | `kiosk/static/uploads/`, served under `/static/uploads/` |
| Templates, bundled CSS and JavaScript, and locale data | `kiosk/templates/`, `kiosk/static/` and `kiosk/translations/` under the resource root |

[Config](../kiosk/config.py) resolves both roots. In source mode they point to the workspace. In the packaged program, the executable directory holds writable state and the bundled resource directory supplies templates, assets and translations.

[database.py](../kiosk/database.py) defines `users`, `events`, `tags`, `event_tags`, `settings` and `content_versions`. It enables SQLite foreign keys on each connection. Initialization creates missing tables and seeds settings. The connection is closed at the end of the Flask app context.

## Content changes

Event and tag handlers call `save_event_change`, which increments `content_version` and commits the same SQLite transaction. Settings use the same version counter. The public API reads the committed revision and the browser polls for changes. Preserve that transaction boundary and existing data compatibility when changing writes.

For a consistent local copy, stop writes and preserve the database with its matching original and derivative media. Keep the session key protected. Check restarts or recovery on [disposable data](TESTING.md#isolated-data).
