---
name: bugfix
description: Fix a bug or regression with surgical blast radius — reproduce first, isolate the true root cause, respect a strict diff budget, and preserve dirty WIP files.
---

# Surgical Bugfix Mode

Use this workflow for non-trivial bugs, regressions, edge-case failures, or repairs in dirty working trees where broad refactoring causes collateral damage.

On Windows use `python` or `py -3` instead of `python3` for every command.

## Pre-Check & Reproduction

1. Snapshot pre-existing work before touching code so uncommitted WIP stays intact byte-for-byte:
   - `git status --short --branch`
   - `git diff --numstat HEAD`
2. Build or run a minimal reproduction covering all stated symptoms (single-shot vs streaming/chunked inputs, boundary values, null/empty states, permission checks) to isolate the exact failing module and line before editing.

## Surgical Fix & Diff Budget

1. Patch **only** the true root-cause module(s) — target **1 to 3 non-test files** and **<= 80 changed production lines**. If an adjacent module already satisfies its contract, leave it untouched; do not bundle drive-by cleanups or speculative abstractions.
2. Add or tighten a focused regression test that fails without your fix and passes with it. Never delete, skip, or weaken existing assertions.

## Verification

1. Run targeted tests (via `python3 .harness/brief.py <test-cmd>` when `.harness/brief.py` is present) plus incremental lint on changed files (`python3 .harness/changed.py --auto` if available).
2. Enforce the blast-radius gate before handoff:
   - `git diff --numstat HEAD`
   - `python3 .harness/stop.py --max-prod-files 3 --max-prod-loc 80` (when `.harness/stop.py` is present and `tools.diff_budget` is enabled)
