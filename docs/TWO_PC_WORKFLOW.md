# Workstation and laboratory workflow

## Ownership and working copy

Follow [AGENTS.md](../AGENTS.md) for roles, Codex subagents and GitHub publication. Use branch `MVP` in the notebook checkout `C:/Users/-/PycharmProjects/Kiosk_v001` for server, Windows and Android work. PC1 is a fallback and historical evidence source. PC2 hosts the lab VMs and retains the former Android checkout as recovery evidence. Use the current notebook development environment and its local Android configuration.

Resolve the checkout, environment, lab endpoints, SSH identities and Android serial from the notebook's private configuration and the assigned test inventory. Confirm the actual target and retain strict host-key checks. Use the [lab boundaries](TEST_LAB_POLICY.md) and [GUI harness](WINDOWS_GUI_HARNESS.md). Report an access blocker with the failed operation and continue checks that do not depend on it.

## Focused development checks

Select existing checks by name from the notebook checkout. Each `--results` directory must be new and local. It contains `results.json`, timings, selected commands and logs. A source result records the checkout HEAD and a byte fingerprint of its source scope. Keep the log's skip counts with the result.

```powershell
python -m tools.check_development --results $sourceResults source --unittest tests.test_maintenance_profile_ui --node tests/test_page_display.js
& ./android/tools/build.ps1 -Mode gradle -Tasks ':app:testDebugUnitTest','--tests','org.kiosk.harness.publishing.ReviewProjectionTest' -Config $androidConfig -ResultsDir $androidResults
& ./android/tools/build.ps1 -Mode gradle -Tasks ':app:assembleSandbox' -Config $androidConfig -ResultsDir $sandboxResults
```

Use qualified Python module, class or method names and existing Node test files. See the [Android commands](../android/README.md#build-prerequisites-and-commands) for the original three-class `check` and APK qualification modes. Request one Android assembly task when one variant is needed. Shared resources, contract, trust and signing changes require the affected Windows and Android checks. Keep packaged, installed and physical results separate in the acceptance matrix.

Use the [Windows shell build](../kiosk/display/README.md#build-dependency-and-integrity) and the [Windows delivery packaging](../kiosk/display/README.md#native-server-delivery-candidate). The native `build.json` binds the WebView2 SDK, C# sources, and both renderer asset sets. Rebuild the native shell if the manifest lacks a required input or a digest differs. The delivery builder verifies this candidate before packaging, then records the copied files and packaged output in `identities.json`. Preserve the original scope of earlier evidence.

### Read-only lab readiness

```powershell
python -m tools.check_development --results $labResults lab $privateInventory
```

Keep one private JSON inventory for the assigned operation. Populate it from the owner-approved fixture, the [lab boundaries](TEST_LAB_POLICY.md#boundaries) and actual local paths. The top-level fields are `vboxmanage`, `known_hosts`, `known_hosts_sha256`, `utc_reference` with the assigned ADB `endpoint` and physical `serial`, and a `vms` array. Each VM has `uuid`, `ssh_alias`, `hostname` and `user`. Use the existing ADB connection and the assigned phone with automatic time enabled for an independent UTC comparison. The notebook clock brackets each guest probe. Offset ranges include the measured request time.

Add `services` on the VM hosting the services. Each entry has `role` (`content` or `maintenance`), its exact HTTPS `origin`, the local public fixture `ca` and its certificate DER `ca_sha256`. Add `webview` for a Windows console run with `task`, `task_path`, `profile`, `config` (the profile's `maintenance.json`) and expected `origin`. Add `native_log` on a consumer when the operation requires confirmation of its native clock. Supply the existing JSON-line consumer log path. A missing, stale or previous-boot observation blocks that check. The ownership check reads the profile marker and ACL owner. Use the GUI harness to verify the actual current screen before asking the operator to act.

For an attached-LAN DHCP move with a saved IPv4 HTTPS identity, add `"attached_lan": {"leaf_spki_sha256": "<64 hex digits>"}` to each selected service entry. Calculate that service's pin from its current public serving certificate on the already identified host. The probe connects to the verified VM's current IPv4 address, checks the original HTTPS identity and CA, and compares the leaf public key with the supplied pin. A client recovery claim still requires an observation from the installed client.

For enrollment, add `bootstrap` with its local public `path`, independently confirmed `sha256`, `origin`, `group` and `fresh_required`. Require freshness when establishing trust. For an enrolled client, the historical bootstrap expiry does not invalidate a current authenticated session. The SSH alias selects the existing host pin. Guest Additions supplies only the address hint. The HTTPS probe uses the configured origin and matching public CA, with normal name and time validation. A stale origin, missing listener or unavailable console produces its own result. See the [VirtualBox guest properties](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/guestadditions.html) and [OpenSSH host-key options](https://man.openbsd.org/ssh_config).

Repeat readiness immediately before issuing a short-lived ticket or after a VM boot, resume or restore. For an existing ticket, `--ticket` accepts a local JSON file with only `issued` and `expires` epoch seconds. For a publisher device request, set `request` with the expected `group`, `origin` and `user` and use `wait-request $requestFile --issued-after <capture-start-epoch>` in a fresh results directory. It waits for a complete, signed JSON request within the existing 90-second window. It leaves authorization to the usual operator flow.

## Recovery and evidence

See [source recovery](DEVELOPMENT_RECOVERY.md) for the GitHub checkpoint and recovery limits, and the [MVP ledger](MVP_PROGRESS.md) for current scope and acceptance. Reuse matching existing evidence. Network availability and artifacts on a recovery machine need their own checks when relevant.
