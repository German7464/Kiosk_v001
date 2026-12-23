# Building SCREEN AXIS on Windows

The three launchers in the [project root](../README.md) run local builds. None creates a Git tag, uploads an artifact, opens a Windows signing certificate, signs a production APK or requests elevation. Keep the published [.14 pilot](PILOT_OPERATOR.md) separate from these candidates.

## Choose a task

| Double-click | Result on success | Output under `dist` |
| --- | --- | --- |
| [Build_Lab.bat](../Build_Lab.bat) | Checked test installer and signed test APK with matching page trust | `lab/<id>` |
| [Build_Release.bat](../Build_Release.bat) | Unsigned APK, Windows inputs and baseline Web signing material only | `release-candidate/<id>` |
| [Build_Update.bat](../Build_Update.bat) | Choose LAB or RELEASE PREPARE, then the components. Only LAB produces a signed format 2 file. | `updates/<id>` |

Use an ordinary interactive Windows account. Open the console result before closing the window. All launchers share [environment selection](../tools/start_build.cmd) and a [Python runner](../tools/build_runner.py). For automation use the following examples from the root. A nonzero exit means no completed output. Zero in RELEASE PREPARE means **unsigned preparation succeeded**. There is no production signing switch.

```bat
Build_Lab.bat --batch
Build_Release.bat --batch
Build_Update.bat --batch --mode lab --parts all
Build_Update.bat --batch --mode release --parts server,web
```

With a script calling another batch file, use `call`. For updates choose Web (1), server (2), Windows (3), Android (4), all (5), or custom (6, then numbers separated by commas). In batch mode pass `web` or `pages`, `server`, `windows`, `android`, `all` or a comma-separated subset. One format 2 file covers the selected parts. The [site review](../kiosk/windows_client/README.md#screen-updates) and staged HTTPS rollout still control actual recipients and activation. Android may require system confirmation.

## Build workstation and runtime prerequisites

- Install Git for Windows and the [pinned 64-bit Python environment](../README.md#environment) with Tcl/Tk, CPython 3.14.5 and all exact versions in [requirements.txt](../requirements.txt). Check the local virtual environments in this order — `.venv`, `build/screen-axis14/venv`, `venv`, then the activated environment. Repair missing or incompatible dependencies in the intended environment. Keep the checkout and all build directories on a writable local volume with ACL support.
- Android tasks also check JDK 17+ (`java`, `javac`, `jar`, plus `keytool` for LAB), SDK platform 37.0, Build Tools 36.0.0, and a hash-pinned ZXing Core 3.6.0 JAR. Set `ANDROID_HOME` or `ANDROID_SDK_ROOT` if needed. The fallback is the per-user Android SDK directory. See the [Android guide](../android/README.md#build-and-test) for the offline cache. Prepare dependencies before disconnecting. No automatic download is part of these BAT runs.
- The [Windows installer](../kiosk/windows_client/README.md#offline-installation) offers combined, server, display and portable roles in one program. Python, SQLite, Tcl/Tk, server libraries, HTTPS, translations and display resources are bundled. Chrome or Edge **must already be available** for browser-based administration or playback. Have a compatible offline browser installer available if needed. Windows supplies DPAPI and CNG. A working system WebView and media codecs are required on Android 11 or later. These system components are outside the delivery. Local networking and firewall permission are necessary for other devices.
- The LAB first-run check briefly opens isolated windows. Use an interactive desktop. It installs to fresh directories, verifies all files and initial state, creates a temporary administrator and site keys, tests discovery and manual approval, restarts the server and checks the registration and empty display. It never cleans an existing installation. The Android builder runs Java tests and checks resources, alignment, manifest, SDK, DEX components and signer. Device installation is a separate [lab check](LAB.md#development-devices).

## Identity, versions and reports

[Version policy](../tools/build_versions.py) reads the application and bundled page baselines and sets independent update targets. The site version identifies the product line. For an update of only part of the site, inspect the selected parts and the unchanged versions separately. An ID such as `Verified17` is never a version source.

| Component | New installation or source | Update target when selected |
| --- | --- | --- |
| Product and site server | 1.0.0-light.16 | 1.0.0-light.17 |
| Web | 1.0.0-light.15 | 1.0.0-light.17 |
| Windows display | 1.0.0-light.16 | 1.0.0-light.17 |
| Android | versionCode 17 | versionCode 18 |
| Database and site update format | schema 2, format 2 | schema 2, format 2 |

The Android protocol derives `1.0.0-light.N` from versionCode N. New LAB version names append `-lab`. Older lab APKs can report `0.6.0-lab` with different version codes. The .17 Web target also advances sites with .16 page history. This tool packages the checked source CSS without adding a test override. A version change alone may have no visible change. The signed renderer contract still restricts independent Web changes to compatible display controls. Use the paired server for renderer changes and test the installed predecessor. Never reuse a published version for different bytes.

Each run has a UTC timestamp and random suffix, private work in `build/runs/<id>`, and a separate output after validation. Read `report.json` for mode, source commit, local source edits and fingerprint, dependencies, component versions, file sizes and hashes, checks and pending steps. Keep the build report separate from end-user program data. Check `SHA256SUMS.txt` against each listed artifact, for example with `Get-FileHash -Algorithm SHA256 .\ScreenAxisSetup.exe`. A digest checks bytes. Trust still requires the correct signature. A clean rebuild follows the same procedure but timestamps and disposable keys may change hashes.

**Web without the server** is compared to the original packaged renderer before signing. Keep the corresponding Build_Lab or Build_Release output and work directory. RELEASE PREPARE uses the latest unsigned installation candidate as its comparison baseline, or use `--base <id>` to select the intended candidate. It cannot establish compatibility with a deployed installation without the subsequent signed trial. If scripts or templates differ, include the required server. LAB also runs the site installer inspection on a fresh isolated database before exporting an update.

**LAB updates** default to the newest successful LAB output on this machine. For another installation add `--base <id>` to the lab update command. Keep its original output and private work together on the build PC. Each Build_Lab run generates an independent test issuer. Its protected test material uses the existing [Windows user and machine protection](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) and stays out of delivery. The lab APK also needs its original Android lab identity. A mismatched base, identity or certificate stops the update. Legacy disposable issuers cannot be reconstructed from public keys. Do not mix unrelated labs.

## Production preparation and signing order

The [policy](../tools/build_policy.py) validates the single approved .14 public key from `tools/release-trust.json`. Unknown, mixed and substituted trust stores fail. No Windows private key is required. The older resource paths `_internal/display-lab/lab.json` and `update-trust.json` are part of the installed runtime contract. The first carries version and commit metadata. The second must contain only the selected public parameters. No laboratory profiles, labels or signing data belong in the production inputs.

1. Prepare from a reviewed commit with clean build sources. Check the report and freeze that source and the actual bytes under review. The APK is `ScreenAxis-unsigned.apk`. `windows-inputs.zip` contains an audited onedir program **missing the required signed baseline**. Never install it. `baseline.zip` and the canonical `baseline.manifest.json` are the Web inputs. An unsigned .kiosk-update or placeholder signature would be unusable.
2. **Stop for separate approval** of the exact key, version and hashes before any production signing. The Windows update key, Android signing identity and optional Windows publisher certificate have different purposes. The tested Windows update key proves neither APK nor Authenticode readiness.
3. For each approved Web input, recheck the manifest and payload. The [existing Windows helper](../tools/sign_update.ps1) reads the protected signing key and **writes** public parameters. Always use new signature and public-output paths in a fresh private signing directory. Never pass the committed trust or an existing file as its output. Verify the resulting public key against the pin and the signature against the exact manifest bytes. Use [build_bundle](../tools/build_bundle.py) to pack the signed pages and re-read them with the runtime verifier.
4. Insert the verified baseline at `_internal/display-lab/baseline.kiosk-update`. Decide whether to use Authenticode for the EXE before hashing that program. Re-audit the runtime. Only then can the single Windows setup and site or display archives be assembled. Use the existing `installer(directory, release=True)` with the completed ScreenAxis folder and the signed baseline. Use `tools.clean_inventory.check_windows(directory, keys, revision, release=True)` to recheck the nested program and the exact setup marker. Verify the setup experience. Authenticode on the final installer, if selected, must precede its final checksum. The eventual user files are `ScreenAxisSetup.exe` and `ScreenAxis.apk` plus release information and checksums.
5. For Android follow the [separate key procedure](../android/README.md). Sign the already aligned file only after approval. Verify the final application ID, code, certificate, update trust, alignment and installation before using its new size and digest. [Android signing tool](https://developer.android.com/tools/apksigner).
6. A Web-only update uses the raw page ZIP and `pages.manifest.json`. For a multi-part update first sign and verify the inner Web envelope. Build the server archive with the actual schema-2 site contract and the Windows client ZIP with the verified runtime. The unsigned plan lists dependencies and pending work. It deliberately omits an outer signing manifest when final bytes are unknown. Recheck all final components and run `tools.build_bundle manifest` on those files, then review and sign the outer manifest separately. `tools.build_bundle pack` rehashes the inputs and verifies the signature and package before use. Follow the [format contract](../kiosk/updates/README.md#component-preflight).
7. The managed [.14 → .15 → .16 transition](../kiosk/updates/README.md#prepare-the-verified-14-to-16-transition) uses two separate historical format 1 payloads. Stage with `python -B -m tools.prepare_bridge` using the pinned environment. After approval, sign their canonical manifests independently. Keep the original .14 permanent executables. Verify recovery and perform [one-time adoption](../kiosk/windows_client/README.md#one-time-managed-transition) into the matching .16 site before the .17 format 2 trial.

## Recovery and release gate

After a failure retain the last successful output. Inspect the failed run's report and the console. An interrupted or partial work directory is never a delivery. Correct the missing dependency, space, source or trust input and start a fresh run. Do not replace saved user data, manifests or signing files. If application activation fails, follow [site recovery](TESTING.md#stop-and-recovery) and retain writes made since the switch.

Keep encrypted offline backups under the owner's access policy, with separately protected recovery credentials. Validate restoration in isolation before relying on a backup. Do not export keys in a build job. For a non-exportable key use the provider's recovery process. Loss of the update key can require separate trusted entry maintenance. Loss of the APK signing key can prevent in-place upgrades. Authenticode identifies the Windows publisher and cannot repair either chain. See the [update key guide](../kiosk/updates/README.md#build-and-sign-a-release) and [Android signing](https://developer.android.com/studio/publish/app-signing).

Before distribution require a clean source record, reviewed inventory, final hashes and signatures, offline install on Windows 10 and 11, isolated Android installation and upgrade, the real release-signed predecessor migration including running and stopped states, recovery with subsequent writes, the independent participant result and a separate owner release decision. A LAB pass or unsigned preparation closes neither check 21 nor check 22.
