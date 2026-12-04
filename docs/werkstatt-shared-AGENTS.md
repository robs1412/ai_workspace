# Shared Git rules for Werkstatt

These rules apply to repository work under `/Users/werkstatt` on all three machines.

## Before starting work

- Before editing or generating files, identify the target checkout, run `git status --short --branch`, and verify the branch and its configured upstream. Fetch that upstream's remote and compare `HEAD` with the freshly fetched upstream using `git rev-list --left-right --count HEAD...@{upstream}`. Repeat the check whenever work moves to another machine or checkout.
- Begin edits from a clean checkout at the verified upstream commit. If the branch is clean and only behind, fast-forward with `git merge --ff-only --no-overwrite-ignore @{upstream}` and verify the commit again. Preserve dirty checkouts, unpublished commits, divergent histories, checkpoints, detached or pinned runtimes, private files, and stashes. Use a separate clean worktree based on the verified task upstream when existing work needs to stay in place.
- If the fetch fails or the intended upstream is unclear, stop before editing and report the checkout and exact blocker. An explicitly requested local-only task may proceed within its stated scope.

## As soon as a change is ready

- Review the task diff, run the relevant checks, stage only the task files, and commit and push each completed change immediately to its intended branch through the repository's authorized workflow. For a protected branch, push the task branch and use the required review route. Sync before pausing, handing off, or moving machines. Keep unfinished or private material out of shared history.
- Verify the pushed commit against the live remote branch and check the working tree again. If the push is rejected or the remote has moved, preserve the local commit, fetch again, and report or resolve the conflict before continuing. Never force-push, reset, clean, or autostash someone else's work to pass this check.
- Record any local-only exception, unrelated work, or sync blocker in the handoff with the checkout, branch, commit, and outstanding action. A Git push does not authorize deployment.
