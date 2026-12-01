# MVP device access

## Set up a test site

Start the packaged Content and Maintenance services on the target LAN following
the [host installation instructions](../kiosk/launcher/README.md#supported-packaged-installation-migration-and-https).
Use the site's HTTPS origins and the independently provisioned public bootstrap.
Keep site secrets and publisher keys on their existing routes.

On Windows, extract the portable package with its sibling `shell` directory and
launch the following under the interactive kiosk account. Provide the full path
to a writable state directory. Set up Microsoft WebView2 for that account.

```powershell
& '.\KioskConnect.exe' --root 'C:\KioskMvp\client-state' --shell '.\shell\KioskOfflineDisplay.exe'
```

On Android or Android TV, install the same `org.kiosk.harness.mvpfeed` APK. The
universal build has no site bootstrap asset. In Connect, discover the server or
enter its HTTPS origin, choose the independently obtained bootstrap file,
compare its SHA-256 and confirm the exact origin. Approve the existing device
enrollment from Content and assign the display profile. Preserve the existing
publisher-root confirmation for signed Pages. The Android TV app has a Leanback
entry and operates without a camera. The scanner is on the signed-in phone.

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
The development candidate is version code 4. Do not remove the old app or clear
its data. Retain bootstrap, device enrollment, signed display cache and publisher
trust. Do not downgrade Android by uninstalling it.

## Qualification boundary

The initial enrollment still requires the separate verified import. Phone-to-device
PAKE bootstrap transfer and the combined Login/KIOSK/TV choice after first
approval are open. Address discovery and existing verified display reconnect
remain in place. Reconnection of the personal WebView after a server IP change
and physical display/cache preservation on the new builds remain to be verified.
