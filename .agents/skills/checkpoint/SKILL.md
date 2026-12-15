---
name: checkpoint
description: Save, resume, or clear a compact <=15-line session handoff in the Git-local checkpoint file across /clear, vertical slices, or agent switches.
---

# Off-Index Session Relay

Keep session state outside the Git index so handoffs never pollute `git status`, commits, or pull requests. Trigger a checkpoint when the user runs `/checkpoint` before `/clear` or switching agents (e.g. when the UI context meter reaches `60-70%`), or when completing an approved vertical slice of a multi-step plan.

## Save Checkpoint (before `/clear`, agent switch, or slice boundary)

1. Run `git status --short --branch` and `git rev-parse --git-path agent-checkpoint.md`.
   In a normal clone the latter returns `.git/agent-checkpoint.md`. In a linked Git worktree, `.git` is a pointer file, so always use the exact path returned by `git rev-parse --git-path`.
2. Write **at most 15 lines** to that exact path using four flat fields (never include `.env` values, tokens, or secrets):
   - `Goal:` single-sentence task and acceptance target
   - `Done:` verified edits and passing checks with exact file paths
   - `State:` uncommitted files, branch name, or active blocker
   - `Next:` one concrete command or file edit to run first in the next session
3. Confirm `wc -l` is `<= 15` and `git status --short` shows no untracked checkpoint file.

## Resume Checkpoint (at fresh session start)

1. Run `git rev-parse --git-path agent-checkpoint.md` and read the returned path if it exists.
2. Verify listed paths against `git status --short` and `git diff --stat`; trust live repository state over stale notes, then continue directly from `Next:`.

## Clear Checkpoint (when the overall Goal is finished)

1. Once the overall `Goal:` is verified complete, resolve `git rev-parse --git-path agent-checkpoint.md` and delete that checkpoint file so stale handoff notes never mislead a future task.
