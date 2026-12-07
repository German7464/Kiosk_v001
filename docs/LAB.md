# Windows, Samsung and TV lab

## Pilot acceptance on owner devices

Use the release identified in the [operator guide](PILOT_OPERATOR.md), with disposable data on the approved closed Wi-Fi. Physical and separate-device LAN acceptance are still open for .14. Record Chrome emulation separately.

- **Xiaomi and Fully Kiosk.** Use the [operator's Start URL setup](PILOT_OPERATOR.md#2-first-publication-and-display). Record the model, OS, WebView and Fully version. Verify three story cycles with audible MP3, recovery of the same photo after a temporary failure, reconnect after a Wi-Fi interruption and playback after a device restart. Check the physical remote volume and fullscreen controls.
- **Samsung.** In Chrome sign in through `/admin/login` on the same approved Wi-Fi. Test portrait, landscape, the on-screen keyboard, JPG and MP3 upload, protected preview and draft recovery after reconnecting.
- **Windows and network.** Verify that the chosen IPv4 address belongs to the test interface and only approved devices reach the configured port. Check public displays, the admin sign-in prompt, refreshed links after an address change and Windows sign-in autostart if enabled.

## Before a run

Use the laptop for development, SSH and ADB. PC4 and PC5 are persistent Windows VMs. The same guest may have a different IP after a Wi-Fi change, resume or reboot. Identify it by its recorded VirtualBox UUID, hostname, SSH alias and verified host key. Keep passwords, private keys and the local inventory out of Git.

Use the [assigned source checkout](../AGENTS.md#assigned-working-copy) and [isolated data](TESTING.md#isolated-data). For a native EXE check, use a verified starter or a development build with a disposable installation, free port and private browser profile. Leave retained installations and other browser sessions running. Use the [managed Chrome command](TESTING.md#managed-windows-browser-checks) for automated local tests. It provides its own SQLite, server and browser profile.

## Find the current PC4 or PC5 address

On the VirtualBox host, list VMs and ask Guest Additions for the address of the matching UUID.

```powershell
$vbox = Join-Path $env:ProgramFiles 'Oracle\VirtualBox\VBoxManage.exe'
& $vbox list vms
& $vbox list runningvms
$vmId = Read-Host 'Assigned VM UUID without braces'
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
ssh -G kiosk-pc5 | Select-String '^(hostname|port|hostkeyalias|stricthostkeychecking) '
ssh kiosk-pc4 hostname
ssh kiosk-pc5 hostname
```

Compare the hostname with the inventory. On a timeout, test that alias's resolved address and port with `Test-NetConnection`, then check the guest console and SSH service. If one device is unavailable, record the missing result and continue independent local checks.

## Test server and Samsung over Wi-Fi

For a visible Windows, LAN or USB check, use the disposable Windows build's **Settings** to choose a free port, for example `5010`. Select `127.0.0.1` for local or ADB work. For a Wi-Fi check bind to the IPv4 address of the assigned test interface and apply the [pilot access scope](PILOT_OPERATOR.md#2-first-publication-and-display). Restart the test server after changing the bind. Create the disposable administrator through **Administrator**.

From the client, open the exact server address and port with `/api/version`, then `/kiosk`, `/kiosk/feed` and `/tv`. For a Wi-Fi failure check the current address, route, client isolation and scoped firewall rule. Use the USB route below to check rendering separately. When starting a technical CLI test, verify readiness on its configured interface. [CLI reference](LAUNCHER.md#build-and-cli)

## Samsung by USB with ADB

USB debugging is enabled on the assigned Samsung. The laptop has Android Studio and SDK Platform-Tools. If `adb` is absent from PATH, use `adb.exe` in the selected Android SDK's `platform-tools` directory. Keep the laptop test server on `127.0.0.1:5010` for this example.

```powershell
adb devices -l
$samsungSerial = Read-Host 'Serial of the assigned Samsung in adb devices -l'
adb -s $samsungSerial get-state
adb -s $samsungSerial shell getprop ro.product.model
adb -s $samsungSerial reverse --list
adb -s $samsungSerial reverse --no-rebind tcp:15000 tcp:5010
```

Confirm the serial, model and `device` state before adding the reverse rule. If the device is `unauthorized`, verify the laptop and approve its request on the unlocked phone. If `15000` is occupied, choose a free phone port. On Samsung, open `http://127.0.0.1:15000/api/version` in Chrome, then the display route on the same address. `15000` is the phone port and `5010` is the laptop port. [Android Debug Bridge](https://developer.android.com/tools/adb) · [ADB reverse](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md)

At the end remove only the reverse rule created for this run.

```powershell
adb -s $samsungSerial reverse --remove tcp:15000
adb -s $samsungSerial reverse --list
```

## Record and finish

Follow the [browser walkthrough](TESTING.md#browser-walkthrough). Record the source or artifact ID, server and client, OS and browser or WebView, viewport, connection type, HTTP result and visible behavior. Preserve local evidence with synthetic content. Stop the disposable server and close the test browser profile. An unreachable device leaves that device scenario unverified.
