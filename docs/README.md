# Kiosk MVP documentation

This index is the starting point for the active MVP. Use the guide for scope and workflow, the progress ledger for the latest candidate facts and the matching kit for installation.

| Task | Start here |
| --- | --- |
| Understand roles, the post workflow and MVP limits | [MVP guide](MVP_GUIDE.md) |
| Install a candidate | `START-RU.md` and `SHA256.json` inside the kit identified in [MVP progress](MVP_PROGRESS.md) |
| Connect a screen, sign in with a device or choose a network profile | [MVP device access](MVP_DEVICE_ACCESS.md) |
| Find evidence, known blockers and the next open check | [MVP progress](MVP_PROGRESS.md) and its local acceptance matrix |
| Run source checks and qualify a candidate | [MVP verification](MVP_GUIDE.md#verify-a-candidate) and [repository instructions](../AGENTS.md) |

## Repository layout

| Path | Contents |
| --- | --- |
| `kiosk/` | Windows client integration, server, web interface and signed delivery |
| `android/` | Android application and build instructions |
| `contracts/` | Shared Windows, server and Android protocols |
| `tools/`, `tests/` | Build and verification entry points |
| `docs/` | Current MVP documentation and reference material |
| `docs/archive/` | Historical documentation and retired helpers |
| `logs/` | Local builds, test evidence and the workspace archive at `logs/archive/workspace/` |

Use `C:/Users/-/KioskDevelopment` as the active checkout for this notebook. Use Git commits and tags for source checkpoints. Local builds, credentials, device state and detailed evidence have separate storage.

## References for specific questions

Use these when the MVP material leaves a gap. The wider project specification describes future or separately qualified stages. Use the original Russian requirements through the [requirement map](REQUIREMENT_MAP.md) if wording matters.

| Question | Reference |
| --- | --- |
| Wider requirements or previous stage acceptance | [Project specification](TZ_RECONCILED.md) and [stage ledger](TZ_PROGRESS.md) |
| Architecture, trust or publication contract | [Architecture](ARCHITECTURE.md), [shared contracts](../contracts/README.md) and [signed Pages contract](STAGE6_PAGE_RELEASE_CONTRACT.md) |
| Source development, tools and builds | [Standalone source instructions](../README.md#running-locally), [Android build instructions](../android/README.md#build-prerequisites-and-commands) and [focused development checks](TWO_PC_WORKFLOW.md#focused-development-checks) |
| Lab access, UI checks or recovery | [Lab policy](TEST_LAB_POLICY.md#boundaries), [Windows GUI harness](WINDOWS_GUI_HARNESS.md#setup-and-checks) and [recovery notes](OFFLINE_RESTART_CHECK.md#isolation-and-recovery) |

Open the [archive index](archive/README.md) only to answer an unresolved historical question.
