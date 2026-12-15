#!/usr/bin/env python3
"""Stop-hook verifier & cross-agent status bridge for Codex and Antigravity.

Writes an off-index workspace health snapshot to .git/harness-status.json and
blocks premature agent completion if a .env secret is staged/exposed or an
unresolved 3x failure loop is active.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePath
import subprocess
import sys
import tempfile
from typing import Any

SAFE_ENV_NAMES = {".env.example", ".env.sample", ".env.template", ".env.schema"}


def loop_file(payload: dict) -> str:
    session = payload.get("conversationId") or payload.get("session_id") or "cli"
    if session == "cli":
        return "harness-loop-state.json"
    key = hashlib.sha256(str(session).encode()).hexdigest()
    return f"harness-loop-state-{key}.json"


def state_paths(cwd: Path, name: str) -> list[Path]:
    key = hashlib.sha256(os.fsencode(cwd)).hexdigest()[:16]
    fallback = Path.home() / ".cache" / "agents" / "loop" / key / name
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-path", name], cwd=cwd, capture_output=True, text=True
        )
        if result.returncode == 0 and result.stdout.strip():
            return [cwd / result.stdout.strip(), fallback]
    except OSError:
        pass
    return [fallback]


def save_state(paths: list[Path], state: dict[str, Any]) -> None:
    for path in paths:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
            try:
                with tmp:
                    tmp.write(json.dumps(state).encode())
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            return
        except OSError:
            continue
    print(f"Cannot save {paths[-1].name}", file=sys.stderr)


def load_state(paths: list[Path]) -> dict[str, Any]:
    try:
        path = max((p for p in paths if p.is_file()), key=lambda p: p.stat().st_mtime_ns)
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("streak"), int):
            return data
    except (OSError, ValueError):
        pass
    return {"streak": 0}


def detect_agent() -> str:
    if os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if os.environ.get("ANTIGRAVITY_CLI") or os.environ.get("GEMINI_CLI"):
        return "antigravity"
    if os.environ.get("OPENCODE") or os.environ.get("OPENCODE_SESSION"):
        return "opencode"
    return "cli"


def inspect_git(cwd: Path, blockers: list[str]) -> tuple[str, list[str], list[str]]:
    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")

    branch = "detached"
    dirty = []
    leaks = []
    try:
        status = git("status", "--porcelain", "-z", "--untracked-files=all")
        if status.returncode != 0:
            return branch, dirty, leaks
        branch = git("branch", "--show-current").stdout.strip() or branch
        entries = iter(status.stdout.split("\0"))
        for entry in entries:
            if not entry:
                continue
            rel = entry[3:]
            if set(entry[:2]) & {"R", "C"}:
                next(entries, None)  # -z reports the destination first.
            dirty.append(rel)
            name = PurePath(rel).name.lower()
            if (name == ".env" or name.startswith(".env.")) and name not in SAFE_ENV_NAMES:
                leaks.append(rel)
        if leaks:
            blockers.append(f"Secret file(s) in git status: {', '.join(leaks)}")
        for extra in ([], ["--cached"]):
            if git("diff", "--check", *extra).returncode:
                area = "staged" if extra else "unstaged"
                blockers.append(f"git diff --check failed ({area}): check whitespace and conflict markers")
    except OSError:
        pass
    return branch, dirty, leaks


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", default=".")
    args = parser.parse_args()
    payload = {}
    if not sys.stdin.isatty():
        try:
            payload = json.load(sys.stdin)
        except json.JSONDecodeError:
            pass

    agy = payload.get("hookEventName") == "Stop"
    codex = payload.get("hook_event_name") == "Stop"
    if agy and (
        (payload.get("terminationReason") or "NO_TOOL_CALL") != "NO_TOOL_CALL"
        or payload.get("continuationActive") or payload.get("executionNum", 0) not in (0, "0")
        or payload.get("fullyIdle") is False or payload.get("error")
        or payload.get("cancelled") or payload.get("quotaExceeded")
    ):
        print(json.dumps({"decision": "stop"}))
        return 0
    if codex and payload.get("stop_hook_active"):
        print("{}")
        return 0

    cwd = Path(payload.get("cwd") or args.cwd).resolve()
    blockers = []
    branch, dirty, leaks = inspect_git(cwd, blockers)
    streak = load_state(state_paths(cwd, loop_file(payload)))["streak"]
    if streak >= 3:
        blockers.append(f"Unresolved {streak}x failure loop in {loop_file(payload)}")

    agent = "antigravity" if agy else "codex" if codex else detect_agent()
    bridge = "harness-status.json"
    save_state(state_paths(cwd, bridge), {
        "agent": payload.get("agent") or agent,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "branch": branch,
        "dirty_count": len(dirty),
        "dirty_files": dirty[:25],
        "env_leaks": leaks,
        "loop_streak": streak,
        "ready": not blockers,
    })
    reason = "; ".join(blockers)
    if agy:
        result = {"decision": "continue", "reason": reason} if blockers else {"decision": "stop"}
    elif codex:
        result = {"decision": "block", "reason": reason} if blockers else {}
    else:
        result = {"decision": "block" if blockers else "approve", "bridge": bridge, "dirty_count": len(dirty)}
        if blockers:
            result["reason"] = reason
            print(f"[stop] BLOCK: {reason}", file=sys.stderr)
    print(json.dumps(result))
    return 2 if blockers and not (agy or codex) else 0


if __name__ == "__main__":
    raise SystemExit(main())
