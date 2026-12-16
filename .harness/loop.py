#!/usr/bin/env python3
"""PostToolUse loop detector: catches 3 identical consecutive failures (0 tokens).

Stores failure streaks per session under the Git directory, off-index.
CLI calls without a session ID use harness-loop-state.json. On 3 identical failures, injects a hypothesis-switch signal.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any

NOISE_RE = re.compile(r"(\b0x[0-9a-fA-F]+\b|\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}\b|\bpid=\d+\b)")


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


@contextmanager
def lock_state(paths: list[Path]):
    # Lock a stable sibling: os.replace changes the state file inode.
    for path in paths:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            lock = path.with_suffix(".lock").open("a+b")
        except OSError:
            continue
        with lock:
            if os.name == "posix":
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            elif os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            yield
        return
    raise OSError("Cannot lock loop state")


def compute_signature(command: str, exit_code: int, output: str) -> str:
    first_error = ""
    for line in output.splitlines():
        stripped = NOISE_RE.sub("<num>", line.strip())
        if stripped:
            first_error = stripped[:200]
            if any(tok in stripped.lower() for tok in ("error", "fail", "assert", "exception", "traceback")):
                break
    basis = f"{command.strip()[:160]}|exit={exit_code}|{first_error}"
    return hashlib.sha256(basis.encode("utf-8", errors="replace")).hexdigest()[:16]


def parse_event(payload: dict) -> tuple[str, int, str]:
    if payload.get("hookEventName") == "PostToolUse":
        call = payload.get("toolCall") or {}
        args = call.get("args") or {}
        cmd = args.get("CommandLine") or args.get("Path") or args.get("TargetFile") or ""
        error = payload.get("error")
        return f"{call.get('name')} {cmd}", int(bool(error)), str(error)

    if payload.get("hook_event_name") == "PostToolUseFailure":
        payload = {**payload, "is_error": True, "tool_response": str(payload.get("error", ""))}
    inputs = payload.get("tool_input") or {}
    cmd = inputs.get("command") if isinstance(inputs, dict) else inputs
    cmd = str(cmd or payload.get("tool_name") or "tool")
    response = payload.get("tool_response") or {}
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except json.JSONDecodeError:
            pass
    code = 0
    output = str(response)
    if isinstance(response, dict):
        meta = response.get("metadata") or {}
        raw = response.get("exit_code", response.get("exitCode", response.get("returncode", meta.get("exit_code"))))
        if str(raw).lstrip("-").isdigit():
            code = int(raw)
        if response.get("is_error") or response.get("error") or response.get("success") is False:
            code = code or 1
        output = str(response.get("stderr") or response.get("stdout") or response.get("output") or output)
    elif match := re.search(r"(?im)^(?:process exited with code|exit code:)\s*(-?\d+)", output):
        code = int(match[1])
    return cmd, code or int(bool(payload.get("is_error"))), output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", default="")
    parser.add_argument("--exit-code", type=int)
    parser.add_argument("--output", default="")
    parser.add_argument("--threshold", type=int, default=3)
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    payload = {}
    if not args.reset and args.exit_code is None and not args.command and not sys.stdin.isatty():
        try:
            payload = json.load(sys.stdin)
        except json.JSONDecodeError:
            pass
    cwd = Path(payload.get("cwd") or Path.cwd()).resolve()
    paths = state_paths(cwd, loop_file(payload))
    cmd, code, output = parse_event(payload) if payload else (args.command, args.exit_code, args.output)
    agy = payload.get("hookEventName") == "PostToolUse"
    codex = payload.get("hook_event_name") == "PostToolUse"
    context = {}
    with lock_state(paths):
        if not code or args.reset:
            save_state(paths, {"signature": "", "streak": 0})
            result = {"status": "reset" if args.reset else "ok", "streak": 0}
        else:
            sig = compute_signature(cmd, code, output)
            previous = load_state(paths)
            streak = previous["streak"] + 1 if previous.get("signature") == sig else 1
            save_state(paths, {"signature": sig, "streak": streak, "last_exit_code": code})
            result = {"status": "recorded", "streak": streak, "signature": sig}
    if result["streak"] >= max(2, args.threshold):
        advice = f"LOOP_DETECTED ({streak}x identical failure, sig={sig}). Inspect the error and try a new hypothesis."
        print(advice, file=sys.stderr)
        result.update(status="loop_detected", systemMessage=advice)
        context = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": advice}}

    if payload.get("hook_event_name") == "PostToolUseFailure":
        print(json.dumps({"systemMessage": result["systemMessage"]} if context else {}))
    else:
        print(json.dumps({} if agy else context if codex else result))
    return 2 if args.strict and context and not (agy or codex) else 0


if __name__ == "__main__":
    raise SystemExit(main())
