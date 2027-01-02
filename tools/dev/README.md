# Windows development tools

## Purpose

Run the approved Windows guests from a filtered source tree with the established launcher, UI processes and device transport. Follow [DEV operations](../../docs/DEV_DEPLOYMENT.md) for setup, use, recovery and boundaries.

## Related files

- `dev.ps1` invokes `manage.py` on the laptop. `runtime.py` packages the pinned interpreter and runtime.
- `sync.py` defines the source inventory and reconciliation. `remote.py` runs for one SSH command in the guest interpreter. The controller sends these two modules together over stdin.
- `launch.py` owns the interactive task, diagnostics and ordinary desktop shutdown. No product entry point imports the tools.
- `tests/test_dev_sync.py` checks the reconciliation rules.

## Related database tables

No DEV tables. The controller reads aggregate counts for users, events, devices and device_groups in the active site and uses the existing schema validator. The application owns the profile.

## Related routes and API endpoints

No new HTTP routes. The desktop serves its existing loopback launcher. The registered client uses the existing authenticated device status endpoint and normal playback synchronization.

## Content version

A source manifest revision never increments content version. Authoring and publishing retain their normal product behavior.

## Kiosk and TV mode

Start playback from the launcher. Signed pages, offline verification and protected exit continue to apply.

## Admin panel

Open management normally. Deployment requires the editor window to be closed. The management UI contains no DEV controls.
