# Kiosk MVP guide

Kiosk MVP prepares one signed feed on a local Windows host and delivers it to enrolled Windows and Android displays. The [MVP documentation index](README.md) is the starting point. Use [MVP progress](MVP_PROGRESS.md) for the current candidate and acceptance evidence. Use the [capability map](MVP_CAPABILITIES.md) for inherited Kiosk behavior, versions and qualification boundaries.

## Install and connect

Follow the Russian `START-RU.md` and check `SHA256.json` in the exact kit named in the MVP ledger. The kit contains a Windows host, a Windows client with the WebView2 shell, a universal Android APK and an operator utility for the supported offline publisher setup. Keep the candidate kit and its evidence together.

1. Prepare the separate Content and Maintenance HTTPS origins on the Windows host. Verify both listeners and the site CA identity. Keep the site's trust material and administrator credentials in their designated stores.
2. Launch `KioskConnect.exe` under the interactive Windows user or install the universal APK on the assigned Android device. Discover the server or enter its exact HTTPS origin.
3. Review the short code or QR in a trusted Maintenance session. Confirm the intended device and group, then choose Kiosk or TV on the display. See [MVP device access](MVP_DEVICE_ACCESS.md#first-connection) for the details and the supported public bootstrap alternative.
4. Keep the assigned display profile and wait for an approved feed. A display registration and a personal account have separate purposes. Use [device sign-in](MVP_DEVICE_ACCESS.md#sign-in-from-a-trusted-phone) to open the Maintenance workspace.

After a Wi-Fi, DHCP or subnet change, use the existing enrollment and check discovery, fresh Content delivery and installed Maintenance separately. Qualify all three in an ordinary LAN using the [network-change procedure](MVP_DEVICE_ACCESS.md#changes-after-initial-setup).

When updating an existing installation, preserve its database, uploads, state root, device enrollment, signed cache and trust. Retain the previous Windows binaries and the original APK as recovery evidence. Keep the Android package identity and signer and use a higher version code for an in-place update. See [update an existing installation](MVP_DEVICE_ACCESS.md#update-an-existing-installation).

## Prepare, publish and display

| Role | Main task |
| --- | --- |
| Administrator | Set up the site, assign accounts and permissions, connect eligible screens to the feed and review visitor messages. |
| Editor | Save post drafts, prepare media, mark the intended revision ready and preview the target screens. |
| Publisher | Review the frozen release in the installed app and explicitly confirm it with an authorized publisher key. The same account can hold more than one role. |
| Visitor | Read posts, navigate the gallery or play video on a kiosk. Use a reaction or send anonymous feedback when connected. TV mode cycles through the feed. |

In Maintenance, connect eligible screens to the feed. In **Feed**, enter a title, text, tags and the display order. Attach up to three JPG/PNG images or one MP4. Wait for media preparation, save the draft, then mark the saved revision ready. A working edit should leave the last approved version available on screens.

Preview the intended targets before opening release review. A preview or a saved draft leaves the active display unchanged. An authorized publisher uses the installed reviewer, inspects the exact target list and package, and confirms the release. Follow the offline publisher authorization procedure in the kit for a new key. Check delivery receipts and the content on each actual display before recording the result.

While disconnected, the display can reopen its last verified cache. On reconnection it checks and activates a new signed feed when available. Resolve a rejected media file or a draft conflict in the editor and review the resulting release again before confirmation.

## Use Diagnostics

1. Open **Kiosk maintenance** (**Управление киоском**) and sign in as an administrator for this group on a trusted terminal. Select **Diagnostics** (**Диагностика**).
2. Select the affected screen under **Source** (**Источник**), or choose `content` or `maintenance` for the server. Each source shows the UTC time when its latest retained event arrived. If a device goes quiet, check its connection and look for a fresh event after it comes back.
3. Find the failure under **Incidents** (**Сбои**) or **Latest events** (**Последние события**). Expand the event for the version, reason and the two times. **Occurred on source** is the clock on the reporting device. The time in the event list is when the server received it. A device may have been offline between those times.
4. Open **Session and sequence** to see events recorded by that process around the failure. Open **Operation** when present to find related entries, including the review and approval stages recorded for a publication. Clear the severity filter to see the actions preceding the failure.
5. Apply the filters and select **Export JSON** (**Скачать JSON**). The file includes up to 1,000 matching events and a summary of repeated failures. For a publication incident, record whether the screen updated and include the operation ID if it is available.

Install the diagnostic build on both the server and the clients to collect their events. Client reporting starts after device enrollment. A disconnected device keeps events in its private queue. When it reconnects to the same group over the verified Content route, it sends queued events automatically. Leave the client running after reconnecting so it can finish sending. If Content is temporarily unavailable, the panel can display and export the pending Maintenance events on the local server.

Typical entries include Windows publisher worker failures and WebView2 errors, Android renderer failures and crash or ANR reports when Android reports them, and server review, approval or runtime outcomes. Some failures, including a sudden loss of power, can leave only the preceding events. The technical journal retains recent events for up to 30 days within its size limits. Use the existing publication history and delivery receipts to verify what was signed and shown. See [server and client logging details](../kiosk/maintenance/README.md#technical-diagnostics).

For a Windows media upload refusal, check `last_media_request_failure` in the active profile's `maintenance-webview/admin-status.json`. Compare its UTC time, phase and HTTP status with the server journal. For an Android restart during delivery, look for `uncaught_exception` and `previous_process_exit` under that device in Diagnostics. The app forwards the retained events when it next reaches verified Content.

For `publisher_authority_expired` during `review_plan`, compare the review ticket and plan timestamps, the retained grant's validity, and client UTC. Windows 3.0.19 waits up to 30 seconds for a newly issued plan and checks the same plan again before opening review. If Connect reports `time_required`, it retains the last verified display. Use the independent UTC reference and KioskConnect's normal confirmation control to restore online processing.

## Interface language

For current MVP work, Russian is the default when no preference has been set. The language control offers **Русский** and **English**. Keep the preference with the current device or browser profile. It changes interface labels independently of site content, other clients and already signed data. On TV, set the language from the app controls and reopen the display to apply it. Use the candidate's ledger and instructions to confirm support in the installed build.

## Verify a candidate

Run the [focused source checks](TWO_PC_WORKFLOW.md#focused-development-checks) from the MVP checkout with a new ignored results folder. The following selection covers the feed journey, media, onboarding and the Windows bridge. Add the suites affected by the change.

```powershell
.\.venv\Scripts\python.exe -m tools.check_development --results logs/mvp-verification source --unittest tests.test_mvp_feed_server tests.test_mvp_media tests.test_mvp_onboarding tests.test_mvp_windows_bridge --node tests/test_mvp_feed.js
```

PC4 and PC5 are active Windows qualification targets. Use the assigned host, client and isolated profiles for each installed run. Use the assigned Android device or AVD for Android checks. Verify the VM UUID, guest SSH identity and Android serial before operating. Use strict TLS and the [Windows GUI harness](WINDOWS_GUI_HARNESS.md#setup-and-checks). Alternate PC5 and the AVD when both are needed. Record the exact artifact hash, fixture, device, start and result. Keep detailed evidence local. See [lab policy](TEST_LAB_POLICY.md#boundaries).

| Scenario | Evidence needed |
| --- | --- |
| First run and role access | Installation, HTTPS, enrollment, the signed-in workspace and the intended display mode. Include an error or retry path for changed steps. |
| Draft to display | Saved revision, exact native confirmation, per-device delivery result and visible content. Check repeat or stale review if publication changed. |
| Network or restart | Retained device ID and cached display during outage, then a different signed marker after recovery. Record whether the transition used DHCP alone or managed DNS. |
| Language | Russian on clean entry, English after switching, persistence after reopen and offline where applicable, plus preserved draft text and a second profile with its own preference. |

The retained `032caa9` candidate evidence covers DHCP-only feed delivery and managed-DNS WebView continuity in their recorded environments. It also covers PC5 offline playback after an OS restart, Bunny playback on AVD and the Windows reaction toggle. Read the current ledger and matrix for open installed signing and display checks, PC5 release approval, camera QR and live damaged-package refusal. Reuse earlier results only when the build, scenario and environment match. ChatGPT Work records formal acceptance.
