# Codex Workflow

## Before Editing

1. Read `AGENTS.md`.
2. Read `docs/TZ.md`, `docs/TZ_PROGRESS.md`, `docs/V2_PLAN.md`, and the MVP compatibility baseline in `docs/MVP_SCOPE.md`.
3. Read only the `README.md` of the related major feature module when that module exists.
4. Do not analyze the whole repository unless the user explicitly asks for it.

## During Work

1. State the files that will be changed.
2. Make the smallest useful change.
3. Stay inside the selected version 2 stage and preserve MVP compatibility.
4. Do not implement other specification stages or optional features without approval.
5. Do not create application code before the task asks for it.
6. Do not add comments inside code files.
7. Do not refactor unrelated files.
8. Do not add dependencies unless necessary.
9. Update the related feature `README.md` only for major feature module changes.
10. After every stage update `docs/TZ_PROGRESS.md` and `docs/CHANGELOG.md` with requirement references, checks, limitations, remaining decisions, and next work.
11. Run compilation, isolated tests, Flask route checks, and Git checks. Prioritize automated verification. Use Windows-MCP with Chrome only for remaining browser behavior that needs practical checking, on isolated data; do not use IAB.

## Git Rules

### Authorization and ownership

The owner grants standing permission for ordinary commits and pushes for assigned work on `origin/kiosk-light-v1`. The owner may grant the same standing permission once for another exact remote and branch. Record the approved target and apply the grant to subsequent checkpoints without asking again for each commit or push. Branch checkpoints preserve work in progress. Release, deployment and formal acceptance require their own decisions.

If multiple contributors share a branch, assign one integration and publication owner. That owner reviews and combines the task changes, controls the index and publishes checkpoints for the branch.

### Create checkpoints

1. Before editing, check the Git root, branch, HEAD, index, worktree and upstream. Resolve the common metadata directory with `git rev-parse --path-format=absolute --git-common-dir`. If a linked worktree uses another project's metadata, use an independent checkout of the approved branch for Git writes and preserve the linked worktree's local edits. Record the starting SHA and separate task changes from existing work.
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
