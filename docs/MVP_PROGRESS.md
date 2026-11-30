# MVP progress

- Branch `MVP`. The checked integration follows published media checkpoint `e549ebb753f73f5226dc6f9077392e6f37e7064f`; source identity is in the integrated test result.
- Git recovery branch `recovery/mvp-20261201` matches `5c9f955f153dc7960bafdfd515568b7a228cfb79`. The original checkout, specification and stage ledger were preserved.
- Local recovery archive `C:/Users/-/KioskDevelopment/mvp-feed-20261201/pre-mvp-local-sources.zip`, SHA-256 `dc1fcf980fe418aabbe50c33dee3081986d8d24536260b89752694cbce50ec8f`.
- Signed feed contract, draft form, trusted preview, shared playback and native kiosk reactions/feedback are integrated. Older cache renderer identities are retained for offline recovery.
- [Integrated source checks](C:/Users/-/KioskDevelopment/mvp-feed-20261201/evidence/integrated-source/results.json), [media corpus](C:/Users/-/KioskDevelopment/mvp-feed-20261201/evidence/media/corpus-results.json).
- Host and WebView2 shell built. The independent Android package `org.kiosk.harness.mvpfeed` passed signer and rehearsal bootstrap verification.
- PC4 rehearsal fixture `mvp-feed-rehearsal`, private boot state under `C:/KioskMvp-20261201/lab`, isolated from prior stage services. PC5 and handset remain separate rehearsal targets.
- Physical Windows 10 Pro touch kiosk and Xiaomi TV Max 85 2025 are unavailable at their site. Keep physical demonstration separate from rehearsal evidence.
- Next: deploy the verified packages to the isolated rehearsal, exercise signed playback and record the actual screen and recovery. Reliable context telemetry is unavailable.
