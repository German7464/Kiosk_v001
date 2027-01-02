# Windows, Samsung and TV lab

## Daily source deployment

Use [DEV deployment](DEV_DEPLOYMENT.md) for the PC4 server and PC5 client. Check `dev.ps1 status` before development and follow the [mandatory deployment rule](../AGENTS.md#mandatory-daily-dev-deployment-for-every-codex-session). Keep installed LAB and release evidence separate.

## Development devices

**PC4 and PC5 run in VirtualBox on a dedicated VM host.** The development laptop connects to each Windows guest over the LAN using SSH. Leave any older VM copies on the laptop powered off. For Android work, connect the dedicated physical Samsung test phone to the laptop by USB and use Android Debug Bridge (ADB).

| Target | Authorized work | Evidence to collect |
| --- | --- | --- |
| Development laptop | Work in the [assigned checkout](../AGENTS.md#assigned-working-copy). Run builds, isolated servers, Chrome profiles, SSH, ADB and the second Windows client including Portable. | Reproduction commands, test identities, Windows client version, second-screen delivery and offline playback. |
| PC4 on the VM host | Run the server and primary kiosk for the [Windows pair](../PLANS.md#c-keep-two-windows-screens-playing-offline). Start, configure, install builds, update, snapshot, reboot, interrupt, isolate its network and restore as assigned. | OS build, tested artifact, startup, correct data after migration, offline restart, recovery and local access. |
| PC5 on the VM host | Verify SSH access. Use PC5 for the role assigned in the current task, such as the server in a two-computer test. | Guest identity, assigned role, tested build and results from each client. |
| Dedicated Android test phone (Samsung) | Use [USB and ADB](#samsung-by-usb-with-adb) to install, upgrade, relaunch, clear test state, change test settings, reboot and recover as needed. Check both app and browser. | Model, Android and app versions, touch and keyboard behavior, permissions, real pairing, reconnect, draft and publication outcome. |

The owner assigns the devices and scope. Routine work within that assignment needs no further approval. The owner reports backups for PC4 and the phone and permits recovery of both across sessions on this assignment. Preserve evidence before resetting either to a known test state. This recovery permission covers neither PC5 nor the VM host. Keep retained installs, unrelated processes and other devices intact. Keep device serials, IP inventories, credentials and sensitive screenshots out of Git.

## Test sequence

1. From the laptop, [verify SSH access](#connect-with-ssh) to each assigned guest and [identify the phone](#samsung-by-usb-with-adb) for Android checks. A missing target blocks only its checks. Follow the [retry limits](CODEX_WORKFLOW.md#stop-repeating-failed-work).
2. On PC4 verify isolated install, start and stop. Check the actual guest OS before claiming Windows 10 or 11. Use a disposable administrator and synthetic test posts, a draft and a story with sound. Keep the original .14 behavior separate from the new [acceptance plan](../PLANS.md).
3. Serve on the approved lab interface. Use the laptop client for the two-screen test. Change only the interface and cold-start both clients without a reachable server, including on PC4 itself. Before disconnecting a guest, confirm access to its console on the VM host so the link can be restored if SSH drops. Reconnect and verify recovery.
4. Use the phone for touch, permission, QR and typed-code paths. Verify LAN discovery and transfer over Wi-Fi directly to PC4. An ADB reverse connection reaches a service on the laptop. It cannot prove discovery, direct PC4 access or LAN recovery.
5. Interrupt a publication reply. Verify one stored post and its recipients. Disconnect one of two selected screens before a new send and confirm both delivery counts after it rejoins. Record the route used for each observation.
6. For [11](../PLANS.md#d-publish-from-an-approved-computer-or-phone) the owner approved Android TV emulation plus the designated physical Samsung on 2026-12-23. Use existing AVDs first. Separate remote key injection, digital audio and wake behavior on the emulator from the physical phone. Future compatibility work includes physical televisions, their remotes, speakers, vendor boot restrictions and HDMI or power behavior. Human observation remains a separate requirement.

## Pilot acceptance on owner devices

This section describes the .14 pilot and its browser-based login. For the new restricted mode use [checks 15–18](../PLANS.md#e-deliver-to-selected-screens-and-protect-management) instead. These historical examples do not assign additional devices.

Use the release identified in the [operator guide](PILOT_OPERATOR.md), with disposable data on the approved closed Wi-Fi. Physical and separate-device LAN acceptance are still open for .14. Record Chrome emulation separately.

- **Xiaomi and Fully Kiosk.** Use the [operator's Start URL setup](PILOT_OPERATOR.md#2-first-publication-and-display). Record the model, OS, WebView and Fully version. Verify three story cycles with audible MP3, recovery of the same photo after a temporary failure, reconnect after a Wi-Fi interruption and playback after a device restart. Check the physical remote volume and fullscreen controls.
- **Samsung.** In Chrome sign in through `/admin/login` on the same approved Wi-Fi. Test portrait, landscape, the on-screen keyboard, JPG and MP3 upload, protected preview and draft recovery after reconnecting.
- **Windows and network.** Verify that the chosen IPv4 address belongs to the test interface and only approved devices reach the configured port. Check public displays, the admin sign-in prompt, refreshed links after an address change and Windows sign-in autostart if enabled.

## Before a run

Check the current assignment and private inventory. A guest address may change after a network change, resume or reboot. Verify the SSH host key and the hostname on each connection. For VirtualBox operations, also match the guest name and UUID on the dedicated VM host. A local VirtualBox listing on the laptop describes only its old copies.

Use the [assigned source checkout](../AGENTS.md#assigned-working-copy) and [isolated data](TESTING.md#isolated-data). For a native EXE check, use a verified starter or a development build with a disposable installation, free port and private browser profile. Leave retained installations and other browser sessions running. Use the [managed Chrome command](TESTING.md#managed-windows-browser-checks) for automated local tests. It provides its own SQLite, server and browser profile.

## Find the current PC4 or PC5 address

On the **development laptop**, use the current address supplied by the owner or resolve the assigned guest by name. Replace `PC4` with `PC5` for the other guest. Confirm the result with the [SSH check](#connect-with-ssh).

```powershell
$guestName = 'PC4'
[System.Net.Dns]::GetHostAddresses($guestName) | Where-Object { $_.AddressFamily -eq 'InterNetwork' }
```

If the address is missing or ambiguous, use the VirtualBox console **on the dedicated VM host**. Match the guest to the host's inventory, then run `hostname` and `ipconfig` inside that guest. Choose the LAN interface reachable from the laptop. Start a stopped guest on the VM host only when the assignment calls for it. If the host is unavailable, record the affected check as blocked and leave the laptop copies off.

## Connect with SSH

From the laptop, connect directly to the assigned Windows guest using its existing account and verified host key. The following aliases are examples for initial setup. Place host-specific rules before any general rule in `%USERPROFILE%\.ssh\config`. Replace the example addresses and usernames with the current guest endpoints and assigned accounts.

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
$guestAlias = 'kiosk-pc4'
ssh -G $guestAlias | Select-String '^(hostname|port|hostkeyalias|stricthostkeychecking) '
ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes $guestAlias hostname
```

With these example aliases, expect `PC4` for `kiosk-pc4` and `PC5` for `kiosk-pc5`. Require a successful exit and the expected hostname before working on the guest. Stop on any identity mismatch. Never disable host verification. On a timeout, test the current guest address and SSH port with `Test-NetConnection`, then use the VM host's console to check the SSH service inside the guest. Continue independent checks if a device is unavailable.

## Test server and Samsung over Wi-Fi

For a visible Windows, LAN or USB check, use the disposable Windows build's **Settings** to choose a free port, for example `5010`. Select `127.0.0.1` for local or ADB work. For a Wi-Fi check bind to the IPv4 address of the assigned test interface and apply the [pilot access scope](PILOT_OPERATOR.md#2-first-publication-and-display). Restart the test server after changing the bind. Create the disposable administrator through **Administrator**.

From the client, open the exact server address and port with `/api/version`, then `/kiosk`, `/kiosk/feed` and `/tv`. For a Wi-Fi failure check the current address, route, client isolation and scoped firewall rule. Use the USB route below to check rendering separately. When starting a technical CLI test, verify readiness on its configured interface. [CLI reference](LAUNCHER.md#build-and-cli)

## Samsung by USB with ADB

Connect the dedicated Samsung test phone to the development laptop by USB. Confirm its identity on every run before installing or changing anything. Use Android SDK Platform-Tools on the laptop. If `adb` is absent from PATH, use `adb.exe` in the selected Android SDK's `platform-tools` directory. Keep the laptop test server on `127.0.0.1:5010` for this example.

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
