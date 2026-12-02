# Kiosk capability map for MVP

Use this map when planning work on the `MVP` branch. It identifies reusable
Kiosk components, the scope supported by recorded evidence and the checks
still required. Read the [specification](TZ_RECONCILED.md) and
[owner decisions](ARCHITECTURE.md#supplemental-owner-decisions) for requirements.
[MVP progress](MVP_PROGRESS.md) identifies the exact current candidate and
local evidence. The [stage ledger](TZ_PROGRESS.md) preserves older formal
acceptance with its original limits.

## Delivery and day-to-day use

| Capability | Reuse in Kiosk MVP | Evidence and boundary |
| --- | --- | --- |
| Local host and Windows installation (§§3–5) | Use the packaged Content and Maintenance host and Windows Connect from the exact kit. Reuse the [Launcher and SCM service tooling](../kiosk/launcher/README.md#supported-packaged-installation-migration-and-https) when the selected installation uses that layout. | Verified HTTPS startup and several installed steps are in the [MVP ledger](MVP_PROGRESS.md). Full clean installation through first signed playback remains an end-to-end gate. |
| Windows Kiosk and Android Kiosk/TV (§§3–5, 17) | Reuse the [Windows display client](../kiosk/display/README.md), [universal Android build](../android/README.md#build-prerequisites-and-commands), and shared renderers. | Record touch, TV controls, playback and actual audio against the installed target. An AVD and a physical device provide different evidence. |
| Connection, registration and recovery after a network change (§§5–7, 18) | Use [device access](MVP_DEVICE_ACCESS.md), manual address, discovery, QR/short code, public bootstrap fallback and verified group identity. Preserve enrollment and signed content on a route change. | Qualify both Content and installed Maintenance after a DHCP address change and a second ordinary LAN, with no manual DNS or client reconfiguration. Earlier candidates cover DHCP-only Content recovery and managed-DNS Maintenance in separate controlled runs. |
| Accounts, screen roles and group permissions (§§6–8, 18) | Reuse [Maintenance sessions and device sign-in](MVP_DEVICE_ACCESS.md#sign-in-from-a-trusted-phone). Keep display registration separate from personal sign-in. Preserve password sign-in, opt-in remembrance, session removal and device revocation. | Record acceptance for the installed path, role and group. Compare trust and session evidence with the current matrix. |
| Events, Tags, media, languages and existing routes (§§2, 9, 17, 23) | Reuse [Events](../kiosk/features/events/README.md), [Admin](../kiosk/features/admin/README.md), [public API](../kiosk/features/api/README.md), existing data and shared templates. The feed guide covers JPG/PNG gallery, MP4, text, tags and local Russian/English selection. | Verify compatibility with retained data and renderer admission when changing the route, payload, media preparation or translations. |
| Drafts, preview, signed release and screen assignments (§9) | Use the [feed workflow](MVP_GUIDE.md#prepare-publish-and-display), [publication preparation](../kiosk/publication/README.md) and installed native review. Preserve the last approved version while edits remain drafts. | Review, explicit confirmation, delivery receipt and content visible on an actual screen are separate observations. Standalone worker or synthetic parser evidence leaves the installed approval gate open. |
| Delivery, transfer resume, cache and rejected content (§§9–11) | Reuse the [native delivery contract](../contracts/device-delivery-v1/README.md), [transfer resume](../contracts/device-delivery-v1/TRANSFER_RESUME.md), verified storage and the [offline restart check](OFFLINE_RESTART_CHECK.md). | The stage ledger records bounded Stage 5 acceptance. Verify first activation, continuity on loss/restart, refusal and return to a fresh release for the affected candidate. |
| Reactions and anonymous feedback (§9) | Use the [operator and visitor workflow](MVP_GUIDE.md#prepare-publish-and-display). Preserve retry semantics and existing feedback handling. | Test the observable response and the server record. A retry of the same feedback operation should produce one record. |
| TLS, authority custody and trust lifecycle (§18) | Use [TLS operations](LAN_TRANSPORT.md), [Maintenance lifecycle](../kiosk/maintenance/README.md#tls-lifecycle-and-offline-recovery) and the [trust reference](../kiosk/trust/README.md). Retain strict cert, group and signature checks across device and server changes. | Keep setup, renewal, expiry, recovery and repinning evidence tied to the exact approved site and operator path. Older pilot results keep their original boundaries. |
| Technical diagnostics, incidents and retry (§19) | Use the [operator guide](MVP_GUIDE.md#use-diagnostics) and [implementation reference](../kiosk/maintenance/README.md#technical-diagnostics). Preserve bounded local queues, export, time correlation and duplicate-safe forwarding. | The MVP ledger records the server, compiled Windows and Android component checks. Verify each artifact includes diagnostics before relying on it in an installed run. |

## Existing foundations and remaining project scope

| Capability | Read before selecting work | Scope boundary |
| --- | --- | --- |
| Pages, reusable datasets, layout profiles and shared WebView review (§§9.5–9.7, 17.1) | [Pages contract](STAGE6_PAGE_RELEASE_CONTRACT.md), [architecture](ARCHITECTURE.md) and [stage evidence](TZ_PROGRESS.md) | Reuse the integrated server, Windows and Android code. Stage 6 formal acceptance and the live paths recorded as open still require evidence. Changes to the shared contract need both client checks. |
| Updates, compatibility and rollback (§§15–16) | [Installed update procedure](../kiosk/launcher/README.md#supported-packaged-installation-migration-and-https), [candidate update procedure](MVP_DEVICE_ACCESS.md#update-an-existing-installation) and [stage evidence](TZ_PROGRESS.md) | A bounded manual offline Windows update slice has acceptance. Treat full rollout, cross-platform coverage, incompatible data migrations and production activation according to their own approval and evidence. |
| Data durability, backup and recovery (§12) | [Recovery guide](DEVELOPMENT_RECOVERY.md#runtime-data-and-identity), [Launcher operations](../kiosk/launcher/README.md#supported-packaged-installation-migration-and-https) and [trust recovery](../kiosk/trust/README.md#recovery-single-administrator-password-protected-backup) | Keep source recovery, installed data backups and credential recovery distinct. Use the approved specification for individual-record restore, portable export, retention, disk limits and any missing acceptance. |
| Server failover, relocation and modular extensions (§§13–14) | [Maintenance placement and relocation](../kiosk/maintenance/README.md#placement-and-relocation), [module boundaries](ARCHITECTURE.md#module-boundaries) and the [specification](TZ_RECONCILED.md) | Start from the retained design and implementation where applicable. Replication, failover, third-party module isolation and administrative extensions each need a separately selected and proven path. |
| Performance, audit and deployment qualification (§§19–25) | [Source measurements](../README.md#local-mvp-baseline-measurement), [lab workflow](TWO_PC_WORKFLOW.md) and the [specification](TZ_RECONCILED.md) | Technical events, signed publication history and a full user-action audit have separate acceptance. Production rollout, scale, duration and physical-device results require their own evidence. |

## Use the map for a change

1. Name the user journey, affected Kiosk behavior, requirement and existing
   modules before editing. Check both this map and the current ledger for
   shared implementation and evidence.
2. Keep the existing source, data and client compatibility in the sole
   `MVP` checkout. Preserve accepted behavior within its verified scope.
3. For each changed path, record source checks, packaged build, installed
   observation and any physical-device result that the criterion requires.
   Keep the same distinction for carried-forward evidence.
4. Link new evidence in the existing MVP ledger through the established
   project workflow. Update this map when the behavior, implementation
   reference or qualification boundary changes.
