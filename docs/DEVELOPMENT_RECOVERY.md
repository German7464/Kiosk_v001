# Development recovery

Inspect the branch, index and worktree before restoring source. The active MVP checkout is `C:/Users/-/PycharmProjects/Kiosk_v001`. Inspect checkpoints with `git show` and `git diff`. Use `git revert` for an authorized rollback. Creating a recovery checkout requires the owner's explicit approval. Preserve live data, retained installations, credentials and existing edits. See [workstation roles](TWO_PC_WORKFLOW.md#ownership-and-working-copy) and [source/installed startup](../README.md#running-locally).

## Unified source checkpoint - 2026-11-24

Owner authorized a commit and normal push of the accumulated notebook working tree on `work/windows-layout-checks`, with recovery tag `checkpoint-notebook-2026-11-24`. This snapshot includes integrated server/Windows/Android source, tests and documentation; it does not change product acceptance or authorize deployment. The dirty-tree descriptions dated before this checkpoint are historical.

To inspect the saved source without changing an existing checkout:

```powershell
git show checkpoint-notebook-2026-11-24:README.md
```

Keep private data, signing keys, local configuration, toolchains, accepted binaries and ignored evidence separately. Git recovery restores source, not the installed laboratory or device-bound secrets.

## Restore the notebook development environment

From the active checkout use `logs/local/kiosk/enter-development.ps1` and `logs/local/kiosk/pcnotebook-android.json`. This local directory holds the notebook's Caddy, SSH pins and Android signer. The launcher selects the existing user Gradle home, the shared cache at `logs/g/ro` and the verified Android join provider under `logs/dependencies/android/`. Use the existing Python 3.14 environment, Node, PowerShell 7, Android SDK/API 35 and JDK. See the [root dependency steps](../README.md#verified-dependency-installation), [Android build steps](../android/README.md#build-prerequisites-and-commands) and the [MVP migration evidence](MVP_PROGRESS.md#active-checkout).

## Recover the MVP workspace archive

Use the [MVP migration evidence](MVP_PROGRESS.md#active-checkout) to locate the preserved Git pack, retired worktree registrations and relocated build inputs. Keep archived commits and unpublished work recoverable. Worktree archives can also contain unique ignored builds, logs and local configuration that Git cannot restore. Before retiring a directory, verify its references, check staged, unstaged and untracked changes, and confirm the recovery copy from its manifest. Preserve private material in its existing protected location. Inspect the active configuration before moving a toolchain or dependency cache.

## Runtime data and identity

A source clone excludes runtime data and private material. Keep database, uploads, settings, signing material, local configuration, accepted artifacts and evidence on their existing separate routes. Source/MVP data is under `instance/`. Use [Launcher installed operations](../kiosk/launcher/README.md#supported-packaged-installation-migration-and-https) and [trust recovery](../kiosk/trust/README.md#recovery-single-administrator-password-protected-backup) for installed data and trust. Restore a backup to an isolated destination first. Never activate cloned authorities concurrently. DPAPI and Android Keystore remain bound to the applicable host, account or device.

## Restore documentation originals

The [archive index](archive/README.md) gives the pinned source revision and pathname for superseded documents. For the byte-exact notebook recovery ZIP, use its root `00_START_HERE.md`, manifest and SHA-256 sidecar. Restore to a temporary directory and verify the desired original before replacing any working file. Runtime evidence and credentials remain on their existing private routes.
