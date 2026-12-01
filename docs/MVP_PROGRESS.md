# MVP progress

## LAN address recovery

- Baseline `MVP` at `af8c7490414cd6e08c4ebafa451d28077e591f4f` is retained at `recovery/mvp-lan-roaming-20261201`.
- PC4 console at the new `192.168.0.109` confirmed both Caddy listeners still used `192.168.1.124`, on ports 29543 and 29553.
- Explicit LAN HTTPS binds both edges independently of the lease, with configured IPv4 source networks and loopback backends.
- Combined peer calls retain the exact HTTPS identity over loopback in both directions. Separated calls follow their normal route.
- New managed DNS profiles issue and renew the exact DNS SANs. Windows and Android administrative WebViews keep their configured origins.
- Native clients persist only the verified alternate route and preserve enrollment, keys and the offline feed. The managed DNS path uses the site resolver.
- [Configuration and rollback](MVP_DEVICE_ACCESS.md#managed-dns-profile-and-address-changes) cover the named profile and retained IP installations.
- [Pinned Caddy tests](C:/Users/-/KioskDevelopment/mvp-lan-roaming-20261201/evidence/pinned-caddy.log) exercise strict HTTPS, peer routing and renewal.
- Build the combined source snapshot next, then qualify address moves and visible playback on the assigned virtual clients.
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
