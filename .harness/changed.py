#!/usr/bin/env python3
"""Zero-token incremental linter & formatter runner for changed Git files only.

Checks or formats only modified, staged, and untracked files in the working tree
instead of scanning the entire repository:
  python3 .harness/changed.py --list
  python3 .harness/changed.py --auto [--write]
  python3 .harness/changed.py --ruff ruff --prettier npx --write
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

PY_EXTS = {".py", ".pyi"}
JS_EXTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts"}
WEB_EXTS = JS_EXTS | {".json", ".css", ".scss", ".html", ".md", ".yaml", ".yml"}


def git_status_files(root: Path) -> list[str]:
    proc = subprocess.run(
        [
            "git",
            "--literal-pathspecs",
            "-c",
            "core.fsmonitor=false",
            "status",
            "--porcelain=v1",
            "--no-renames",
            "--untracked-files=all",
            "--ignore-submodules=all",
            "-z",
        ],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=6,
        check=True,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
    )
    seen: set[str] = set()
    files: list[str] = []
    for entry in proc.stdout.split(b"\0"):
        if not entry:
            continue
        code = entry[:2]
        rel = os.fsdecode(entry[3:])
        if b"D" in code or rel in seen:
            continue
        candidate = Path(rel)
        if candidate.is_absolute() or ".." in candidate.parts or ".git" in candidate.parts:
            continue
        full = root / candidate
        try:
            info = os.lstat(full)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode) or full.resolve() != (root / candidate).resolve():
            continue
        seen.add(rel)
        files.append(rel)
    return sorted(files)


def find_tool(root: Path, explicit: str, name: str) -> str | None:
    if explicit:
        return explicit
    local_bin = root / "node_modules" / ".bin" / (f"{name}.cmd" if os.name == "nt" else name)
    if local_bin.is_file():
        return str(local_bin)
    venv_bin = root / ".venv" / ("Scripts" if os.name == "nt" else "bin") / (f"{name}.exe" if os.name == "nt" else name)
    if venv_bin.is_file():
        return str(venv_bin)
    return shutil.which(name)


def run_step(cmd: list[str], cwd: Path, timeout: int) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=Path(sys.argv[0]).name, description=__doc__)
    parser.add_argument("--cwd", default=".", help="Git workspace root (default: current directory).")
    parser.add_argument("--list", action="store_true", help="List changed files as JSON and exit.")
    parser.add_argument("--auto", action="store_true", help="Auto-detect installed ruff, prettier, and eslint.")
    parser.add_argument("--write", action="store_true", help="Apply safe formatting fixes in-place.")
    parser.add_argument("--ruff", default="", help="Explicit ruff binary path.")
    parser.add_argument("--prettier", default="", help="Explicit prettier binary path.")
    parser.add_argument("--eslint", default="", help="Explicit eslint binary path.")
    parser.add_argument("--timeout", type=int, default=30, help="Per-tool timeout in seconds.")
    args = parser.parse_args(argv)

    root = Path(args.cwd).expanduser().resolve()
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        root = Path(top).resolve()
        files = git_status_files(root)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"[changed] Error: cannot inspect Git workspace: {exc}", file=sys.stderr)
        return 2

    if args.list:
        print(json.dumps({"cwd": str(root), "count": len(files), "files": files}))
        return 0

    if not files:
        print("[changed] PASS (0 changed files)")
        return 0

    ruff = find_tool(root, args.ruff, "ruff") if (args.auto or args.ruff) else None
    prettier = find_tool(root, args.prettier, "prettier") if (args.auto or args.prettier) else None
    eslint = find_tool(root, args.eslint, "eslint") if (args.auto or args.eslint) else None

    py_files = [f for f in files if Path(f).suffix.lower() in PY_EXTS]
    js_files = [f for f in files if Path(f).suffix.lower() in JS_EXTS]
    web_files = [f for f in files if Path(f).suffix.lower() in WEB_EXTS]

    steps: list[tuple[str, list[str]]] = []
    if ruff and py_files:
        fmt_cmd = [ruff, "format", *([] if args.write else ["--check"]), "--no-cache", "--", *py_files]
        steps.append(("ruff-format", fmt_cmd))
        steps.append(("ruff-check", [ruff, "check", "--no-cache", "--", *py_files]))
    if prettier and web_files:
        mode = "--write" if args.write else "--check"
        steps.append(("prettier", [prettier, mode, "--", *web_files]))
    if eslint and js_files:
        steps.append(("eslint", [eslint, "--", *js_files]))

    if not steps:
        print(f"[changed] PASS ({len(files)} changed file(s), no matching linters configured)")
        return 0

    failures = 0
    for label, cmd in steps:
        try:
            code, output = run_step(cmd, root, max(5, args.timeout))
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"[changed] FAIL {label}: {exc}", file=sys.stderr)
            failures += 1
            continue
        if code != 0:
            failures += 1
            print(f"[changed] FAIL {label} (exit={code}):", file=sys.stderr)
            if output:
                print(output, file=sys.stderr)

    if failures:
        return 1
    ran = ", ".join(label for label, _ in steps)
    print(f"[changed] PASS ({len(files)} changed file(s); ran {ran})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
