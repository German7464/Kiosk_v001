# SCREEN AXIS operator guide

## 1. First installation

Get `SCREEN-AXIS-1.0.0-light.14-Windows-x64.zip` and `SHA256SUMS.txt` from the [official .14 release](https://github.com/German7464/Kiosk_v001/releases/tag/v1.0.0-light.14), in its **Assets** list. In PowerShell, run `Get-FileHash .\SCREEN-AXIS-1.0.0-light.14-Windows-x64.zip -Algorithm SHA256` and compare the complete digest with the line for the ZIP. Stop if they differ. Follow the organization's Windows execution policy if the EXE is blocked. Extract the `Kiosk_v001` folder to a short, writable, private NTFS path under the dedicated standard Windows operator account. Keep both EXEs, `seed` and `update-trust.json` together. The EXEs run without a developer Python installation.

Start on the approved private network, or keep the PC off the network while setting up a local-only installation. Open `Kiosk_v001.exe`. Check **Server** for the running status and **Updates** for *1.0.0-light.14*. Open **Administrator** and create the first administrator password. Sign in using the name shown there. Keep the installation, Windows account and browser profile private. Anyone using that Windows account can control the server, export diagnostics and reset the administrator.

## 2. First publication and display

Open **Posts** in the admin panel and create a Post or Story. Add JPEG, PNG or WebP photos and enter text. For a Story, arrange the frames and add MP3 if needed. Choose **Kiosk**, **TV** or **Both**. **Preview** saves a draft and shows how it will look. Select **Publish**, then check the assigned feed or TV page. For a photo placeholder, wait for the display to retry, then check the publication and Diagnostics if the photo is still unavailable.

Use the addresses shown in the launcher's **Server** tab. For devices on the approved Wi-Fi, select the matching **Local network** address. Copy the full URL including the port.

| Purpose | Path |
| --- | --- |
| Kiosk home | `/kiosk` |
| Kiosk post feed | `/kiosk/feed` |
| TV and Fully Kiosk Start URL | `/tv` |
| Operator sign-in on phone or computer | `/admin/login` |
| Display links and version | `/preview` |

This pilot uses HTTP for screens and administration on the same closed, trusted Wi-Fi. HTTP sends passwords, sessions and content without transport encryption. Admit only the assigned devices, permit the port only on the approved local interface or Windows Firewall scope, keep guests and untrusted devices off that network, and avoid router forwarding or Internet exposure. For a server used only on its own computer, set the bind address to `127.0.0.1` in **Settings** and restart the server. For approved LAN use, select the current LAN interface and scope access to the intended devices. If the IP changes, copy the new address from the launcher and update each screen's Start URL. If a device cannot connect, confirm the address, configured port, network and firewall scope.

For Fully Kiosk Browser, set **Web Content Settings → Start URL** to the launcher's LAN link ending in `/tv`. No administrator credentials are needed in that URL. The .14 acceptance used Windows and Chrome, including touch emulation. Physical TV and Fully Kiosk playback still need a device check. [Fully Kiosk Start URL](https://www.fully-kiosk.com/docs/en/configuration/web-content)

The admin display shortcut can retain the sign-in or end it. The feed gear asks for credentials again. Browser draft recovery uses the same browser profile and address. Keep that profile private. Hide, replace or delete a publication to stop new downloads of its former media when no other published post uses it. Recipients can still have copies they already downloaded. Publish MP3 tracks approved for distribution in full, even when playback uses an excerpt.

## 3. Stop or diagnose

Use **Stop server** and wait for accepted saves. If the time limit expires, the server remains available. Let the save finish and retry. Use **Force stop** only when an unfinished save can be interrupted. In an open editor, check the last saved revision and resume any offered browser draft after restart.

Use **Diagnostics** in the launcher to copy a summary or export the ZIP, even when the server is stopped. The same export is available after signing in at `/admin/diagnostics`. Screen messages describe the last reported activity. Confirm actual playback on the device. Share diagnostic exports only with the owner. For an update failure, use the separate update report below.

## 4. Update an existing installation

Use `SCREEN-AXIS-1.0.0-light.14.kiosk-update` from the same official release for managed *1.0.0-light.13*, SQLite schema 1. For a different installed version, ask the owner for a verified upgrade route. Compare its digest with `SHA256SUMS.txt`. Save open work, open **Updates**, choose the file, check the source and target versions, then enter the current administrator credentials and select **Install**. The updater verifies the package signature and payload. Keep the computer powered on. Screens may pause during the restart.

After the restart, the launcher, tray and web pages use SCREEN AXIS. The stored venue name and logo and any explicitly selected palette are preserved. The new palette applies when the installation has no valid saved selection. The two starter EXE files outside `store` retain their existing Explorer icons and metadata until refreshed separately.

The updater verifies a mandatory local recovery point before changing the active version. A separate private NTFS disk is an optional additional copy. Choose a short path with write access for the Windows operator. If the external copy fails, retry or choose another destination. The launcher can continue with the verified local point after you confirm.

| Outcome | What to do |
| --- | --- |
| Preparation with an open editor | Wait for the maintenance message. Browser-local changes and selected files can be retained in that profile. A saved server draft is available after sign-in. |
| Refusal or cancellation before activation | Verify the previous version and server state. Use **Updates → Export report** (`Выгрузить отчёт`) for the diagnostic JSON. For a path, missing file or file-in-use error, keep the existing installation and give the report to the owner. |
| Restart and editor recovery | Reopen the original URL in the same browser profile. Confirm any save or publication whose response was lost. Then select **Continue** and **Restore local changes** if offered, and review before saving. |
| Problem after activation | Keep the current installation and its data. Request the owner's repair procedure below. The permanent launcher does not automatically rewind the database. |

## 5. Refresh the starter EXEs on an existing installation

1. Complete the signed update and confirm you can sign in to *1.0.0-light.14*. Verify the full ZIP hash and extract the ZIP to a separate folder. Open the extracted `Kiosk_v001` folder in Explorer without starting it.
2. Save open work. Use **Stop server**, wait for the stopped status, then use **Exit** in the launcher or tray. Wait for any update or repair to finish before proceeding.
3. Keep copies of the old root `Kiosk_v001.exe` and `Kiosk_v001_cli.exe` in a separate private folder. Copy exactly those two files from the verified ZIP's `Kiosk_v001` folder into the existing installation, leaving their names and path in place. Keep `store`, `seed`, `update-trust.json`, shortcuts, and startup settings in place.
4. Open the usual shortcut and confirm version *1.0.0-light.14*. Verify the two files in Explorer **Properties → Details**. If Explorer still shows a cached icon, check again after signing out and in. A shortcut which explicitly points to a different icon retains that setting.
5. If the refreshed EXEs cannot start, close any active program and restore the two old starter EXEs from step 3. The active runtime and data stay in `store` across this refresh or reversal.

## 6. Recover with the owner

If the new launcher cannot open, keep the installation in place and give the owner `store/update-report.json`. Use the launcher guide's [stable-entry repair](LAUNCHER.md#repair-an-active-installation) with the current active data. If a separate owner-created copy must be restored, use an empty compatible starter and [restore the copy](LAUNCHER.md#install-and-recover). Keep the source installation and the recovery copy until the owner signs in, opens old posts and confirms current screens. Recovery folders contain the database, private media, browser profile and session key. Keep them private.
