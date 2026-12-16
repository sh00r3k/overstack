---
name: cross-review
description: Run an independent Read-Only code review of git diff <base>...HEAD through a DIFFERENT installed coding agent (Codex, Antigravity, OpenCode, or Claude Code) before merge or handoff.
---

# Independent Second-Model Read-Only Review

Never let the same agent session grade its own non-trivial diff without an independent read-only audit.

On Windows use `python` or `py -3` instead of `python3` for every command.

## Pre-Check

1. Confirm local tests and linters pass first (`python3 .harness/brief.py pytest -q` or `npm test`).
2. Inspect branch state and diff scope:
   - `git status --short --branch`
   - `git diff --stat <base>...HEAD`

## Procedure

1. Select the project runner or global `~/.harness/cross_review.py` and preview routing offline:
   - If the project runner is missing, substitute the absolute path to the global runner below.
   - `python3 .harness/cross_review.py --base "<base>" --criteria "<acceptance criteria>" --dry-run`
   - Confirm `author=<current> -> reviewer=<different>` and line-numbered hunks cover all intended code files.
2. Execute the independent Read-Only review via the second agent CLI (`Codex --sandbox read-only`, `Antigravity`, `OpenCode --agent plan`, or `Claude Code --restricted --permission-mode plan`):
   - `python3 .harness/cross_review.py --base "<base>" --criteria "<acceptance criteria>"`
3. Handle the verdict deterministically:
   - `VERDICT: APPROVE` (exit code `0`): report the reviewer route and verdict in your handoff.
   - `VERDICT: REQUEST_CHANGES` (exit code `1`): fix every cited `[blocker]` / `[high]` `file:line` defect, re-run tests, and repeat step 2.
   - `CIRCUIT_BREAKER` (exit code `2`): after 2 consecutive `REQUEST_CHANGES` rounds, stop looping immediately and escalate to human review.
