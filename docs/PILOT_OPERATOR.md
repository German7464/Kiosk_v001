# SCREEN AXIS operator guide

## 1. First installation

Get `SCREEN-AXIS-1.0.0-light.14-Windows-x64.zip` and `SHA256SUMS.txt` from the official SCREEN AXIS GitHub Release. In PowerShell, run `Get-FileHash .\SCREEN-AXIS-1.0.0-light.14-Windows-x64.zip -Algorithm SHA256` and compare the complete digest. Extract the `Kiosk_v001` folder to a short, writable, private NTFS path under the dedicated standard Windows operator account. Keep both EXEs, `seed` and `update-trust.json` together. The EXEs run without a developer Python installation.

Open `Kiosk_v001.exe`. Check **Server** for the running status and **Updates** for *1.0.0-light.14*. Open **Administrator** and create the first administrator password. Sign in using the name shown there. Keep the installation, Windows account and browser profile private. Anyone using that Windows account can control the server, export diagnostics and reset the administrator.

## 2. First publication and display

Open **Posts** in the admin panel and create a Post or Story. Add JPEG, PNG or WebP photos, enter text and select the target screens. For a Story, arrange the frames and add MP3 if needed. Save and preview the draft before selecting **Publish**. Confirm that the assigned screens update. For a one-photo placeholder, wait for the display to retry. Check the original publication and Diagnostics if the photo remains unavailable.

Use the addresses shown in the launcher's **Server** tab. For devices on the approved Wi-Fi, select the matching **Local network** address. Copy the full URL including the port.

| Purpose | Path |
| --- | --- |
| Kiosk home | `/kiosk` |
| Kiosk post feed | `/kiosk/feed` |
| TV and Fully Kiosk Start URL | `/tv` |
| Operator sign-in on phone or computer | `/admin/login` |
| Display links and version | `/preview` |

This pilot uses HTTP for screens and administration on the same closed, trusted Wi-Fi. HTTP sends passwords, sessions and content without transport encryption. Admit only the assigned devices, permit the port only on the approved local interface or Windows Firewall scope, keep guests and untrusted devices off that network, and avoid router forwarding or Internet exposure. For work on the server computer use the local address. If the Windows IP changes, copy the new address from the launcher and update each screen's Start URL.

The admin display shortcut can retain the sign-in or end it. The feed gear asks for credentials again. Browser draft recovery uses the same browser profile and address. Keep that profile private. Hide, replace or delete a publication to stop new downloads of its former media when no other published post uses it. Recipients can still have copies they already downloaded. Publish MP3 tracks approved for distribution in full, even when playback uses an excerpt.

## 3. Stop or diagnose

Use **Stop server** and wait for accepted saves. If the time limit expires, the server remains available. Let the save finish and retry. Use **Force stop** only when an unfinished save can be interrupted. In an open editor, check the last saved revision and resume any offered browser draft after restart.

Use **Diagnostics** in the launcher to copy a summary or export the ZIP, even when the server is stopped. The same export is available after signing in at `/admin/diagnostics`. Screen messages describe the last reported activity. Confirm actual playback on the device. Share diagnostic exports only with the owner.

## 4. Update an existing installation

Use `SCREEN-AXIS-1.0.0-light.14.kiosk-update` from the official release for managed *1.0.0-light.13*, SQLite schema 1. Compare its digest with `SHA256SUMS.txt`. Save work, open **Updates**, choose the file, check the version and compatibility, then enter the current administrator credentials and select **Install**. The update verifies the signature and payload. Keep the computer powered on. Screens may pause during the restart.

After the restart, the launcher, tray and web pages use SCREEN AXIS. The stored venue name and logo and any explicitly selected palette are preserved. The new palette applies when the installation has no valid saved selection. The two starter EXE files outside `store` retain their existing Explorer icons and metadata until refreshed separately.

Every update makes a verified local recovery point. The optional copy to another private ACL-capable disk helps if the original disk fails. After an early refusal or cancellation, check the active version and export the update report. If an editor was open, return to its original URL and browser profile, check whether the save already succeeded, then restore the offered local draft if needed.

## 5. Refresh the starter EXEs on an existing installation

1. Complete the signed update and confirm you can sign in to *1.0.0-light.14*. Verify the full ZIP hash and extract the ZIP to a separate folder. Open the extracted `Kiosk_v001` folder in Explorer without starting it.
2. Save open work. Use **Stop server**, wait for the stopped status, then use **Exit** in the launcher or tray. Wait for any update or repair to finish before proceeding.
3. Keep copies of the old root `Kiosk_v001.exe` and `Kiosk_v001_cli.exe` in a separate private folder. Copy exactly those two files from the verified ZIP's `Kiosk_v001` folder into the existing installation, leaving their names and path in place. Keep `store`, `seed`, `update-trust.json`, shortcuts, and startup settings in place.
4. Open the usual shortcut and confirm version *1.0.0-light.14*. Verify the two files in Explorer **Properties → Details**. If Explorer still shows a cached icon, check again after signing out and in. A shortcut which explicitly points to a different icon retains that setting.
5. If the refreshed EXEs cannot start, close any active program and restore the two old starter EXEs from step 3. The active runtime and data stay in `store` across this refresh or reversal.

## 6. Recover with the owner

If the new launcher cannot open, keep the installation in place and give the owner `store/update-report.json`. Use the release guide's [stable-entry repair](LAUNCHER.md#repair-an-active-installation) with the current active data. If a separate owner-created copy must be restored, use an empty compatible starter and [restore the copy](LAUNCHER.md#install-and-recover). Keep the source installation and the recovery copy until the owner signs in, opens old posts and confirms current screens. Recovery folders contain the database, private media, browser profile and session key. Keep them private.
