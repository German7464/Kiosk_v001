# Windows application modernization

[Progress](PROGRESS.md#resume-here) В· [Windows guide](../kiosk/windows_client/README.md) В· [Verification](TESTING.md)

Baseline `175a34a5`. This ledger is separate from the 21/23 acceptance plan. Use isolated LAB profiles. No production authorization. Checkpoint references denote the commit containing the recorded implementation unless a SHA is given.

| Phase | Goal and change | Acceptance gate | Evidence and state |
| --- | --- | --- | --- |
| L1 | Audit startup, lock the engine and freeze a real page | Windows 11 and PC4, offline resources, media, baseline tests and dependency inventory | Windows 11 passed. PC4 pending |
| L2 | Keep scheduling and service ownership outside Qt | Kill views and workers, preserve service during hide, honor revocation and intended stop | Passed on Win11 LAB, see recovery timings below |
| L3 | Recover settings, screen connection and health | Start offline, reject strangers, preserve cache, restore only ordinary settings | Partial. Storage and relocation fixtures passed. Actual late LAN pending |
| L4 | Reduce installer and enrollment questions | Exercise four modes, local default, port collision, permission and startup controls | Partial. Source setup and approval passed. Frozen four-role gate pending |
| L5 | Replace visible windows with controlled Qt WebEngine views | Offline first launch, editor, kiosk and TV in separate profiles, strict origins, recovery independent of Qt | Partial. Window tests and Web colors passed. Wider Web updates limited by existing contract |
| L6 | Extend Driver.js to setup | Verify actions, appearance and resume, no real changes during demonstrations | Fourteen launcher actions and nine publication steps exercised in real Qt. Account handoff still separate |
| L7 | Freeze, test and document clean LAB delivery | Matrix A–G, installer and Portable, performance, updates and independent review | In progress |

### Integration checkpoint

[===-----------------] 1/7 gates accepted. One source checkpoint integrates L1–L6. The startup, Qt helpers, role forms and package checks must agree on one process contract. Use the same branch for further evidence. Continue with the final LAB run, PC4 and the remaining matrix. No change to release authorization.

The previous Python suite passed 438 tests. Original Tk timers scheduled the tray, launcher, service restart, software trial and background update approvals. The new core pumps Win32 messages and timers without a Qt loop. A failed callback leaves the next scheduled operation intact. A hidden launcher releases its renderer, invalidates the session and leaves the server and display running.

Win11 initial frozen combined TV probe with a generated photograph started both windows in 7.66 s. Three shortcut and hide cycles returned to four processes and 581.7 MiB summed working sets. A display crash recovered the window in 4.14 s and a core crash recovered both windows in 7.78 s. These are times to windows only. A receipt was observed during hidden operation. The old browser launched outside the scope of the comparison harness or failed to start, so there is no matched legacy timing.

Qt 6.11.3 uses the [Windows support matrix](https://doc.qt.io/qt-6.11/supported-platforms.html) and [WebEngine requirements](https://doc.qt.io/qt-6/qtwebengine-platform-notes.html). Recheck the Windows 10 floor, security patches, [WebEngine licenses](https://doc.qt.io/qt-6/qtwebengine-licensing.html) and [PyInstaller deployment](https://doc.qt.io/qtforpython-6/deployment/deployment-pyinstaller.html) before changing the lock. No optional proprietary codec build.
