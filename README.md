# Kiosk_v001

Kiosk_v001 is a diploma project for a local client-server kiosk system that displays event cards on kiosks, Smart TV screens, preview screens, and an admin panel.

For the first pilot, start with the [operator guide](docs/PILOT_OPERATOR.md). Obtain the approved `Kiosk-Light-1.0.0-light.11-Windows-x64.zip` and its SHA-256 from the owner. The signed `Kiosk-Light-1.0.0-light.11.kiosk-update` is for existing compatible managed installations.

The [Windows launcher guide](docs/LAUNCHER.md) maps launcher scenarios to source and checks and covers packaging, settings, and local recovery.
The [Kiosk Light v1 scenario map](docs/README.md) links event stories and display updates to their implementation and checks.

## Technology Stack

- Python
- Flask
- SQLite
- HTML
- CSS
- JavaScript
- Pillow
- Waitress
- PyInstaller

React is not used in the first version.

## MVP Goal

The MVP provides a local Flask application with event management, kiosk and TV display modes, preview mode, admin editing tools, image processing, translations, automatic client update checks, and an EXE build.

The MVP remains the compatibility baseline. Version 2 follows [the specification](docs/TZ.md) and the selected stage recorded in [progress](docs/TZ_PROGRESS.md).

## Development Status

The MVP baseline is preserved by the annotated Git tag `v1.0.0-mvp`. Version 2 development continues on branch `v2`; version 2 is not a completed release. See [Version 2 Plan](docs/V2_PLAN.md) for priorities, validation limits, and rollback instructions.

The MVP Flask application is implemented with SQLite storage, admin management flows, public display routes, public API endpoints, image processing, translations, responsive layouts, and reusable developer smoke tests.

## Working With This Project

Use the root of Kiosk_LightVersionV1 as the only local checkout of kiosk-light-v1. [Working copy and publishing rules](docs/CODEX_WORKFLOW.md#working-copy)

Before future tasks, read:

1. [AGENTS.md](AGENTS.md)
2. [docs/TZ.md](docs/TZ.md), [progress](docs/TZ_PROGRESS.md), [current plan](docs/V2_PLAN.md), and [MVP baseline](docs/MVP_SCOPE.md)
3. The `README.md` inside the related major feature folder, when that feature exists

Do not analyze the whole repository for every task. Make the smallest useful change, stay inside the selected stage, and update progress and [docs/CHANGELOG.md](docs/CHANGELOG.md) after every stage.

## Environment

The managed release build baseline is Windows x64 and CPython 3.15.2. The earlier baseline used CPython 3.14.5. `requirements.txt` pins runtime and build dependencies. The Windows starter includes the interpreter.

Create a new environment with CPython 3.15.2. Use a different environment directory if `.venv` already contains your working installation.

```powershell
py -3.15 -c "import sys; assert sys.version_info[:3] == (3, 15, 2), sys.version"
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m compileall run.py kiosk
.\.venv\Scripts\python.exe -m PyInstaller --version
node tests/test_kiosk_request_security.js
```

Node is needed only for the JavaScript development check, not application startup. Package installation requires an available package index or a separately prepared local package source; everyday application operation does not require an index or Internet access. Do not recreate a working environment merely to run the application.

To update dependencies, select versions deliberately in a separate environment, keep all required transitive packages pinned, run `pip check`, compare installed package versions with `requirements.txt` (excluding the separately pinned pip), and repeat the complete Python/JavaScript and Flask route checks. Update the requirements and verification record together in one reviewed commit. Do not regenerate pins from an environment containing unrelated tools. Existing pins reproduce package versions, not artifact hashes or byte-identical executables. A successful PyInstaller version check does not verify an EXE build or a clean-machine installation.

## Running Locally

In the Windows build, double-click `Kiosk_v001.exe` to start the launcher, then use its **Administrator** tab to create the account. For source use or terminal operation, first create the administrator in a local interactive terminal:

```bash
python serve.py --setup-admin
Kiosk_v001_cli.exe --setup-admin
```

Use only the command matching your installation. Enter and confirm a password of 12 to 128 characters. Input is hidden; do not supply passwords as command arguments or through a pipe. This command refuses to run when accounts already exist and does not launch the server or browser.

Development mode:

```bash
python run.py
```

Waitress mode for local production-style testing:

```bash
python serve.py
```

The GUI is the operating entry point. The technical CLI binds to `0.0.0.0` by default. Use `--host 127.0.0.1` for a loopback check. After this installation proves readiness, the CLI tries the co-located `ClientKiosk.exe` if present, then a browser in its Windows installation directory or the registered default. An occupied port without Kiosk proof returns a nonzero exit code.

Disable automatic client and browser launching when you only want the server:

```bash
python serve.py --no-client
Kiosk_v001_cli.exe --no-client
```

Launcher mode for opening kiosk or TV after startup:

```bash
python serve.py --open-kiosk
python serve.py --open-tv
python serve.py --host 0.0.0.0 --open-kiosk
python serve.py --host 0.0.0.0 --open-tv
python serve.py --host 0.0.0.0 --port 5000 --open-kiosk
```

If a local server is already running on `http://127.0.0.1:<port>/api/version`, the launcher reuses it instead of starting a duplicate server.

LAN startup for phones, tablets, kiosks, and Smart TV browsers:

```bash
python serve.py --host 0.0.0.0
```

You can also bind to a specific host or port:

```bash
python serve.py --host 127.0.0.1
python serve.py --host 192.168.1.117
python serve.py --port 5000
python serve.py --host 0.0.0.0 --port 5000
```

Use `python serve.py --host 127.0.0.1` when you need local-only startup.

Waitress mode prints active local URLs for:

```text
http://127.0.0.1:5000/kiosk
http://127.0.0.1:5000/kiosk/feed
http://127.0.0.1:5000/tv
http://127.0.0.1:5000/preview
http://127.0.0.1:5000/admin/login
http://127.0.0.1:5000/api/version
```

When you start with `--host 0.0.0.0`, use the computer LAN IP address from another device, for example:

```text
http://192.168.1.117:5000/tv
```

If another device cannot connect, disable VPN, check that both devices are on the same Wi-Fi, and allow TCP port 5000 in Windows Firewall.

To reset the local admin password from the command line:

```bash
python serve.py --reset-admin-password
```

The packaged EXE supports the same reset mode:

```text
Kiosk_v001_cli.exe --reset-admin-password
```

The reset command requires a local interactive terminal, asks for a new password twice with hidden input, updates only the existing `admin` password hash and timestamp, and exits without starting the server. It does not print the password. If no accounts exist, use `--setup-admin` instead. Passwords must contain 12 to 128 characters.

Existing `admin / admin` credentials are blocked for login, administrative actions, and kiosk fullscreen unlock until replaced locally. Startup does not replace existing hashes. Other existing credentials remain unchanged. Sessions from earlier releases require a new login; changing or resetting a password invalidates all previous sessions for that account. A valid session survives server restart when credentials and the installation key remain unchanged. Browser password changes return to login.

Password setup and reset are local operations available in the launcher and the technical CLI. Administrative forms require a session CSRF token, and password checks share per-source limits (10 per username and 40 total in 60 seconds). Errors return 403 or 429. Reload stale forms or wait for the Retry-After interval. Counters reset on restart and are scoped to one server process. See the admin feature README for limits.

The technical CLI can launch `ClientKiosk.exe` next to the executable. If the client fails to start or is absent, the CLI tries a browser and prints the manual URLs.

## Building The Windows EXE

Build the Windows launcher and the technical CLI with PyInstaller:

```bash
python -m PyInstaller --noconfirm --distpath dist --workpath build/launcher Kiosk_v001.spec
```

The output folder is:

```text
dist/Kiosk_v001/
```

Start the packaged app with:

```text
dist/Kiosk_v001/Kiosk_v001.exe
```

The EXE opens the control window and starts Waitress. Keep `_internal` and both executables in the application folder. Runtime data stays outside the executable, including `instance/kiosk.sqlite`, `instance/uploads/`, and `kiosk/static/uploads/`. Use the [launcher guide](docs/LAUNCHER.md#isolated-verification) for an isolated test run.

Do not commit generated packaging or runtime data:

```text
build/
dist/
instance/
logs/
kiosk/static/uploads/
```

See [isolated data and the browser walkthrough](docs/TESTING.md) and [PC4, PC5, and Samsung lab setup](docs/LAB.md).

## Developer Smoke Tests

Run the reusable MVP smoke tests before packaging:

```bash
python -m unittest discover -s tests
```

The tests use an isolated temporary SQLite database and temporary upload folders. They do not use `instance/kiosk.sqlite`.

## Request Security Checks

```powershell
.\.venv\Scripts\python.exe -m compileall run.py kiosk
.\.venv\Scripts\python.exe -m unittest discover -s tests
node tests/test_kiosk_request_security.js
git diff --check
git status --short --branch
```

The Node command is a standalone development check for kiosk request/error behavior; Node is not an application dependency. Automated Flask checks cover forms with rendered CSRF tokens and isolated runtime data. Use Chrome through Windows-MCP only when automated tests leave browser-specific behavior unresolved.

Image safety defaults: 20 MiB per request, 16 MiB per file, 25 million pixels; see the admin feature README for configuration and error behavior. Run `python -m unittest discover -s tests` to include upload boundary and isolated Waitress HTTP checks.

## Local MVP Baseline Measurement

On Windows, with the pinned dependencies installed:

```powershell
.\.venv\Scripts\python.exe -m tools.measure_mvp_baseline
```

The fixed profile starts its own four-thread Waitress process on a free loopback port and creates a disposable database, administrator, 100 events (80 active), 20 tags, 300 assignments, and 10 seeded synthetic images. It accepts no database path or external server address. It verifies HTTP authentication, API content, generated images, and content-version advancement before measuring seven public routes (three warmups and 50 sequential samples each), then 1000 requests with ten concurrent clients. Both client and server run on this computer. HTTP clients open connections through urllib; this is not a browser or 100-device simulation.

JSON reports are stored under ignored `logs/measurements/`. Nonzero exit means a request, validation, sampling, timeout, or cleanup error; inspect the sanitized error records and any completed metrics. Requests have a ten-second timeout, and a 180-second watchdog terminates the temporary server if the scenario overruns; shutdown/cleanup can take additional time. Temporary data is removed after stopping the server. No working server or account is used. Windows process working memory is sampled every 100 ms throughout dataset preparation and measurements; its observed maximum is not a guaranteed peak. Reports contain no test passwords, cookies, installation secrets, hostnames, or server addresses.

See [MVP Baseline](docs/MVP_BASELINE.md) for the measured checkpoint, metric definitions, and limitations. The command is an opt-in developer measurement, not part of normal application startup or a release acceptance threshold.
