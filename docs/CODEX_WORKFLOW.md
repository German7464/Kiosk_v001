# Codex Workflow

## Before Editing

Read [AGENTS.md](../AGENTS.md) and enter the [scenario map](README.md#task-map) for the assigned feature. Follow its implementation and tests. Consult the [specification](TZ.md) and [stage history](TZ_PROGRESS.md) for a relevant requirement or previous result. The [original MVP scope](MVP_SCOPE.md) records the historical baseline. The [operator guide](PILOT_OPERATOR.md) and [release evidence](TESTING.md#release-evidence) describe the current published build.

## During Work

Follow the [task workflow](../AGENTS.md#task-workflow). Put implementation detail in the existing guide or feature README, use [isolated checks](TESTING.md#isolated-data), and record only the evidence collected for the task. Use the [lab](LAB.md) for a device or VM check.

## Git Rules

### Working copy

The assigned checkout has its own Git metadata and tracks `origin/kiosk-light-v1`. Keep `build` and `dist` outputs, fixture data and local evidence out of the index. The development onedir output and the managed [release artifacts](PILOT_OPERATOR.md#1-first-installation) serve different workflows.

Use the path and branch in [Assigned working copy](../AGENTS.md#assigned-working-copy). Check the resolved Git root, current branch and worktree status before editing. An existing copy, an active contributor or uncommitted changes do not authorize another checkout. The owner must directly authorize `git clone`, `git worktree add` or manual source copying into a sibling or nested directory for the specific task. Use a different assigned copy only on a separate owner instruction.

Inspect staged and unstaged changes for overlap with your task. Coordinate the write order for overlapping files with the contributor working on them. Share the exact proposed edit or wait for those files if needed, and continue unaffected work in the assigned copy. Use the existing [checkpoints](#create-checkpoints) and [rollback](#rollback) process for source history. Isolate tests with temporary data and profiles, and use the existing `build` and `dist` directories for builds.

### Authorization and ownership

The owner grants standing permission for ordinary commits and pushes for assigned work on `origin/kiosk-light-v1`. The owner may grant the same standing permission once for another exact remote and branch. Record the approved target and apply the grant to subsequent checkpoints without asking again for each commit or push. Branch checkpoints preserve work in progress. Release, deployment and formal acceptance require their own decisions.

If multiple contributors share a branch, assign one integration and publication owner. That owner reviews and combines the task changes, controls the index and publishes checkpoints for the branch.

### Create checkpoints

1. Verify the [assigned working copy](#working-copy), then check HEAD, the index and upstream. Resolve the common metadata directory with `git rev-parse --path-format=absolute --git-common-dir`. If Git writes would reach another project's metadata, report the blocker to the owner and continue work that can proceed in the assigned copy. Record the starting SHA and separate task changes from existing work.
2. Commit and push each completed milestone that is worth restoring independently. Capture the first working result before starting the next substantial change. Use a single reversible commit for changes that belong together.
3. For long work, publish an interim checkpoint when it helps preserve progress. Identify it as interim and state in its commit message and task report which checks remain pending. Skip empty commits and arbitrary splits.
4. Before each commit, run the applicable checks and inspect the staged diff. Stage specific task paths. Keep unrelated work, credentials, application data and local artifacts out of the index. Write commit messages in English.
5. Before closing the task, publish the verified result to the approved branch.

### Publish and verify

Confirm the destination and resolve its current tip from GitHub before publishing. Fetch that ref as needed. Review every outgoing commit from the remote tip to `HEAD`, including its diff, and confirm the update is a fast-forward. Resolve divergence through the branch's integration owner while preserving existing work. Record the local `HEAD` SHA you intend to send.

For `kiosk-light-v1`, use the explicit destination ref. After a successful push, query the branch directly and compare its returned SHA to the local SHA recorded before the push.

```powershell
git push --no-follow-tags origin HEAD:refs/heads/kiosk-light-v1
git ls-remote --exit-code origin refs/heads/kiosk-light-v1
```

If publication is blocked, retain the local commit and report the exact failure. Report the local commit SHA separately from the directly confirmed GitHub SHA. Mark the remote SHA as unverified when a direct check fails. A local tracking ref does not confirm publication.

### Rollback

On the owner's instruction, identify the exact SHA of the unwanted change and review related commits and later dependencies. Use `git revert` to create a rollback commit, run the affected checks, and publish it with the same ordinary push and remote verification. Use the SHA of the unwanted commit as the input to `git revert`. Preserve shared history and keep the rollback reviewable as a new commit.

`git reset`, `git clean`, force pushes and broad staging are prohibited. Git restores source history. Restore application data and VM state from their own backups, with the appropriate recovery authorization.
