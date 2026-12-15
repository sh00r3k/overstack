---
name: checkpoint
description: Save or resume a compact <=15-line session handoff in the Git-local checkpoint file before /clear, Smart Zone (~140k-token) split, or switching coding agents.
---

# Off-Index Session Relay

Keep session state outside the Git index so handoffs never pollute `git status`, commits, or pull requests. Slice multi-step work into vertical slices and trigger a checkpoint + fresh session (`/clear`) before crossing the `~140k`-token Smart Zone instead of relying on degraded auto-compaction.

## Save Checkpoint (before `/clear` or session end)

1. Run `git status --short --branch` and `git rev-parse --git-path agent-checkpoint.md`.
   In a normal clone the latter usually returns `.git/agent-checkpoint.md`. In a linked Git worktree,
   `.git` is a pointer file, so treating it as a directory fails.
2. Write **at most 15 lines** only to the exact path returned by that command, using four fields.
   - `Goal:` single-sentence task and acceptance target
   - `Done:` verified edits and passing checks with exact file paths
   - `State:` uncommitted files, branch name, or active blocker
   - `Next:` one concrete command or file edit to run first in the next session
3. Confirm `wc -l` is `<= 15` and `git status --short` shows no untracked checkpoint file.

## Resume Checkpoint (at fresh session start)

1. Run `git rev-parse --git-path agent-checkpoint.md` again and read the returned path if it exists.
2. Verify listed paths against `git status --short` and `git diff --stat`; trust live repository state over stale notes.
3. Continue directly from `Next:` without re-scanning unrelated directories.
