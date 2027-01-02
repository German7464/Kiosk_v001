# SCREEN AXIS daily Windows development

## Purpose and boundaries

Use the assigned checkout as the sole authoring tree. The laptop runs [dev.ps1](../dev.ps1) and the [controller](../tools/dev/README.md). Each guest has a filtered working runtime, no Git metadata and no independent development branch. This is push-on-demand development. There is no file watcher or public control service.

| Environment | Use | Launch |
| --- | --- | --- |
| DEV | Everyday review of working-tree changes | Private Python runtime and source, current logged-on desktop |
| LAB | Check packaging, installer, supervision, updates and signed playback | Retained disposable Windows build |
| RELEASE | Published distribution and formal evidence | Follow [build and release](BUILD_AND_RELEASE.md) and [testing](TESTING.md) |

Use only the [assigned lab guests](LAB.md#development-devices). PC4 runs the combined server and local client. PC5 runs a display client registered on PC4. Leave laptop VMs off. Do not mix DEV and LAB sessions. Stop DEV before switching to the installed build, then close LAB before returning. Their data diverges after import. There is no reverse synchronization.

## Prerequisites and initial setup

1. On the Windows laptop, use the existing 64-bit CPython 3.14 environment at `build/qt-env` with the exact pins in `requirements.txt`. Use Windows OpenSSH with PowerShell as the guest shell, existing user keys, trusted host keys and the [identity checks](LAB.md#connect-with-ssh). Do not accept an unknown host automatically.
2. The default SSH aliases are `kiosk-pc4` and `kiosk-pc5`. This laptop has a private UTF-8 JSON object at `%LOCALAPPDATA%\ScreenAxisDev\targets.json` with PC4 and PC5 keys pointing to the existing SSH targets. Keep it outside Git. Verify both aliases and guest names after address changes.
3. Sign into each guest as the owner of the retained LAB profile. Keep the desktop session active. Windows Task Scheduler, tar.exe and permission to create the narrowly scoped PC4 inbound TCP rule are required. The initial import expects the existing `%LOCALAPPDATA%\Panel816a01\ScreenAxis` LAB layout with its matching signed baseline, public trust and configured profiles. Save work and close LAB through its tray before setup.
4. Run `.\dev.ps1 setup` from the root. The first run builds a compressed private runtime under `build/dev` from the laptop interpreter, standard library and pinned installed distributions, transfers it once per machine, checks the archive and imports, and creates the interactive task. No guest package downloads or global Python installation. The setup checks each guest identity before provisioning. Repeat setup to check the existing configuration. A single-machine setup does not provision the cross-machine firewall rule.
5. The copy must already have a valid selected identity and an approved profile. If the original client has only an unpaired key, perform one ordinary pairing on the DEV copy with the existing key, verify the server comparison and approve it with an authorized account before repeating setup. Never recreate the device to suppress a failure. This was done for PC5 during the original provisioning. No password is needed by the deployment tools.

## Commands

Run from the checkout in PowerShell. All commands default to both guests and accept `-Target PC4` or `-Target PC5`. A failed target makes the overall command fail.

```powershell
.\dev.ps1 status
.\dev.ps1 setup
.\dev.ps1 deploy
.\dev.ps1 deploy -Full
.\dev.ps1 start
.\dev.ps1 restart
.\dev.ps1 logs -Target PC4
.\dev.ps1 stop
.\dev.ps1 deploy -Target PC5
```

- **status** compares current source and observed files, checks the live window, service and authentication. A stopped or out-of-sync guest returns nonzero.
- **setup** provisions missing prerequisites and performs deployment. Repeating it keeps private data.
- **deploy** reconciles files, starts stopped guests and verifies operation. **-Full** resends every managed program file. It leaves data, dependencies and unknown files alone.
- **start** uses the last successful source on the guest. **restart** requests an ordinary close before starting it again. Run deploy to recover incomplete file changes.
- **logs** shows recent DEV events and sanitized failure locations. **stop** requests shutdown only through the DEV launcher. A blocked exit never triggers a blanket process kill.

## Storage and safety

Each guest uses `%LOCALAPPDATA%\ScreenAxisDev`. The interpreter lives in `python`, code in `source`, signed resources in `resources`, and durable data in `profile`. Initial import copies the closed LAB data on that same guest and checks file contents before renaming the staging directory. Windows DPAPI stays on its original account and machine. No data crosses SSH during import. The site, active database slot, uploads, users, roles, groups, posts, drafts, local cache, recovery state, settings, trust, keys and credentials remain outside source. Session validity follows normal application rules. Closing a window may end an in-memory session.

The tool validates the selected device against its stored digest and the active server schema. Changes to database initialization, migration or device schema modules stop deployment for compatibility review. Do not edit the manifest to force acceptance. Resolve compatibility and plan a separately reviewed transition. A missing profile or identity after provisioning is a recovery issue. Preserve it and investigate before starting.

## Synchronization and recovery

The controller compiles Python in memory, parses translation JSON and inventories allowed application paths including new uncommitted files. See [sync.py](../tools/dev/sync.py) for the path policy. Extend that policy and its tests when introducing a new runtime resource family. No Git diff, build tree, uploads, private keys or database is part of the payload.

One SSH session per guest carries the control code, file hashes and a single compressed delta over stdin. The guest checks its hostname, owner marker and path boundaries. It hashes actual files against its own last healthy `success.json` and any interrupted `pending.json`. New files, modifications, removals and renames are reconciled independently. The controller checks the requested paths. The guest verifies bytes before stopping, replaces files individually and verifies the result. Unknown collisions and altered removal candidates fail closed. Only known program files may be removed. This is recoverable per file, not a transactional tree rollback.

After interruption, inspect status and logs. Run deploy again. Only the missing or divergent bytes need retransmission. An interrupted or unhealthy revision is not promoted. If one host is offline, report the partial result, verify its SSH identity when reachable and retry the affected target. PC5 requires PC4 to finish the authenticated health check.

## Refresh and restart policy

The controller classifies Windows, server, interface, translation and shared files. The fast path covers allowlisted management CSS, JavaScript and templates only. With management closed and the guest idle, it updates those files, clears the site's Jinja cache and waits for acknowledgement from the launcher. Opening management creates a fresh Qt view with a memory-only HTTP cache. There is no live replacement inside an open editor.

Other changes including the launcher, Python, translations, shared code and full synchronization restart the source application on each selected guest. Both launchers can initialize in parallel. DEV wakes the ordinary display synchronizer immediately. PC5 retries via the normal transport while PC4 starts. It must complete authenticated status and playback sync before success. Unknown resource families require a reviewed inventory change.

The timings printed per guest are cumulative seconds from the start of its SSH session. Total includes local inventory and any provisioning. The transferred file count excludes the small controller and manifest messages.

## Desktop, readiness and diagnostics

The on-demand `ScreenAxisDev` scheduled task runs the private pythonw interpreter with isolated imports and bytecode disabled under the interactive user. It runs the existing DesktopCore, tray, Qt WebEngine and source view entry point. The launcher pauses automatic playback for development. Open TV or kiosk manually. The ordinary protected exit remains mandatory. Save work, close the editor and finish forms before a restart. No process runs as a remote management service. A guest reboot requires an interactive sign-in followed by start or deploy.

The launcher holds an exclusive process lock. The controller takes a separate command lock. A fresh signal from the live event loop identifies the source revision, registered device, visible loaded Qt child window and synchronization state. The server must have a live listener. Device status uses the existing authenticated transport with its pinned server identity. A display must complete a normal sync. The controller reports aggregate counts on PC4 and phase times in seconds. Use the launcher on each guest for visual checks. One-time loopback URLs contain private tokens and must never be published.

- **Busy** — finish the form, close management or leave protected playback normally. Retry deploy.
- **No reply** — check strict SSH, remote shell, guest identity and runtime. Re-run setup only for missing infrastructure. Check the interactive task result when no window appears.
- **Offline** — check PC4 status first. Verify the configured listener, PC5 address and the specific DEV program rule. On this lab PC4 an automatic Windows TCP block for the newly introduced DEV pythonw executable was restricted to ports outside the server port. The allow rule is limited to PC5. Do not change global firewall settings.
- **Dependencies** — the requirements digest is checked on each deployment. Stop and review pin changes. Prepare and test the matching qt-env, retain the previous private runtime outside the active runtime path with DEV stopped, then provision the new one through setup. Never replace the profile.
- **Signed playback** — the laptop renders the product display reference and checks it against the retained signed LAB baseline before applying changes. A different signed TV/kiosk payload requires compatible signed resources and normal version handling. A developer deployment cannot silently substitute unsigned pages, bypass the offline cache or disable verification.

## Daily Codex procedure

Follow [AGENTS.md](../AGENTS.md#mandatory-daily-dev-deployment-for-every-codex-session). Begin with status. Run relevant project tests and `build/qt-env/Scripts/python -B -m unittest tests.test_dev_sync` for synchronization changes. Announce the command and both targets before deploying a coherent change set. Report PC4 and PC5 individually, actual transferred and removed counts, total elapsed time, verified health and remaining limits. On a failure, diagnose and retry within scope. Do not advertise readiness from a successful copy alone.
