# Project Instructions for Codex

## Project goal

Build a local client-server kiosk system for displaying event cards on kiosks, Smart TV, preview screens, and an admin panel.

Preserve the MVP as the compatibility baseline. Version 2 work follows docs/TZ.md and the explicitly selected stage; approval of the specification does not authorize all stages at once.

## Technology stack

Use:
- Python
- Flask
- SQLite
- HTML
- CSS
- JavaScript
- Pillow
- Waitress
- PyInstaller

Do not use React in the first version.

## Code style

Do not write comments inside code files.

Use clear names for functions, classes, variables, modules, and files instead of comments.

Do not create one large app.py file.

Do not mix HTML, business logic, and database logic.

Do not place CSS inside HTML.

Do not place JavaScript inside HTML unless it is absolutely minimal.

Do not duplicate logic between kiosk, TV, preview, and admin modes.

Do not hardcode absolute paths.

## Documentation rule

For every major feature module, create or update one README.md file in the related feature folder.

Do not create separate README.md files for individual functions, small helpers, minor internal changes, or bug fixes.

If a change affects an existing feature module, update that module's README.md instead of creating a new documentation file.

Documentation must be written in English.

Each feature README.md must include:
- Purpose
- Related files
- Related database tables
- Related routes
- Related API endpoints
- How the feature updates content version
- How the feature is shown in kiosk mode
- How the feature is shown in TV mode
- How the feature is managed in admin panel

Update docs/CHANGELOG.md after every completed task.

## Token-saving workflow

Before editing code:
1. Read AGENTS.md.
2. Read docs/TZ.md and docs/TZ_PROGRESS.md.
3. Read docs/V2_PLAN.md and docs/MVP_SCOPE.md for stage scope and compatibility.
4. Read only the README.md of the feature being changed.
5. Do not analyze the whole repository unless explicitly asked.

For each task:
1. State the files that will be changed.
2. Make the smallest possible change.
3. Do not refactor unrelated code.
4. Do not add new dependencies unless necessary.
5. Update related README.md files only for major feature module changes.
6. Update docs/TZ_PROGRESS.md and docs/CHANGELOG.md after every completed stage. Record requirement references, evidence, limitations, unresolved decisions, and the next step. Do not mark an entire requirement verified from partial checks.
7. Provide commands to run and test the change.

## MVP boundaries

The first version must include:
- local server startup
- /kiosk
- /kiosk/events
- /tv
- /preview
- /admin
- event CRUD
- tag management
- system title editing
- icon editing
- image upload
- image compression with Pillow
- SQLite database
- /api/version auto-update
- random delay protection against simultaneous client refresh
- interface translations
- visual style based on the prototype
- EXE build

Do not implement in MVP:
- automatic event translation
- separate event cards per language
- complex user roles
- cloud server
- internet publishing
- mobile app
- React frontend
- mandatory WebSocket
- view statistics
- backup system
- QR codes
- weather
- gallery
- news
- schedule
- ticker

## Communication language

When communicating with the user, answer in Russian.

Project documentation, file names, code identifiers, commit messages, and README files must remain in English.

## Git and checkpoints

The owner grants standing permission for ordinary commits and pushes for assigned tasks on `origin/kiosk-light-v1`. An owner grant can extend this permission to another exact remote and branch. Check the Git root, metadata location, branch, HEAD, index, worktree and upstream before editing. When contributors share a branch, assign one owner to integrate and publish. Publish meaningful checkpoints as work progresses and the verified result before closing the task. Follow the [Git workflow](docs/CODEX_WORKFLOW.md#git-rules) for full-range review, remote SHA verification and rollback.

## Testing and report rules

After each implementation step, run required technical checks.

Use:
- python -m compileall run.py kiosk
- Flask test client checks for affected routes
- git status

Do not use in-app browser checks.
Do not try to open pages through iab.
Prioritize automated tests and Flask test client checks; perform them independently. Use Windows-MCP with Google Chrome only when remaining browser behavior needs practical verification. Use isolated test data and never change working credentials for a test. Record unavailable physical-device checks as pending.

After each implementation step, include in the final report:
- Changed files
- Technical checks and results
- Flask test client status codes
- Git status
- Local commit SHA and message, confirmed GitHub branch SHA, and the precise cause of any publication blocker
- Manual visual check URLs for affected pages
