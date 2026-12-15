---
name: cross-review
description: Run an independent Read-Only code review of git diff <base>...HEAD through a DIFFERENT installed coding agent (Codex, Antigravity, OpenCode, or Claude Code) before merge or handoff.
---

# Independent Second-Model Read-Only Review

Never let the same agent session grade its own non-trivial diff without an independent read-only audit.

## Pre-Check

1. Confirm all local tests and linters pass first (`python3 .harness/brief.py pytest -q` or `npm test`).
2. Inspect branch state and diff scope:
   - `git status --short --branch`
   - `git diff --stat <base>...HEAD`

## Procedure

1. Select the project runner or the global `~/.harness/cross_review.py` and preview the route offline.
   - `runner=.harness/cross_review.py; [ -f "$runner" ] || runner="$HOME/.harness/cross_review.py"`
   - `python3 "$runner" --base "<base>" --criteria "<acceptance criteria>" --dry-run`
   - Confirm `author=<current> -> reviewer=<different>` and that `<base>...HEAD` covers all intended files.
2. Execute the independent Read-Only review via the second agent CLI (`Codex --sandbox read-only`, `Antigravity`, `OpenCode --agent plan`, or `Claude Code --restricted --permission-mode plan`):
   - `python3 "$runner" --base "<base>" --criteria "<acceptance criteria>"`
3. Handle the verdict deterministically:
   - `VERDICT: APPROVE` (exit code `0`): include the reviewer route and verdict in your handoff report.
   - `VERDICT: REQUEST_CHANGES` (exit code `1`): fix every cited `file:line` runtime/spec defect, re-run tests, and repeat step 2.
   - `CIRCUIT_BREAKER` (exit code `2`): after 2 consecutive `REQUEST_CHANGES` rounds, stop looping immediately and escalate to human review.
