#!/usr/bin/env python3
"""Zero-token isolated Git worktree manager (.worktrees/<task> on feat/<task>).

Replaces multi-turn LLM git-worktree shell sequences with one deterministic CLI:
  python3 .harness/worktree.py create <task> [--base HEAD]
  python3 .harness/worktree.py status <task>
  python3 .harness/worktree.py list
  python3 .harness/worktree.py remove <task> [--force]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9])?$")
SAFE_ENV_NAMES = (".env.example", ".env.sample", ".env.template", ".env.schema")


class WorktreeError(Exception):
    pass


def clean_git_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_PREFIX",
        "GIT_OBJECT_DIRECTORY",
        "GIT_INDEX_FILE",
    ):
        env.pop(key, None)
    return env


def run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        ["git", "-C", str(cwd), *args],
        env=clean_git_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if check and res.returncode != 0:
        detail = res.stderr.strip() or res.stdout.strip() or f"git {' '.join(args)} failed"
        raise WorktreeError(detail)
    return res


def validate_task(name: str) -> str:
    if not NAME_RE.fullmatch(name) or ".." in name or "@{" in name or name.endswith((".lock", ".")):
        raise WorktreeError(
            "Invalid task name: use 1-64 ASCII letters, digits, dots, underscores, or hyphens (no '..')."
        )
    return name


def resolve_main_repo(start: Path) -> tuple[Path, Path]:
    probe = run_git(start, "rev-parse", "--path-format=absolute", "--git-common-dir", check=False)
    if probe.returncode != 0 or not probe.stdout.strip():
        raise WorktreeError(f"Not inside a Git repository: {start}")
    common_dir = Path(probe.stdout.strip()).resolve()
    if common_dir.name == ".git":
        main_root = common_dir.parent
    else:
        top = run_git(start, "rev-parse", "--show-toplevel").stdout.strip()
        main_root = Path(top).resolve()
    return main_root, common_dir


def ensure_worktrees_dir(main_root: Path, common_dir: Path) -> Path:
    wt_root = main_root / ".worktrees"
    if wt_root.is_symlink():
        raise WorktreeError("Refusing symlinked .worktrees directory.")
    wt_root.mkdir(parents=True, exist_ok=True)
    if wt_root.resolve() != wt_root:
        raise WorktreeError(".worktrees escapes the main repository root.")

    info_exclude = common_dir / "info" / "exclude"
    try:
        info_exclude.parent.mkdir(parents=True, exist_ok=True)
        existing = info_exclude.read_text(encoding="utf-8") if info_exclude.is_file() else ""
        lines = {line.strip() for line in existing.splitlines()}
        if ".worktrees/" not in lines and "/.worktrees/" not in lines:
            prefix = "" if (not existing or existing.endswith("\n")) else "\n"
            info_exclude.write_text(existing + prefix + ".worktrees/\n", encoding="utf-8")
    except OSError:
        pass
    return wt_root


def copy_safe_templates(main_root: Path, target: Path) -> list[str]:
    copied: list[str] = []
    for name in SAFE_ENV_NAMES:
        src = main_root / name
        dst = target / name
        if src.is_file() and not src.is_symlink() and not dst.exists():
            shutil.copy2(src, dst)
            copied.append(name)
    return copied


def dirty_entries(wt_path: Path) -> list[str]:
    out = run_git(wt_path, "status", "--porcelain", "-z", "--untracked-files=all").stdout
    items = iter(out.split("\0"))
    dirty: list[str] = []
    for entry in items:
        if not entry:
            continue
        dirty.append(entry[3:])
        if set(entry[:2]) & {"R", "C"}:
            next(items, None)
    return dirty


def cmd_create(main_root: Path, common_dir: Path, task: str, base: str) -> dict[str, object]:
    validate_task(task)
    if run_git(main_root, "rev-parse", "--verify", f"{base}^{{commit}}", check=False).returncode != 0:
        raise WorktreeError(f"Base revision '{base}' does not exist (make an initial commit first).")

    wt_root = ensure_worktrees_dir(main_root, common_dir)
    target = wt_root / task
    branch = f"feat/{task}"

    if target.exists():
        if target.is_symlink() or not (target / ".git").exists():
            raise WorktreeError(f"Target path already exists and is not a valid Git worktree: {target}")
        cur_branch = run_git(target, "branch", "--show-current").stdout.strip() or "HEAD"
        head = run_git(target, "rev-parse", "--short", "HEAD").stdout.strip()
        return {"status": "reused", "task": task, "branch": cur_branch, "head": head, "path": str(target)}

    branch_exists = run_git(main_root, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}", check=False).returncode == 0
    if branch_exists:
        run_git(main_root, "worktree", "add", str(target), branch)
    else:
        run_git(main_root, "worktree", "add", "-b", branch, str(target), base)

    copied = copy_safe_templates(main_root, target)
    head = run_git(target, "rev-parse", "--short", "HEAD").stdout.strip()
    payload: dict[str, object] = {"status": "created", "task": task, "branch": branch, "head": head, "path": str(target)}
    if copied:
        payload["copied_templates"] = copied
    return payload


def cmd_status(main_root: Path, task: str) -> dict[str, object]:
    validate_task(task)
    target = main_root / ".worktrees" / task
    if not target.is_dir() or not (target / ".git").exists():
        raise WorktreeError(f"Worktree '.worktrees/{task}' does not exist.")
    branch = run_git(target, "branch", "--show-current").stdout.strip() or "HEAD"
    head = run_git(target, "rev-parse", "--short", "HEAD").stdout.strip()
    dirty = dirty_entries(target)
    stat = run_git(target, "diff", "--stat", "HEAD", check=False).stdout.strip()
    return {
        "task": task,
        "branch": branch,
        "head": head,
        "dirty_count": len(dirty),
        "dirty_files": dirty[:25],
        "diff_stat": stat,
        "path": str(target),
    }


def cmd_list(main_root: Path) -> dict[str, object]:
    wt_root = main_root / ".worktrees"
    items: list[dict[str, object]] = []
    if wt_root.is_dir() and not wt_root.is_symlink():
        for child in sorted(wt_root.iterdir(), key=lambda p: p.name):
            if child.is_dir() and not child.is_symlink() and (child / ".git").exists():
                branch = run_git(child, "branch", "--show-current", check=False).stdout.strip() or "HEAD"
                head = run_git(child, "rev-parse", "--short", "HEAD", check=False).stdout.strip()
                dirty = dirty_entries(child)
                items.append({
                    "task": child.name,
                    "branch": branch,
                    "head": head,
                    "dirty": bool(dirty),
                    "dirty_count": len(dirty),
                    "path": str(child),
                })
    return {"worktrees": items}


def cmd_remove(main_root: Path, task: str, force: bool) -> dict[str, object]:
    validate_task(task)
    target = main_root / ".worktrees" / task
    if not target.exists():
        raise WorktreeError(f"Worktree '.worktrees/{task}' does not exist.")
    if target.is_symlink() or not (target / ".git").exists():
        raise WorktreeError(f"Refusing to remove non-worktree path: {target}")
    dirty = dirty_entries(target)
    if dirty and not force:
        raise WorktreeError(
            f"Worktree '.worktrees/{task}' has {len(dirty)} uncommitted/untracked file(s); commit or pass --force."
        )
    branch = run_git(target, "branch", "--show-current", check=False).stdout.strip() or f"feat/{task}"
    args = ["worktree", "remove", *(["--force"] if force else []), str(target)]
    run_git(main_root, *args)
    return {"status": "removed", "task": task, "retained_branch": branch, "path": str(target)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=Path(sys.argv[0]).name, description=__doc__)
    parser.add_argument("--cwd", default=".", help="Repository path (default: current directory).")
    sub = parser.add_subparsers(dest="action", required=True)

    p_create = sub.add_parser("create", help="Create or reuse .worktrees/<task> on branch feat/<task>.")
    p_create.add_argument("task")
    p_create.add_argument("--base", default="HEAD", help="Base Git revision (default: HEAD).")

    p_status = sub.add_parser("status", help="Inspect clean/dirty state of .worktrees/<task>.")
    p_status.add_argument("task")

    sub.add_parser("list", help="List active worktrees under .worktrees/.")

    p_remove = sub.add_parser("remove", help="Remove .worktrees/<task> while keeping its Git branch.")
    p_remove.add_argument("task")
    p_remove.add_argument("--force", action="store_true", help="Discard uncommitted/untracked changes.")

    args = parser.parse_args(argv)
    cwd = Path(args.cwd).expanduser().resolve()
    try:
        main_root, common_dir = resolve_main_repo(cwd)
        if args.action == "create":
            result = cmd_create(main_root, common_dir, args.task, args.base)
        elif args.action == "status":
            result = cmd_status(main_root, args.task)
        elif args.action == "list":
            result = cmd_list(main_root)
        else:
            result = cmd_remove(main_root, args.task, args.force)
    except WorktreeError as exc:
        print(f"[worktree] Error: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
