# MVP progress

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
