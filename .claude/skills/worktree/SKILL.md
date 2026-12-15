---
name: worktree
description: Isolate risky or parallel changes in a dedicated git worktree under .worktrees/<task> instead of mutating the main working copy.
---

# Isolated Git Worktree Draft

1. Inspect repository state before creating a draft:
   - `git rev-parse --show-toplevel`
   - `git status --short --branch`
   - `git worktree list`
2. Create an isolated worktree and branch from `HEAD` under `.worktrees/<task>`:
   - `git worktree add -b feat/<task> .worktrees/<task> HEAD`
3. Run all edits, tests, and linters inside `.worktrees/<task>` without modifying the main working tree.
4. Before handoff, inspect `git status --short` and `git diff --stat` inside `.worktrees/<task>`, then report the worktree path, branch name, and test output. Do not remove or merge the worktree without explicit approval.
