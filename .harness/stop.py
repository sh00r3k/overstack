#!/usr/bin/env python3
"""Stop-hook verifier, diff-budget guard & cross-agent status bridge.

Writes an off-index workspace health snapshot to .git/harness-status.json and
blocks premature agent completion if a .env secret is staged/exposed, an
unresolved 3x failure loop is active, or an optional diff budget is exceeded.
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
NON_PROD_PREFIXES = ("tests/", "test/", "docs/", ".claude/", ".agents/", ".github/", ".harness/", ".githooks/")
NON_PROD_SUFFIXES = (
    "_test.py",
    "_test.ts",
    "_test.js",
    ".test.ts",
    ".test.js",
    ".test.tsx",
    ".test.jsx",
    ".spec.ts",
    ".spec.js",
    ".spec.tsx",
    ".spec.jsx",
    ".md",
)


def _pos_int(raw: Any) -> int | None:
    try:
        val = int(raw)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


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
            raw = Path(result.stdout.strip())
            return [raw if raw.is_absolute() else (cwd / raw), fallback]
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
    if os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_ENTRYPOINT"):
        return "claude"
    if os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if any(
        os.environ.get(k)
        for k in (
            "ANTIGRAVITY_AGENT",
            "ANTIGRAVITY_CONVERSATION_ID",
            "ANTIGRAVITY_LS_ADDRESS",
            "ANTIGRAVITY_CLI",
            "GEMINI_CLI",
        )
    ):
        return "antigravity"
    if os.environ.get("OPENCODE") or os.environ.get("OPENCODE_SESSION"):
        return "opencode"
    return "cli"


def resolve_diff_budget(cwd: Path, cli_files: int | None, cli_loc: int | None) -> tuple[int | None, int | None]:
    max_files = cli_files or _pos_int(os.environ.get("HARNESS_MAX_PROD_FILES"))
    max_loc = cli_loc or _pos_int(os.environ.get("HARNESS_MAX_PROD_LOC"))
    if max_files is None and max_loc is None:
        for rel in (".harness/budget.json", ".claude/verify.json"):
            cfg_path = cwd / rel
            if cfg_path.is_file():
                try:
                    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                    src = cfg.get("diff_budget", cfg) if isinstance(cfg, dict) else {}
                    if isinstance(src, dict):
                        max_files = _pos_int(src.get("max_prod_files"))
                        max_loc = _pos_int(src.get("max_prod_loc"))
                        break
                except (OSError, ValueError):
                    pass
    return max_files, max_loc


def check_diff_budget(cwd: Path, max_files: int | None, max_loc: int | None) -> str | None:
    if max_files is None and max_loc is None:
        return None
    if subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=cwd, capture_output=True).returncode != 0:
        return None
    proc = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "diff", "--numstat", "--no-ext-diff", "HEAD"],
        cwd=cwd,
        capture_output=True,
        text=True,
        errors="replace",
    )
    if proc.returncode != 0:
        return None
    prod_files = 0
    prod_loc = 0
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        add_s, del_s, rel = parts
        norm = rel.replace("\\", "/")
        base = PurePath(norm).name
        if norm.startswith(NON_PROD_PREFIXES) or base.startswith("test_") or base.endswith(NON_PROD_SUFFIXES):
            continue
        prod_files += 1
        prod_loc += (int(add_s) if add_s.isdigit() else 0) + (int(del_s) if del_s.isdigit() else 0)
    if (max_files is not None and prod_files > max_files) or (max_loc is not None and prod_loc > max_loc):
        f_cap = str(max_files) if max_files is not None else "any"
        l_cap = str(max_loc) if max_loc is not None else "any"
        return (
            f"Diff budget exceeded: {prod_files} non-test file(s) / {prod_loc} LOC changed vs HEAD "
            f"(budget: max {f_cap} files, {l_cap} LOC). Revert unrelated edits in adjacent modules."
        )
    return None


def inspect_git(cwd: Path, blockers: list[str]) -> tuple[str, list[str], list[str], bool]:
    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")

    branch = "detached"
    dirty: list[str] = []
    leaks: list[str] = []
    has_checkpoint = False
    try:
        status = git("status", "--porcelain", "-z", "--untracked-files=all")
        if status.returncode != 0:
            return branch, dirty, leaks, has_checkpoint
        branch = git("branch", "--show-current").stdout.strip() or branch
        cp = git("rev-parse", "--git-path", "agent-checkpoint.md")
        if cp.returncode == 0 and cp.stdout.strip():
            cp_raw = Path(cp.stdout.strip())
            has_checkpoint = (cp_raw if cp_raw.is_absolute() else (cwd / cp_raw)).is_file()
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
    return branch, dirty, leaks, has_checkpoint


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cwd", default=".")
    parser.add_argument("--max-prod-files", type=int, default=None, help="Optional max changed non-test files vs HEAD.")
    parser.add_argument("--max-prod-loc", type=int, default=None, help="Optional max changed non-test LOC vs HEAD.")
    args = parser.parse_args(argv)
    payload: dict[str, Any] = {}
    if not sys.stdin.isatty():
        try:
            payload = json.load(sys.stdin)
        except json.JSONDecodeError:
            pass

    agy = payload.get("hookEventName") == "Stop"
    codex = payload.get("hook_event_name") == "Stop"
    if agy and (
        (payload.get("terminationReason") or "NO_TOOL_CALL") != "NO_TOOL_CALL"
        or payload.get("continuationActive")
        or payload.get("executionNum", 0) not in (0, "0")
        or payload.get("fullyIdle") is False
        or payload.get("error")
        or payload.get("cancelled")
        or payload.get("quotaExceeded")
    ):
        print(json.dumps({"decision": "stop"}))
        return 0
    if codex and payload.get("stop_hook_active"):
        print("{}")
        return 0

    cwd = Path(payload.get("cwd") or args.cwd).resolve()
    blockers: list[str] = []
    branch, dirty, leaks, has_checkpoint = inspect_git(cwd, blockers)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from components import load
    try:
        tools = load(Path(__file__).resolve().parents[1])["tools"]
    except (OSError, ValueError) as exc:
        blockers.append(f"Invalid Overstack config: {exc}")
        tools = {"loop": True, "diff_budget": True}
    streak = load_state(state_paths(cwd, loop_file(payload)))["streak"] if tools["loop"] else 0
    if streak >= 3:
        blockers.append(f"Unresolved {streak}x failure loop in {loop_file(payload)}")

    if tools["diff_budget"]:
        max_files, max_loc = resolve_diff_budget(cwd, _pos_int(args.max_prod_files), _pos_int(args.max_prod_loc))
        if budget_err := check_diff_budget(cwd, max_files, max_loc):
            blockers.append(budget_err)

    agent = "antigravity" if agy else "codex" if codex else detect_agent()
    bridge = "harness-status.json"
    save_state(
        state_paths(cwd, bridge),
        {
            "agent": payload.get("agent") or agent,
            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "branch": branch,
            "dirty_count": len(dirty),
            "dirty_files": dirty[:25],
            "env_leaks": leaks,
            "loop_streak": streak,
            "checkpoint_present": has_checkpoint,
            "ready": not blockers,
        },
    )
    reason = "; ".join(blockers)
    if agy:
        result: dict[str, Any] = {"decision": "continue", "reason": reason} if blockers else {"decision": "stop"}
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
