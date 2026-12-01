# MVP progress

## Final qualification checkpoint

- Branch `MVP`, checkpoint `36246ddd967585ed31c580ada618baa68cd18c4b` includes the controls patch and its focused tests. The prior candidate kit and source patch matched their recorded SHA-256 digests.
- [Acceptance matrix](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/ACCEPTANCE-RU.md) distinguishes managed DNS from ordinary DHCP and release approval from display activation.
- Pinned SSH verified PC4 and PC5. The existing display registration and retained port 18443 profile are preserved. PC5 is saved while the Android AVD is active to free RAM.
- The disposable PC4 HTTPS pair restarted with the verified candidate. The existing discovery listener on PC4 owns UDP 47751, so the HTTPS-only restart leaves it in place.
- The original Bunny again showed a still play placeholder on Android v9. It has `moov` after `mdat`. The playable portrait pattern has `moov` first. [Installed AVD observations](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/fresh-android/closure-bunny-baseline.json).
- Content returned `user_session_capacity` during repeat testing. Idle sessions that were already unusable remained counted until the absolute limit. Address this and prepare new non-fast-start uploads without re-encoding compatible streams.
- Next: verify focused server checks, build and run the fixed host, submit the original Bunny and capture moving frames, then restore PC5 and collect its heart and installed approval results. DHCP-only qualification remains separate. Reliable context telemetry is unavailable.

## Fixed builds and display patterns verified on PC5 and AVD

- MVP base 2182419, [source diff](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/pointer-source.patch) SHA-256 4fe0453b9f5d700f70fd4bffd7b21fb4f2bfc71918f3062801fb4cb9001c998b. Pointer-down no longer changes the toolbar on interactive controls. Chromium measured 82.5 px movement before the fix and 0 after it.
- Node 10 PASS, Windows Python 39 PASS and focused Android JVM 13 PASS. New signed-admission renderer pin is 01ab8910…00a1. The previous exact renderer pair is retained for already verified caches.
- Rebuilt Windows host, client and shell and same-signer Android v9. [Install kit and hashes](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/pointer-kit-verification.json).
- New PC5 and Android builds cold-started with both endpoints unavailable and showed gen2 from retained caches. The independent retained PC5 profile hash is unchanged.
- The fresh PC4 site uses the rebuilt host with unchanged site state, CA, Caddy and issuer. Scope remains separate from the retained group. Previous binaries remain available.
- PC5 displayed signed gen3 and passed Watch, pause, seek and resume. Heart remained blocked after the standard time confirmation returned to `time_required`. [PC5 checks](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/fresh-pc5-pointer/13-gen3-cleanup.json).
- The owner's original `bunny_portrait_720x1280_15s.mp4` was uploaded from `logs/upload-test-data`. HTTPS preview and both signed gen4 packages contain the same MP4 SHA-256. [Upload and release](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/owner-video-release.json).
- For visual geometry checks, use the annotated files in `logs/upload-test-data/display_patterns` and keep regular clips for playback checks. Signed gen5 on AVD showed both images with four corner labels and both H.264 patterns with advancing counters. The separate Bunny clip showed a placeholder on AVD; playback remains unverified. [AVD frames and package](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/fresh-android/tv-v9-gen5-patterns.json).
- PC5 gen5 showed all four patterns and played the original Bunny clip. The release recorded two activations on the same IDs. [PC5 evidence](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/fresh-pc5-pointer/patterns-capture.jsonl) · [server progress](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/display-patterns-activation.json).
- AVD stopped with v9 and gen4/gen5 retained. PC5 is running with its retained profile hash unchanged. PC4 retained tasks are running and both original HTTPS endpoints returned 200. [Lab cleanup and results](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/ACCEPTANCE-RU.md).
- Next acceptance gaps: DHCP-only mobility using an authorized common LAN, installed PC5 release approval after publisher provisioning, and a live PC5 heart receipt with stable validated time. The Bunny AVD playback gap needs a targeted player check if required for the demo. Reliable context telemetry is unavailable.

## Fresh PC4, PC5 and Android qualification resumed

- MVP 2182419216a6571632c13c268a0c9345fedc1f50, unchanged app binaries. Restored the PC4 secondary adapter baseline and detached the unstable test tunnel. The clean site uses PC4's existing virtual bridged LAN and separate ports 29743 and 29753.
- Fresh server creation/import and strict HTTPS passed; Windows kit discovery and short-code onboarding bound PC5 674bbe6471f805f6f1fe3df1007c5ac3 as Kiosk. The fresh AVD emulator-5584 decoded the native displayed QR, paired as 694130e3a818ce4160db847e4cd2a1a4, selected TV and opened both native WebViews.
- Protected editor admission and scoped employee drafts prepared actual JPG, PNG and 32-second MP4. Administrator-only feed configuration refused the employee. The published plan 6bc3a97e7fbaac49b38201652e12b5e7077ee94aa39f9370671b1991076c51b4 used the trusted PublisherBridge and verified both exact device catalogs before confirmation.
- Both clients activated generation 1. PC5 displayed the employee's gallery; the installed Android TV view looped MP4, JPG and PNG. The pending reconnect draft preview returned both exact targets and left generation 1 unchanged.
- Windows CurrentUser CA confirmation expired. PC5 published delivery used the normal pinned native trust. Windows administrative WebViews and installed review confirmation remain open.
- Next: finish Windows controls, check anonymous inbox, isolate the two candidate ports for cold restart, restore them and verify a fresh reconnect marker on both devices.
- [Current evidence](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence). DHCP-only relocation remains open. Reliable context telemetry is unavailable.

## Install kit verified, final lab qualification open

- MVP source 2182419216a6571632c13c268a0c9345fedc1f50. The [install kit](C:/Users/-/KioskDevelopment/mvp-final-20261201/Kiosk-MVP-2182419-kit.zip) includes the host, client, universal APK v8, offline publisher tool and Russian procedure. [Member and archive hashes](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/kit-verification.json).
- Fresh host creation and import passed on the notebook. The operator package passed separate DPAPI publisher requests and grant installation for employee and administrator. Product artifact bytes are unchanged.
- The second same-subnet and cross-subnet managed DNS replays and offline restart remain PASS for the matching artifacts. The Android v8 repeat proved cached playback and post pinning. Video-control automation did not complete on that four-second clip.
- The DHCP-only named-profile baseline failed resolution on both clients after successful lease assignment. The scoped Windows mDNS registration did not establish an Android route. Ordinary DHCP transitions and the full clean user journey remain open.
- Separated reused unittest fixtures from inherited test methods after duplicate profile registration failures. The focused run finished with 41 PASS and one skip plus 8 Node PASS. No deployable source was changed.
- PC4 aborted and briefly recovered after Anton restarted it; pinned SSH and retained TLS returned 200. It later hung again and the ACPI request did not shut it down. The test links are off, relay and AVD stopped, and PC5 adapter and retained profile restored.
- [Qualification matrix and recovery evidence](C:/Users/-/KioskDevelopment/mvp-final-20261201/evidence/ACCEPTANCE-RU.md). Next: restart PC4 from its current disk, restore the assigned secondary adapter and retained service tasks, then resume on a stable virtual segment. Reliable context telemetry is unavailable.

## Managed DNS LAN qualification complete

- Candidate `2182419216a6571632c13c268a0c9345fedc1f50`. The [artifact manifest](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/evidence/artifacts.json) binds the Windows host, client and Android APK v8. The PC5 console harness invoked the same candidate enrollment and delivery implementation and the exact installed WebView2 shell.
- Disposable group `mvp-move-2182419`. Both named HTTPS origins followed the PC4 lease automatically. PC5 retained device `5a708393bbe830fca28110d9dd45df0c` and Android retained `faab4e4939b081f73a2654442c9093a6`. Content and Maintenance WebViews opened under the unchanged names with TLS checks enabled. Tested the administration entry and sign-in views.
- **PASS, same subnet** `10.97.41.21` to `10.97.41.24`. Generation 5, marker `MVP-LAN-DHCP-R2-2182419`. Two [verified activation receipts](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/dhcp-r2-activation.json), [PC5 restart and unreachable old route](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/pc5-dhcp-r2-final.json), [PC5 MP4 frame](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/pc5-dhcp-r2-frame-13.png), [Android MP4 after restart](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/android-dhcp-r2-post-after-restart.png).
- **PASS, second virtual LAN** `10.97.42.0/24` to `10.97.41.0/24`, PC4 `10.97.42.21` to `10.97.41.21`. Windows and Android obtained new leases in the destination segment. Generation 4, marker `MVP-LAN-SUBNET-R2-2182419`. Two [verified activation receipts](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/subnet-r2-activation.json), [PC5 restart and WebViews](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/pc5-subnet-r2-summary.json), [PC5 MP4 frame](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/pc5-subnet-r2-frame-7.png), [Android MP4 after restart](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/android-subnet-r2-post-after-restart.png).
- The old route was unreachable in both replays. DHCP assigned all addresses and the managed DNS fixture published the server lease without client edits to IP, DNS, hosts, certificates or enrollment after initial setup. Offline application restarts rendered the baseline MP4 from both caches. The physical Wi-Fi move happened before the baseline and does not qualify as a replay.
- The initial PC5 management interruption required a guest reboot and a separate trusted-time confirmation after a monotonic counter discontinuity. Generations 4 and 5 were verified in subsequent network replays without another Windows guest reboot or time confirmation during either transition. The final Windows Maintenance observation required closing an orphaned test harness window before relaunch.
- Restored the original VM adapter attachments and saved guest IPv4 settings. Stopped the test services, Ethernet relay and AVD. The test enrollment and CA were retained for reuse. The [PC5 retained profile hash](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/pc5-cleanup.json) matched its baseline and both [retained PC4 HTTPS ports](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/pc4-retained-after-cleanup.json) returned 200. Two [VirtualBox backend UDP sockets](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan/host-cleanup.json) remain owned by the running VM processes after detachment.
- No application source changes. The [complete evidence folder](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan) includes lease logs, both clients' WebView observations, media and signed release plans. Reliable context telemetry is unavailable.

## LAN qualification resumed at the second site

- Candidate `2182419216a6571632c13c268a0c9345fedc1f50`. Pinned SSH reached PC4 at `192.168.1.208` and PC5 at `192.168.1.160`. The retained PC4 services answered on both original ports under their original TLS identity. The move occurred before the disposable baseline.
- The complete candidate Windows package was transferred to PC5 and its client and shell hashes verified. The test CA thumbprint `F0038C723812D588298B2F83A0FBE5C097458596` was confirmed by the owner in WorkPc5. The separate Windows Connect application is running. The retained PC5 profile on `18443` was untouched.
- The separate PC4 group `mvp-move-2182419` uses `content.mvp-move.test:29643` and `maintenance.mvp-move.test:29653`. The loopback Ethernet fixture gave real DHCP leases `10.97.41.21` to PC4, `.22` to PC5 and `.23` to `emulator-5580`. The resolver returned PC4's current lease for both names. Android uses the isolated Wi-Fi as its default network.
- The APK v8 AVD joined as `faab4e4939b081f73a2654442c9093a6`. PC5 joined as `5a708393bbe830fca28110d9dd45df0c` using the same product code exchange driven by a console harness. Both use the Kiosk profile. Both clients opened Content and Maintenance WebViews over verified TLS.
- Native signing produced the two-target baseline release `796860cde4d8de373695ac4a2c2659fe99376a8b8054387ebe995e1b206a3d63`. Both clients rendered `MVP-LAN-BASE-2182419` and rendered it again from cache after application restart while PC4 was disconnected.
- PC4 changed by DHCP from `10.97.41.21` to `10.97.41.24`. Both DNS origins followed the lease. The old route stopped responding. Release `d98374f6b94ed66361702ae5756c3a75fb4e573b7ca3e1cb4c5208c65c415bc6` for `MVP-LAN-DHCP-2182419` reached both clients. Android showed the marked MP4 and loaded both WebViews after restart. PC5 activated the new package and displayed Maintenance, then its SSH banner stalled before the remaining restart evidence was collected.
- The scoped VM tasks, test secondary adapters, loopback fixture and AVD are in use. Complete the PC5 evidence after guest recovery before switching the three fixtures to the second LAN. [Fixture and observations](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/virtual-lan). Reliable context telemetry is unavailable.

## LAN qualification paused by owner

- Candidate `2182419216a6571632c13c268a0c9345fedc1f50`. Both transitions are pending. The baseline MP4 and disposable enrollments have yet to run.
- After a successful identity read, PC5 SSH timed out during banner exchange when transferring the Windows package. The VirtualBox desktop remained visible. PC4 was reachable. No virtual adapters, DNS, CA stores or retained registrations were changed in this block.
- Resume with PC5 console and pinned SSH, then verify the isolated Windows package hashes before launch. The AVD and VirtualBox both support socket Ethernet. Shared virtual LAN attachment, DHCP and automatic DNS still need a live preflight. Use the existing named-profile candidate on both segments once the fixture is ready.
- Reliable context telemetry is unavailable.

## PC5 identity comparison before disposable provisioning

- Candidate `2182419216a6571632c13c268a0c9345fedc1f50`. Pinned SSH to PC5 recovered after a graceful guest reboot. No Kiosk process was running at inspection.
- The retained PC5 profile points to `https://192.168.1.124:18443`, server `14db12a5-1f03-48ea-9ee3-d46412719fc8`, group `3c19ee90-78e8-4174-83aa-9999bb57f631`, CA SHA-256 `8b0b9cfcc3542462d1b5facf1719f0f3bf972e3333be0fdaedf358f4a5aa8cff`.
- Active PC4 MVP Content uses `https://192.168.1.124:29543`, server `eaf5c52e238bcbb737583822b9c41d5d`, group `mvp-feed-rehearsal`, CA `ea766f3d05d161394acd32c8613dfe4ea4339e805124da8105379cb8ee4afa2f`. The disposable DNS profile uses `https://content.kiosk.test:29643`, server `36cceb788e7f8e2a956d44033aff0da4`, group `mvp-lan-2182419`, CA `075f94ee3fcbfbec0210b464d9dc25d3aab4273c96ada0a2d5ecf3ff5afeb1c0`. Both differ from the PC5 binding in all four fields and in the group signing key.
- Device `dfe6b41d4ffd0ce26bc7e507c8517b5d` is absent from both MVP delivery registries, queried read-only. No application connection error was recorded in the inspected logs. The earlier [test trust log](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/evidence/pc5-webview.log) records `InvalidDestinationPath` from `Import-Certificate` before the WebView check.
- The staged WebView2 executable at `C:\KioskMvpLan-2182419\shell\KioskOfflineDisplay.exe` matches the candidate SHA-256 `11c79e2b11cd427e685f09bbb10d8b00715279b8f889840718bd31f7b94db35c`. The retained client profile was left intact. Both address transitions still need the authorized disposable baseline.

## LAN transition readiness

- Branch `MVP`, source `2182419216a6571632c13c268a0c9345fedc1f50`. The worktree has the existing MVP ledger update and an empty index.
- Pinned SSH reached PC4 at `192.168.0.109` and PC5 at `192.168.0.108`. PC4 runs the candidate host on the existing DHCP adapter.
- The candidate Windows archives and the installed virtual Android APK match the recorded artifact hashes. The WebView2 shell on PC5 matches the candidate.
- PC5's retained Windows binding targets the previous fixture on port `18443`. The MVP fixture has no registered client or trusted test root on PC5.
- Android AVD `emulator-5580` has the v8 candidate and no delivery registration. There is no paired two-client baseline or initial playback to retain.
- PC4's existing IP profile serves both ports through the new address under the original TLS identity. Strict verification rejects using the new address as the HTTPS identity.
- Both the same-subnet DHCP change and the second virtual subnet transition are blocked at baseline. No transition, publication, certificate install or re-enrollment ran.
- The task AVD was stopped. Use an already-paired MVP test profile, or obtain approval to prepare one disposable stable-name profile and pair both clients once before either transition.
- [Readiness evidence and build identities](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/evidence/transition-readiness/REPORT.md). Reliable context telemetry is unavailable.

## LAN address recovery

- Baseline `af8c7490414cd6e08c4ebafa451d28077e591f4f` is retained at `recovery/mvp-lan-roaming-20261201`. The built MVP source is `2182419216a6571632c13c268a0c9345fedc1f50`.
- PC4 Content and Maintenance were bound to the old IPv4. Content discovery was off and the firewall scope referenced the former subnet.
- The retained PC4 services now use the LAN overlays. Both original ports pass strict HTTPS through the new address. The original configuration and certificate hashes match.
- PC5 found PC4 through production UDP discovery and received the unchanged Content origin.
- Isolated named and IP profiles passed strict TLS on PC4. Incorrect DNS, IP identity and issuer were refused. Combined peer calls and DNS SAN renewal also passed focused tests.
- Final Windows packages, signed universal APK, and the AVD v7-to-v8 data preservation result are in the [evidence index](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/evidence/LAN_RECOVERY.md).
- PC5 WebView qualification needs the disposable Windows user CA. The real DNS update, DHCP and segment shift, and fresh signed MP4 playback on the virtual clients remain open.
- [Setup and recovery](MVP_DEVICE_ACCESS.md#managed-dns-profile-and-address-changes) explain both profiles. The evidence index gives exact PC4 rollback and the next test action.
- The restored PC4 tasks remain active. Temporary proof listeners and rules were removed, the virtual adapters were restored, and the AVD was stopped.
- Reliable context telemetry is unavailable.

## Short first-connection code

- Branch `MVP` started this block clean at `d54d24e72cf6b203b978180101538d1aec259464`, preserved as `recovery/mvp-short-code-20261201`.
- First connection now uses a server-reserved two-digit group slot and a four-symbol device-generated J-PAKE secret. The QR includes the full request ID.
- The signed-in phone reviews one exact request and the new device keeps the approved choice of sign-in, Kiosk or TV.
- Fourteen-digit onboarding, ten-digit repeat sign-in, the independent bootstrap fallback and retained registrations keep their existing routes.
- Focused source checks cover joint QR/manual attempt limits, a leading zero, replay, isolated slot selection, expiry and slot reuse.
- Final artifacts and evidence are recorded in the [qualification index](C:/Users/-/KioskDevelopment/mvp-short-code-20261201/evidence/ONBOARDING.md). See the [setup and upgrade instructions](MVP_DEVICE_ACCESS.md).
- On the two Android 17 AVDs the signed-in phone approved only the selected short-code request. The intended target joined in Kiosk mode. The unselected request remained pending.
- The displayed QR decoded to the exact ID and code. Its decoded payload completed TV enrollment through the installed WebView. The virtual camera did not decode its preview. A reused slot rejected the previous QR ID.
- PC4 timed out on SSH connection. PC5 timed out on the SSH banner. Physical devices were excluded.
- Next: verify interactive Windows on the assigned VMs after SSH access is restored. The virtual camera check remains open. Reliable context telemetry is unavailable.
