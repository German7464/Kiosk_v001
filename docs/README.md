# Kiosk MVP documentation

Kiosk is developed as one project on branch `MVP` in the notebook's existing
checkout `C:/Users/-/PycharmProjects/Kiosk_v001`. The current delivery is an
increment of Kiosk. Existing components and compatible behavior carry forward.
The installed candidate and its acceptance evidence define which paths can be
used today.

| What you need | Start here |
| --- | --- |
| Install, connect a display and publish the first post | [MVP guide](MVP_GUIDE.md). Use `START-RU.md` and `SHA256.json` from the exact kit in [MVP progress](MVP_PROGRESS.md). |
| Connect a screen, sign in, retain trust after network changes or update an installation | [Device access and network profiles](MVP_DEVICE_ACCESS.md). |
| Prepare posts, approve releases, play the feed or troubleshoot | [Roles and daily operation](MVP_GUIDE.md#prepare-publish-and-display) and [Diagnostics](MVP_GUIDE.md#use-diagnostics). |
| Establish what Kiosk already has and what to carry forward | [Capability map](MVP_CAPABILITIES.md) and [architecture](ARCHITECTURE.md). |
| Build, run or qualify a change | [Repository instructions](../AGENTS.md), [source setup](../README.md#running-locally), [Android build](../android/README.md#build-prerequisites-and-commands) and [focused development checks](TWO_PC_WORKFLOW.md#focused-development-checks). |
| Recover source or use a laboratory fixture | [Development recovery](DEVELOPMENT_RECOVERY.md), [lab boundaries](TEST_LAB_POLICY.md#boundaries), [Windows GUI harness](WINDOWS_GUI_HARNESS.md#setup-and-checks) and [offline restart check](OFFLINE_RESTART_CHECK.md#isolation-and-recovery). |

## Requirements and evidence

- The [approved specification](TZ_RECONCILED.md) defines requirements and stage
  boundaries. Use the [requirement trace](REQUIREMENT_MAP.md) when wording
  matters and the [owner decisions](ARCHITECTURE.md#supplemental-owner-decisions)
  for later, bounded selections.
- [MVP progress](MVP_PROGRESS.md) identifies current builds, open checks and
  evidence. [Stage evidence](TZ_PROGRESS.md) retains formal acceptance at its
  original scope. The capability map connects both to the current source.
- [Shared contracts](../contracts/README.md) describe interoperability. The
  [Pages release contract](STAGE6_PAGE_RELEASE_CONTRACT.md) remains the reference
  for changes to Pages or shared native review.
- The [archive](archive/README.md) holds superseded briefs and dated design
  references. It preserves recovery context and historical decisions.

## Repository layout

| Path | Contents |
| --- | --- |
| `kiosk/`, `android/`, `contracts/` | Server, WebView and Windows client, Android app and shared protocols |
| `tools/`, `tests/` | Source, build and qualification entry points |
| `docs/` | Current operator, developer and acceptance references |
| `docs/archive/` | Historical documentation and retired helpers |
| `logs/` | Local builds and evidence. Keep private configuration and signing material on the routes defined in [development recovery](DEVELOPMENT_RECOVERY.md). |
