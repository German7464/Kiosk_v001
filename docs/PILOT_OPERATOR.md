# Kiosk Light pilot operator guide

## 1. First installation

Ask the owner for the approved `Kiosk-Light-1.0.0-light.11-Windows-x64.zip` and its SHA-256 through the release channel. In PowerShell, run `Get-FileHash .\Kiosk-Light-1.0.0-light.11-Windows-x64.zip -Algorithm SHA256` and compare the entire digest with the owner's value. Extract the complete `Kiosk_v001` folder to a short, writable, private NTFS path under the dedicated standard Windows operator account. Keep both EXEs, `seed` and `update-trust.json` together. The EXEs run without a developer Python installation.

Open `Kiosk_v001.exe`. Check **Server** for the running status and **Updates** for *1.0.0-light.11*. Open **Administrator** and create the first Kiosk password. Sign in using the name shown there. Keep the installation, Windows account and browser profile private. Anyone using that Windows account can control the server, export diagnostics and reset the Kiosk administrator.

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

Use `Kiosk-Light-1.0.0-light.11.kiosk-update` from the owner for managed *1.0.0-light.9*, SQLite schema 1. Save work, open **Updates**, choose the file, check the version and compatibility, then enter the current Kiosk administrator credentials and select **Install**. The update verifies its own signature and contents. Keep the computer powered on. Screens may pause during the restart.

Every update makes a verified local recovery point. The optional copy to another private ACL-capable disk helps if the original disk fails. After an early refusal or cancellation, check the active version and export the update report. If an editor was open, return to its original URL and browser profile, check whether the save already succeeded, then restore the offered local draft if needed.

## 5. Recover with the owner

If the new launcher cannot open, keep the installation in place and give the owner `store/update-report.json`. Use the release guide's [stable-entry repair](LAUNCHER.md#repair-an-active-installation) with the current active data. If a separate owner-created copy must be restored, use an empty compatible starter and [restore the copy](LAUNCHER.md#install-and-recover). Keep the source installation and the recovery copy until the owner signs in, opens old posts and confirms current screens. Recovery folders contain the database, private media, browser profile and session key. Keep them private.
