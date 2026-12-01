# MVP device access

## Set up a test site

Start the packaged Content and Maintenance services on the target LAN following
the [host installation instructions](../kiosk/launcher/README.md#supported-packaged-installation-migration-and-https).
Use the site's HTTPS origins. In Content, create the permitted kiosk and TV
display profiles, then add their IDs to the Content configuration before restart.

```json
{
  "KIOSK_ONBOARDING_PROFILES": {
    "kiosk": "site-kiosk-profile",
    "tv": "site-tv-profile"
  }
}
```

Omit a mode when this site should not offer it. Set
`ONBOARDING_MAINTENANCE_CA_FILE` in Maintenance when its public root differs
from the Content CA. Use the pre-provisioned trusted Maintenance profile on
the approving phone. Its account must have the group's device enrollment permission.
Keep site secrets and publisher keys on their existing routes.

On Windows, extract the portable package with its sibling `shell` directory and
launch the following under the interactive kiosk account. Provide the full path
to a writable state directory. Set up Microsoft WebView2 for that account.

```powershell
& '.\KioskConnect.exe' --root 'C:\KioskMvp\client-state' --shell '.\shell\KioskOfflineDisplay.exe'
```

On Android or Android TV, install the same `org.kiosk.harness.mvpfeed` APK. The
universal build has a Leanback entry and no bundled site bootstrap. The scanner
is used on the signed-in phone.

## First connection

1. In Windows Connect or Android **Connect server**, discover the server or enter
   its HTTPS origin. Ask the new device to show its QR and connection code,
   for example `07 K7XM`.
2. Scan that QR in the signed-in Kiosk phone profile, or enter the code in the
   same profile and select **Review Kiosk request**. Lowercase and an omitted
   space are accepted. Keep both initial digits, including any leading zero.
   Confirm the one displayed device and group, then select **Connect this
   device**. **Also allow one sign-in as me** is optional.
3. On the new device, choose the approved account, **Kiosk** or **TV**. The first
   choice opens Maintenance with a separate personal session. Kiosk and TV close
   that offer and wait for an authorized publication for the selected profile.
4. If the OS WebView requires the site's public CA, approve that certificate in
   the platform's trust UI using the verified site's CA. Android provides
   **CA setup**. A failed TLS check blocks the WebView.

Both approval inputs select the same five-minute request. The server reserves
one of 100 group-local numbers until expiry. If all numbers are in use, wait for
a request to expire. A new request may reuse the number. The QR carries the full
request ID, so a saved QR cannot open a replacement request. The new device
generates the remaining four symbols from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789`.
One J-PAKE attempt is allowed per request across both inputs, connections and
addresses. A failed code needs a fresh request. The client verifies the
authenticated profile and exact HTTPS origin before establishing registration.
Existing clients' fourteen-digit connection codes still work.

The alternative **Public bootstrap** option uses independently obtained
bootstrap bytes. Compare the SHA-256 and exact origin, then use the existing
Content approval and display-profile assignment. Keep the matching independent
publisher-root confirmation for signed Pages on this route.

Configure the exact Maintenance origin and CA using the existing trusted setup
for the [Windows profile](../kiosk/display/README.md#in-app-administration-windows)
or [Android publisher profile](../android/README.md). This candidate still uses
those profile entry points.

## Sign in from a trusted phone

1. In Kiosk, open the trusted Maintenance profile on an enrolled target.
2. Select **Sign in with QR or code**. The target shows its device ID and group,
   a ten-digit code, and a QR with the same code. The password form is available.
3. In the signed-in Kiosk phone profile, scan the QR or enter the ten digits.
   Compare the device and group before approving. The request expires after five
   minutes and cannot be approved twice.
4. On the target, select **Sign in as** and the displayed name. **Remember me on
   this device** is off by default. A display registration alone gives no account
   access. The current login flow uses already verified site transport.
5. To end work, select **Sign out**. **Forget sign-in on this device** also removes
   your saved permission. **Manage saved sign-ins** in the profile allows you to
   revoke that permission from another session. Device revocation is separate
   and invalidates personal sessions bound to that registration.

The device credential is kept in DPAPI or Android Keystore-protected storage.
The revocable remembered permission is stored server-side and requires a fresh
native proof of that registration before reuse. No account password or
standalone reusable saved-login token is stored by this feature.

## Update an existing installation

Reuse the current Windows state root and WebView2 runtime with the new portable
files. Retain the previous binaries as the recovery copy. Update only the
matching Android package in place with a higher version code and the same signer.
The development candidate is version code 7. Do not remove the old app or clear
its data. Retain bootstrap, device enrollment, signed display cache and publisher
trust. Do not downgrade Android by uninstalling it.

## Qualification boundary

The [local evidence index](C:/Users/-/KioskDevelopment/mvp-short-code-20261201/evidence/ONBOARDING.md)
records the tested devices, TLS fixture, source and artifact hashes. The
logical HTTPS origin, group and certificate identity remain fixed when a native
client changes its route. If a browser uses a literal old IP for Maintenance,
reconnection of that WebView needs separate qualification.
