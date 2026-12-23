# Windows, Samsung and TV lab

## Development devices

For the owner-assigned SCREEN AXIS development run in the [designated checkout](../AGENTS.md#assigned-working-copy), use these resources directly. The assignment comes from the owner. A repository file alone cannot designate a machine or grant access. The owner reports backups for PC4 and the USB test phone and authorizes testing and recovery on both. This permission covers subsequent sessions on this assignment. Recheck identity after reconnecting.

| Target | Authorized work | Evidence to collect |
| --- | --- | --- |
| PC4, the designated VirtualBox Windows guest | Start, configure, install builds, update, snapshot, reboot, interrupt, isolate its network and restore as needed. Run the server and primary kiosk here. | OS build, tested artifact, startup, correct data after migration, offline restart, recovery and local access. |
| Assigned Android phone connected by USB | Use Android Debug Bridge (ADB) to install, upgrade, relaunch, clear test state, change test settings, reboot and recover as needed. Check both app and browser. | Model, Android and app versions, touch and keyboard behavior, permissions, real pairing, reconnect, draft and publication outcome. |
| Development computer | Work in the assigned checkout. Run isolated development tools, disposable servers, Chrome profiles, and the second Windows client including its portable build. | Reproduction commands, test identities, Windows client version, second-screen delivery and offline playback. |

No approval is needed for routine work in this table. Keep host data, retained installs, unrelated processes and other devices intact. PC5 and other physical equipment are outside this assignment. PC4 and the phone may be reset to a known test state when the scenario requires it. Preserve needed evidence before restoring. Do not place device serials, IP inventories, credentials or sensitive screenshots in Git.

## Test sequence

1. Confirm PC4 and the physical USB target locally. Note which machines are reachable. A missing target blocks only its checks. Follow the [retry limits](CODEX_WORKFLOW.md#stop-repeating-failed-work).
2. On PC4 verify isolated install, start and stop. Check the actual guest OS before claiming Windows 10 or 11. Use a disposable administrator and synthetic test posts, a draft and a story with sound. Keep the original .14 behavior separate from the new [acceptance plan](../PLANS.md).
3. Serve on the approved lab interface. Use the host client for the two-screen test. Change only the interface and cold-start both clients without a reachable server, including on PC4 itself. Preserve access to the guest console while exercising link failure. Reconnect and verify recovery.
4. Use the phone for touch, permission, QR and typed-code paths. Verify LAN discovery and transfer on an independent network path to PC4. An ADB reverse connection reaches a service on the development host. It cannot prove discovery, direct PC4 access or LAN recovery.
5. Interrupt a publication reply. Verify one stored post and its recipients. Disconnect one of two selected screens before a new send and confirm both delivery counts after it rejoins. Record the route used for each observation.
6. For [11](../PLANS.md#d-publish-from-an-approved-computer-or-phone) the owner approved Android TV emulation plus the designated physical Samsung on 2026-12-23. Use existing AVDs first. Separate remote key injection, digital audio and wake behavior on the emulator from the physical phone. Future compatibility work includes physical televisions, their remotes, speakers, vendor boot restrictions and HDMI or power behavior. Human observation remains a separate requirement.

## Pilot acceptance on owner devices

This section describes the .14 pilot and its browser-based login. For the new restricted mode use [checks 15–18](../PLANS.md#e-deliver-to-selected-screens-and-protect-management) instead. These historical examples do not assign additional devices.

Use the release identified in the [operator guide](PILOT_OPERATOR.md), with disposable data on the approved closed Wi-Fi. Physical and separate-device LAN acceptance are still open for .14. Record Chrome emulation separately.

- **Xiaomi and Fully Kiosk.** Use the [operator's Start URL setup](PILOT_OPERATOR.md#2-first-publication-and-display). Record the model, OS, WebView and Fully version. Verify three story cycles with audible MP3, recovery of the same photo after a temporary failure, reconnect after a Wi-Fi interruption and playback after a device restart. Check the physical remote volume and fullscreen controls.
- **Samsung.** In Chrome sign in through `/admin/login` on the same approved Wi-Fi. Test portrait, landscape, the on-screen keyboard, JPG and MP3 upload, protected preview and draft recovery after reconnecting.
- **Windows and network.** Verify that the chosen IPv4 address belongs to the test interface and only approved devices reach the configured port. Check public displays, the admin sign-in prompt, refreshed links after an address change and Windows sign-in autostart if enabled.

## Before a run

Use the development computer for SSH (remote console) and ADB. PC4 and PC5 are persistent Windows virtual machines. Target only the assigned one. The same guest may have a different IP after a Wi-Fi change, resume or reboot. Identify it by its recorded VirtualBox UUID, hostname, SSH alias and verified host key. Keep passwords, private keys and the local inventory out of Git.

Use the [assigned source checkout](../AGENTS.md#assigned-working-copy) and [isolated data](TESTING.md#isolated-data). For a native EXE check, use a verified starter or a development build with a disposable installation, free port and private browser profile. Leave retained installations and other browser sessions running. Use the [managed Chrome command](TESTING.md#managed-windows-browser-checks) for automated local tests. It provides its own SQLite, server and browser profile.

## Find the current PC4 or PC5 address

For this assignment use PC4 only. Match the VirtualBox name and unique identifier (UUID) to the local inventory. The example uses an exact name of `PC4`. If the inventory gives a different display name, use the verified UUID from that inventory. A stopped guest can be started using its VirtualBox console.

```powershell
$vbox = Join-Path $env:ProgramFiles 'Oracle\VirtualBox\VBoxManage.exe'
$machines = & $vbox list vms
$machines
& $vbox list runningvms
$pc4 = @($machines | Where-Object { $_ -match '^"PC4"\s+\{[A-Fa-f0-9-]+\}$' })
if ($pc4.Count -ne 1) { throw 'Resolve the PC4 UUID from the local inventory.' }
$vmId = ($pc4[0] -split '[{}]')[1]
& $vbox guestproperty enumerate $vmId '/VirtualBox/GuestInfo/Net/*/V4/IP'
```

If the result is missing or has multiple interfaces, check `hostname` and `ipconfig` in the guest console. Use the interface reachable from the laptop. For an existing NAT forwarding rule, use its host address and assigned external SSH port. Recheck after a network change. [VirtualBox guest properties](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/vboxmanage.html#vboxmanage-guestproperty)

## Connect with SSH

Use the stable aliases in the local inventory. For initial setup, place host-specific rules before any general rule in `%USERPROFILE%\.ssh\config`. Replace the documentation addresses and usernames with the current endpoint and assigned account.

```sshconfig
Host kiosk-pc4
    HostName 192.0.2.24
    User USER_ON_PC4
    HostKeyAlias kiosk-pc4
    StrictHostKeyChecking yes
    CheckHostIP no
    ConnectTimeout 5

Host kiosk-pc5
    HostName 192.0.2.25
    User USER_ON_PC5
    HostKeyAlias kiosk-pc5
    StrictHostKeyChecking yes
    CheckHostIP no
    ConnectTimeout 5
```

Verify the host key fingerprint on the trusted guest console. For a Windows Ed25519 host use `ssh-keygen -lf "$env:ProgramData\ssh\ssh_host_ed25519_key.pub"`. Record the verified public key under its `HostKeyAlias` in local `known_hosts`. Keep the alias and key when the IP changes. Change `HostName` or pass `-o HostName=...` for one connection. If a key differs, verify the VM UUID and fingerprint before changing `known_hosts`. [OpenSSH configuration](https://man.openbsd.org/ssh_config) · [Windows OpenSSH host keys](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh-server-configuration)

```powershell
ssh -G kiosk-pc4 | Select-String '^(hostname|port|hostkeyalias|stricthostkeychecking) '
ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes kiosk-pc4 hostname
```

The non-interactive probe uses configured authentication. If that path is unavailable, use the trusted guest console or existing local credentials. Never disable host verification. Compare the hostname with the inventory. On a timeout, test that alias's resolved address and port with `Test-NetConnection`, then check the guest console and SSH service. If one device is unavailable, record the missing result and continue independent local checks.

## Test server and Samsung over Wi-Fi

For a visible Windows, LAN or USB check, use the disposable Windows build's **Settings** to choose a free port, for example `5010`. Select `127.0.0.1` for local or ADB work. For a Wi-Fi check bind to the IPv4 address of the assigned test interface and apply the [pilot access scope](PILOT_OPERATOR.md#2-first-publication-and-display). Restart the test server after changing the bind. Create the disposable administrator through **Administrator**.

From the client, open the exact server address and port with `/api/version`, then `/kiosk`, `/kiosk/feed` and `/tv`. For a Wi-Fi failure check the current address, route, client isolation and scoped firewall rule. Use the USB route below to check rendering separately. When starting a technical CLI test, verify readiness on its configured interface. [CLI reference](LAUNCHER.md#build-and-cli)

## Samsung by USB with ADB

Identify the current USB test phone each run. Historical Samsung results do not identify the connected phone. Use Android Studio SDK Platform-Tools on the development computer. If `adb` is absent from PATH, use `adb.exe` in the selected Android SDK's `platform-tools` directory. Keep the laptop test server on `127.0.0.1:5010` for this example.

```powershell
adb devices -l
$phoneSerial = adb -d get-serialno
if ($LASTEXITCODE -ne 0 -or -not $phoneSerial -or $phoneSerial -eq 'unknown') { throw 'Resolve the assigned USB target first.' }
$phoneState = adb -s $phoneSerial get-state
if ($LASTEXITCODE -ne 0 -or $phoneState -ne 'device') { throw 'USB phone is unavailable.' }
adb -s $phoneSerial shell getprop ro.product.model
adb -s $phoneSerial reverse --list
```

The `-d` selector requires a single USB device. With multiple devices use the exact assigned serial from local inventory. Confirm the serial, model and `device` state before adding the reverse rule. If the phone reports `unauthorized`, use the trusted system approval on the unlocked phone. If physical input is necessary, record the single required action and continue independent checks. If `15000` is occupied, choose a free phone port. Only after the identity and port checks, run `adb -s $phoneSerial reverse --no-rebind tcp:15000 tcp:5010`. If creation fails, leave existing rules untouched.

On the test phone, open `http://127.0.0.1:15000/api/version` in Chrome, then the display route on the same address. `15000` is the phone port and `5010` is the laptop port. [Android Debug Bridge](https://developer.android.com/tools/adb) · [ADB reverse](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md)

At the end remove only the reverse rule successfully created for this run. Use the chosen phone port for removal.

```powershell
adb -s $phoneSerial reverse --remove tcp:15000
adb -s $phoneSerial reverse --list
```

## Record and finish

Follow the [browser walkthrough](TESTING.md#browser-walkthrough). Record the source or artifact ID, server and client, OS and browser or WebView, viewport, connection type, HTTP result and visible behavior. Preserve local evidence with synthetic content. Stop the disposable server and close the test browser profile. Clean up temporary routing and test-only host changes. Leave useful lab state resumable and record the next recoverable step in [progress](PROGRESS.md). An unreachable device leaves that device scenario unverified.
