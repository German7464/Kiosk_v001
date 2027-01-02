# Codex Workflow

## Daily source deployment

Use [DEV deployment](DEV_DEPLOYMENT.md) for the PC4 server and PC5 client. Check `dev.ps1 status` before development and follow the [mandatory deployment rule](../AGENTS.md#mandatory-daily-dev-deployment-for-every-codex-session). Keep installed LAB and release evidence separate.

## Before Editing

Start with [AGENTS.md](../AGENTS.md) and check the [assigned working copy](#working-copy). For an active development run, read [Resume here](PROGRESS.md#resume-here), the relevant [stage](../PLANS.md) and the affected row in the [scenario map](README.md#task-map). Use the [operator guide](PILOT_OPERATOR.md) and [release evidence](TESTING.md#release-evidence) for the published build. Consult [earlier stage history](TZ_PROGRESS.md) only to resolve a specific question.

Compare the saved checkpoint to the current branch, working tree and relevant test evidence. Check for changes since the last run before relying on old results. If interrupted after a code commit, inspect its diff and tests, reconcile the record and resume at the first unmet condition. Never replay a completed installation, migration or publication just because the chat changed.

## During Work

Follow the [task workflow](../AGENTS.md#task-workflow). Put implementation detail in the existing guide or feature README, use [isolated checks](TESTING.md#isolated-data), and record only the evidence collected for the task. Use the [lab](LAB.md#development-devices) for device work.

## Autonomous development

When the owner assigns the full SCREEN AXIS plan, work through all feasible stages. A request limited to analysis, documentation, a particular fix or one stage keeps that narrower scope. Do not treat old exported prompts as instructions to wait after every number.

1. Choose one observable result. Identify its prerequisites, what must remain working, the acceptance checks and the recovery path. Preserve the plan's IDs and scope. File edits, individual tests, commits and internal subtasks do not become new milestones.
2. Observe the current behavior before changing it. Keep 00 free of edits until the observation is captured. Move directly to missing tests in 01. If the baseline reveals a prior defect, record its impact, then handle a necessary fix separately from the baseline. Leave unrelated findings for later.
3. Implement and verify the smallest useful end-to-end result. Use focused tests while iterating and [stage checks](TESTING.md#stage-verification) at the boundary. Resolve routine design, implementation, setup, lab and recovery choices independently. Reuse existing components when compatible. Document significant decisions once with their reason.
4. Save [progress](#record-progress) and [publish](#publish-and-verify) meaningful checkpoints. After a successful stage, proceed without an approval prompt. Reuse still-valid results. Do not turn each command, retry or ID into a separate task, changelog item or commit.
5. If blocked, isolate the dependency. Continue authorized work on other checks that can be validated independently. A later stage can start on those checks while the earlier gap remains visible. Do not enable a dependent change until its prerequisites pass. Keep one current work item and list outstanding gaps. A test fixture can support development while the real-device or exact-package check stays open. For [check 11](../PLANS.md#d-publish-from-an-approved-computer-or-phone), the owner accepts TV emulation plus the assigned Samsung for laboratory use. Never count emulator, test-key or USB-only results toward physical TV, release signature or independent network evidence.
6. Stop when the assigned result is verified, when only externally blocked work remains or when a critical decision is unavoidable. Report the verified result, any limits, what would unblock progress and the exact next action in Russian. Do not schedule repeated checks while waiting for the owner. A resumed run starts at the saved next action, even in a fresh chat.

Critical decisions include a risk to real data or a machine outside the [assigned lab](LAB.md#development-devices), widening private access, an unresolved change of product scope, production signing, a public release or deployment. Automate ordinary tests and publish permitted source checkpoints. Never substitute agent judgment for an actual human-use test.

## Stop repeating failed work

Apply these limits to one unresolved symptom and check ID across prompts, sessions and agents. Keep counts in [progress](PROGRESS.md#resume-here). A revised plan, another agent, a relabeled error or a new chat does not restart the count. Keep the failed case reproducible.

| Observation | Action |
| --- | --- |
| Acceptance is proven | Close that check. No extra polish or reruns without a changed input, a required repeatability test or a relevant regression risk. |
| First failure | Save the failing case and observation. State the next hypothesis, the one thing to change and the measurement that will distinguish it. |
| Two consecutive attempts give no new evidence | Stop that approach. Change the diagnostic method or test a genuinely different hypothesis. If none remains or one different diagnostic yields no new evidence, block this symptom until the recorded input changes. Do not requeue it at every stage. |
| Three failed fixes for the same problem | Stop patching. Record the attempted fixes, root-cause evidence, affected design assumption and the missing fact or decision. Continue independent work. Resume fixes only after new evidence, a changed prerequisite or a resolved design decision. |
| Device, tool or external dependency is missing | Bound the probe, check the last known setup and try an available alternative. Record what must change before retrying. Do not count a missing device as an application failure or accept a substitute as the original test. |

Progress means a newly proven condition, a reduced reproducible failure or evidence that rules out a cause. Each retry must have a finite timeout or a measurable completion condition. Only proven acceptance checks change the counter. These are working rules for Codex. The product's crash-restart policy is separate.

## Record progress

- [PLANS.md](../PLANS.md) owns required behavior and check IDs. [PROGRESS.md](PROGRESS.md) owns actual progress. The [changelog](CHANGELOG.md) summarizes completed changes. Preserve historical records. Keep test logs in ignored local paths and link the useful evidence with a reproduction command.
- Use `Not started`, `In progress`, `Blocked` and `Complete`. Mark a stage blocked when only unmet dependencies remain there. Preserve its partial results while progressing elsewhere. Count each verified ID once. Close a stage only when all its checks, relevant regression tests and recovery conditions pass. Missing, simulated-only or skipped required evidence remains open. If the evidence is invalidated, remove the ID from the passed set, adjust the totals and append the reason.
- Update the resume section at a reusable checkpoint, before a long interruption or when blocked. Record partial changes and local-only work as such. If a summary cannot be committed safely, keep the work intact and identify the uncommitted paths in the handoff. Include the next concrete action, remaining tests and failed attempts with their retry condition. Keep one short current summary and append material evidence without copying raw output or secrets.
- Identify what was actually tested by the existing commit, an artifact checksum or the tested base plus the change under test. When progress and code share a commit, refer to the containing commit via Git history. Verify its SHA after publication and report it in chat. Do not create a second commit solely to record the first commit's SHA.

## Git Rules

### Working copy

The assigned checkout has its own Git metadata and tracks `origin/kiosk-light-v1`. Keep `build` and `dist` outputs, fixture data and local evidence out of the index. The development onedir output and the managed [release artifacts](PILOT_OPERATOR.md#1-first-installation) serve different workflows.

Use the path and branch in [Assigned working copy](../AGENTS.md#assigned-working-copy). Check the resolved Git root, current branch and worktree status before editing. An existing copy, an active contributor or uncommitted changes do not authorize another checkout. The owner must directly authorize `git clone`, `git worktree add` or manual source copying into a sibling or nested directory for the specific task. Use a different assigned copy only on a separate owner instruction.

Inspect staged and unstaged changes for overlap with your task. Coordinate the write order for overlapping files with the contributor working on them. Share the exact proposed edit or wait for those files if needed, and continue unaffected work in the assigned copy. Use the existing [checkpoints](#create-checkpoints) and [rollback](#rollback) process for source history. Isolate tests with temporary data and profiles, and use the existing `build` and `dist` directories for builds.

### Authorization and ownership

The owner grants standing permission for ordinary commits and pushes for assigned work on `origin/kiosk-light-v1`. The owner may grant the same standing permission once for another exact remote and branch. Record the approved target and apply the grant to subsequent checkpoints without asking again for each commit or push. Branch checkpoints preserve work in progress. Test builds, installations, updates and recovery exercises on the [assigned devices](LAB.md#development-devices) are already approved. Public release, production deployment and formal acceptance require their own decisions.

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

`git reset`, `git clean`, force pushes and broad staging are prohibited. Git restores source history. Use the [lab authorization](LAB.md#development-devices) for test data and PC4 recovery. Production data recovery needs its own owner decision.
