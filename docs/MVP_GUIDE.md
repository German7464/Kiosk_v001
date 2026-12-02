# Kiosk MVP guide

Kiosk MVP prepares one signed feed on a local Windows host and delivers it to enrolled Windows and Android displays. The [MVP documentation index](README.md) is the starting point. Use [MVP progress](MVP_PROGRESS.md) for the current candidate and acceptance evidence. The wider project specification and its archive are references for questions this material cannot resolve.

## Install and connect

Follow the Russian `START-RU.md` and check `SHA256.json` in the exact kit named in the MVP ledger. The kit contains a Windows host, a Windows client with the WebView2 shell, a universal Android APK and an operator utility for the supported offline publisher setup. Keep the candidate kit and its evidence together.

1. Prepare the separate Content and Maintenance HTTPS origins on the Windows host. Verify both listeners and the site CA identity. Keep the site's trust material and administrator credentials in their designated stores.
2. Launch `KioskConnect.exe` under the interactive Windows user or install the universal APK on the assigned Android device. Discover the server or enter its exact HTTPS origin.
3. Review the short code or QR in a trusted Maintenance session. Confirm the intended device and group, then choose Kiosk or TV on the display. See [MVP device access](MVP_DEVICE_ACCESS.md#first-connection) for the details and the supported public bootstrap alternative.
4. Keep the assigned display profile and wait for an approved feed. A display registration and a personal account have separate purposes. Use [device sign-in](MVP_DEVICE_ACCESS.md#sign-in-from-a-trusted-phone) to open the Maintenance workspace.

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

## Interface language

For current MVP work, Russian is the default when no preference has been set. The language control offers **Русский** and **English**. Keep the preference with the current device or browser profile. It changes interface labels independently of site content, other clients and already signed data. On TV, set the language from the app controls and reopen the display to apply it. Use the candidate's ledger and instructions to confirm support in the installed build.

## Verify a candidate

Run the [focused source checks](TWO_PC_WORKFLOW.md#focused-development-checks) from the MVP checkout with a new ignored results folder. The following selection covers the feed journey, media, onboarding and the Windows bridge. Add the suites affected by the change.

```powershell
.\.venv\Scripts\python.exe -m tools.check_development --results logs/mvp-verification source --unittest tests.test_mvp_feed_server tests.test_mvp_media tests.test_mvp_onboarding tests.test_mvp_windows_bridge --node tests/test_mvp_feed.js
```

For installed qualification, use an isolated PC4 host and co-located kiosk, the assigned PC5 client, and the assigned Android device or AVD. Verify the VM UUID, guest SSH identity and Android serial before operating. Use strict TLS and the [Windows GUI harness](WINDOWS_GUI_HARNESS.md#setup-and-checks). Alternate PC5 and the AVD when both are needed. Record the exact artifact hash, fixture, device, start and result. Keep detailed evidence local. See [lab policy](TEST_LAB_POLICY.md#boundaries).

| Scenario | Evidence needed |
| --- | --- |
| First run and role access | Installation, HTTPS, enrollment, the signed-in workspace and the intended display mode. Include an error or retry path for changed steps. |
| Draft to display | Saved revision, exact native confirmation, per-device delivery result and visible content. Check repeat or stale review if publication changed. |
| Network or restart | Retained device ID and cached display during outage, then a different signed marker after recovery. Record whether the transition used DHCP alone or managed DNS. |
| Language | Russian on clean entry, English after switching, persistence after reopen and offline where applicable, plus preserved draft text and a second profile with its own preference. |

The retained `032caa9` candidate evidence covers DHCP-only feed delivery and managed-DNS WebView continuity in their recorded environments. It also covers PC5 offline playback after an OS restart, Bunny playback on AVD and the Windows reaction toggle. The clean PC4 login-to-first-post journey, installed PC5 release approval, QR through the camera and live damaged-package refusal require separate evidence. Reuse earlier results only when the build, scenario and environment match. ChatGPT Work records formal acceptance.
