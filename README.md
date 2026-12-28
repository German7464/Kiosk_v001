# SCREEN AXIS

SCREEN AXIS is a local Windows-hosted server for publishing photo posts and stories to kiosk and TV browsers. Administration, editing and playback share HTML, CSS and JavaScript. The [Windows LAB client](kiosk/windows_client/README.md#desktop-host) runs them inside its own PySide6 and Qt WebEngine processes. Android retains WebView. The published .14 installer below is a different distribution. See the [modernization ledger](docs/LAUNCHER_PLAN.md) for tested builds and remaining gaps.

## Install on Windows

Open the [SCREEN AXIS 1.0.0-light.14 release](https://github.com/German7464/Kiosk_v001/releases/tag/v1.0.0-light.14). For a new installation, download `SCREEN-AXIS-1.0.0-light.14-Windows-x64.zip` and `SHA256SUMS.txt`. For an existing managed 1.0.0-light.13 installation with SQLite schema 1, use the signed `.kiosk-update` instead. See the [operator guide](docs/PILOT_OPERATOR.md) for checksums, first login, publishing, LAN access, updates and recovery.

## Develop on Windows

For client development, open the [current progress and next action](docs/PROGRESS.md), [six-stage plan](PLANS.md) and [test devices](docs/LAB.md#development-devices). The plan describes targets beyond the browser-based .14 release.

Use the [project instructions](AGENTS.md) and [scenario map](docs/README.md) to find implementation and verification for your task. See the [architecture](docs/ARCHITECTURE.md) for the application layout.

### Environment

The **.14 Windows x64** artifacts were built with **CPython 3.14.5** and **PyInstaller 6.22.3**. The .9 release used CPython 3.15.2. Use the environment recorded for the artifact you are reproducing. `requirements.txt` pins the dependencies. Operators use the bundled interpreter and do not need a developer environment.

Create a new environment with CPython 3.14.5. Run `py -0p` to find the registered interpreters. If 3.14 is absent from that list, use the full path to its installed `python.exe` for the first two commands. Choose a different environment directory if `.venv` is already in use.

```powershell
py -3.14 -c "import sys; assert sys.version_info[:3] == (3, 14, 5), sys.version"
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

When changing dependencies, compare the installed versions with `requirements.txt`, run [the full checks](docs/TESTING.md#running-checks) and record the environment and results. The pins reproduce package versions. Exact binary identity requires the release checksums.

### Running locally

Use the [isolated test commands](docs/TESTING.md#isolated-data) for checks. The commands below initialize local source data in `instance` and `kiosk/static/uploads`. For intentional first-time source setup, create the first [local administrator](kiosk/features/admin/README.md#local-administrator-setup-and-credential-sessions) from an interactive terminal, then use an available loopback port.

```powershell
.\.venv\Scripts\python.exe serve.py --setup-admin
.\.venv\Scripts\python.exe serve.py --host 127.0.0.1 --port 5010 --no-client
```

Open `http://127.0.0.1:5010/admin/login`, `/kiosk`, `/kiosk/feed` or `/tv`. Use `run.py` for the Flask development server. For launcher and technical CLI options, see [Build and CLI](docs/LAUNCHER.md#build-and-cli). For a second device, follow the operator guide's [network rules](docs/PILOT_OPERATOR.md#2-first-publication-and-display).

## Build and verify

Use [Build_Lab, Build_Release, Build_Update and Build_Finish](docs/BUILD_AND_RELEASE.md) for SCREEN AXIS. Production preparation stops before any release signing. The following references also cover earlier managed releases.

- [Development Windows build](docs/LAUNCHER.md#build-and-cli). PyInstaller's regular onedir output is for local checks.
- [Managed release build and signing](kiosk/updates/README.md#build-and-sign-a-release). Use this path to produce and verify a starter and compatible signed offline package.
- [Automated checks and release evidence](docs/TESTING.md). Node is needed for JavaScript development checks.
- [Device lab](docs/LAB.md#development-devices) covers PC4 and PC5 on the dedicated VM host, the development laptop and the dedicated Android test phone. See [Performance](docs/PERFORMANCE.md) for the isolated loopback benchmark.

Generated builds, local data, logs and test evidence stay out of Git. [Working copy and publishing rules](docs/CODEX_WORKFLOW.md#working-copy)
