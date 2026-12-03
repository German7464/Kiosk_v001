# MVP device access

Start with the [MVP guide](MVP_GUIDE.md) and [MVP progress](MVP_PROGRESS.md). For an installation, use `START-RU.md` from the exact candidate kit. The component references below provide detail when the MVP instructions need clarification.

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

## Existing managed DNS profiles

The named profile is available for existing deployments with managed DNS.
Its prior qualification used lowercase Content and Maintenance names in a
site resolver that followed the server's DHCP lease. The setup refuses `.local`
pending separate Windows and Android WebView qualification. The MVP release
gate uses the ordinary LAN procedure under **Changes after initial setup**.

Pass the exact origins and each permitted private IPv4 network to the packaged
host setup. Use the existing credential-input procedure in the
[host installation instructions](../kiosk/launcher/README.md#supported-packaged-installation-migration-and-https).

```powershell
& '.\KioskMaintenanceHost.exe' create-lab --mode combined --root 'C:\KioskMvp\host' `
    --content-origin 'https://content.kiosk.example:29543' `
    --maintenance-origin 'https://maintenance.kiosk.example:29553' `
    --lan-network '192.168.10.0/24' --lan-network '192.168.20.0/24' `
    --lan-label 'Kiosk' --group 'site-a'
```

Supply the administrator password through the existing host command input.
The local certificate authority issues distinct DNS SAN leaves for the exact
names. Install its independently verified public root through ordinary browser
trust configuration. Maintain DNS records and use each configured origin in
Windows WebView2, Android WebView and the device bootstrap. On a Combined host
the services call their exact peer origin over loopback, including Content CSR
renewal and Maintenance notifications. Separated services use normal DNS, TLS
and service authentication.

Caddy listens on IPv4 while Waitress remains on loopback. The edge restricts
requests to the configured private CIDRs and local service calls. Apply inbound
Windows firewall rules to **the assigned LAN adapter**, the same remote CIDRs,
the exact Caddy executable and its two HTTPS ports. Scope the Content host's
UDP 47751 discovery rule to the same adapter and CIDRs. Use the path and
protocol filters for the actual installation. Confirm default inbound block
and review any broader existing rules for these ports before opening access.
Repeat the scoped rules for the two hosts in a Separated deployment.
See the [Windows firewall parameters](https://learn.microsoft.com/en-us/powershell/module/netsecurity/new-netfirewallrule).

### Keep an existing IP profile

Back up both service configurations. To enable the DHCP-safe listeners for a
Combined IP installation, add the following structure to each side, supplying
that side's **other service's** exact saved origin. Omit the local peer for
Separated services.

```json
{
  "LAN_HTTPS": {
    "networks": ["192.168.10.0/24", "192.168.20.0/24"],
    "local_peer_origin": "https://192.168.10.124:29553"
  }
}
```

In Content, enable `LAN_DISCOVERY` with its exact signed Content origin and a
public label. Retain the existing certificates, registrations, origins and
keys. Create the scoped firewall rules first, then restart only the two Kiosk
services and verify both edge listeners. For rollback, restore the two config
copies and restart the same services.

The native displays revalidate a saved LAN route against the enrolled TLS
identity and signed group whenever they reconnect. A failed route leaves the
last verified feed available. An enrolled Windows or Android Maintenance window
can make the same verified move when the saved profile uses the installation's
literal IPv4 identities. It keeps the original HTTPS address on screen and
connects to the newly discovered LAN address. Windows can verify an alternate
IPv4 discovery hint for a named origin. Android named profiles use the site
resolver.

### Move an IP installation to managed DNS

Treat this as a separate cutover. Back up the two service configurations,
verified site data, current trust material and retained device state before
preparing a parallel named installation. Original IP origins are part of
signed authority, enrollment and publication records. Switching them requires
an explicitly approved trust reissue and device transition. An in-place
origin rewrite is unsupported. Switch only after validating the named
installation and recording a rollback to the original IP profile. Retain
the original service state and DNS and firewall settings until that check
passes. Address changes within the named profile require only the site's DNS
update and network reachability.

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
4. If the OS WebView requires the site's public CA, approve the verified
   certificate in the platform's trust UI. On Android, open **CA setup**, save
   `Kiosk-installation-ca.crt`, and select it under **Install a certificate →
   CA certificate** in Android Settings. Android may ask you to unlock the
   device. Return to Kiosk and retry sign-in. A failed TLS check blocks the
   WebView.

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

## Changes after initial setup

For MVP qualification, pair each client once on an ordinary local network.
Exercise a server-only DHCP address change and then move the same server and
clients to a second local subnet. Windows and Android must rediscover the same
trusted installation without manual DNS records, static leases, URL edits,
another installation or another enrollment. Confirm a fresh signed release and
successful access from each installed Maintenance window. Retain the same group,
device registration, TLS and publication trust. Record the network conditions,
exact builds, new and old routes, receipts and observed display in the
[MVP ledger](MVP_PROGRESS.md).

Use the technical diagnostic journal to correlate route recovery, TLS validation,
WebView navigation and the first fresh release. The HTTPS address in the
Maintenance window is the enrolled identity. To verify the newly discovered TCP
address, use the listener and client or server connection evidence. After a
Windows reboot, Kiosk may require independent UTC confirmation before issuing a
Maintenance voucher or accepting fresh signed content. Verify UTC independently
and use **Confirm time** in KioskConnect when prompted. The enrolled device and
its last accepted feed are retained.

## Update an existing installation

Reuse the current Windows state root and WebView2 runtime with the new portable
files. Retain the previous binaries as the recovery copy. Update only the
matching Android package in place with a higher version code and the same signer.
Verify the version and signer in the matching kit and ledger. Keep the installed app and its data,
including bootstrap, device enrollment, signed display cache and publisher
trust. Do not downgrade Android by uninstalling it.

## Qualification boundary

See [MVP progress](MVP_PROGRESS.md) for the current candidate evidence and open
checks. The [short-code evidence index](../logs/archive/workspace/mvp-short-code-20261201/evidence/ONBOARDING.md)
records the earlier onboarding fixture and artifact hashes. The logical HTTPS
origin, group and certificate identity remain fixed when a native client changes
its route. A browser using a literal old IP for Maintenance needs separate
qualification for WebView reconnection.
