#!/usr/bin/env python3
"""Preview, install or check a shared Overstack profile. Hooks stay project-local."""
from __future__ import annotations

import argparse
from datetime import date
import os
from pathlib import Path
import stat
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("bugfix", "checkpoint", "cross-review")
TOOLS = ("brief.py", "changed.py", "cross_review.py", "doctor.py", "guard.py",
         "loop.py", "run.sh", "stop.py", "worktree.py")
RULES = (".claude/CLAUDE.md", ".codex/AGENTS.md", ".config/opencode/AGENTS.md",
         ".gemini/GEMINI.md", ".gemini/AGENTS.md")


def snapshot(relative: str) -> bytes:
    source = ROOT / relative
    if source.resolve(strict=True) != source or not source.is_file():
        raise ValueError(f"Expected a regular template file: {source}")
    return source.read_bytes()


def points_to(path: Path, target: Path) -> bool:
    if not path.is_symlink():
        return False
    # Windows readlink can return a device path for an ordinary drive or UNC target.
    if os.name == "nt" and target.exists():
        return path.resolve() == target
    return path.readlink() in (target, Path(os.path.relpath(target, path.parent)))


def plain_directory(info: os.stat_result) -> bool:
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    return stat.S_ISDIR(info.st_mode) and not reparse


def safe_directory(home: Path, directory: Path) -> None:
    """Never write through a redirected profile directory, including Windows junctions."""
    current = home
    for part in directory.relative_to(home).parts:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return
        if not plain_directory(info):
            raise ValueError(f"Expected a real profile directory: {current}")


def profile(home: Path) -> dict[Path, bytes | Path]:
    rules = home / ".agents/AGENTS.md"
    skills = home / ".agents/skills"
    files: dict[Path, bytes | Path] = {rules: snapshot("AGENTS.md")}
    for name in SKILLS:
        relative = f".agents/skills/{name}/SKILL.md"
        files[home / relative] = snapshot(relative)
    for name in TOOLS:
        relative = f".harness/{name}"
        files[home / relative] = snapshot(relative)
    for relative in RULES:
        files[home / relative] = rules
    for client in (".claude", ".codex"):
        folder = home / client / "skills"
        safe_directory(home, folder.parent)
        if not points_to(folder, skills):
            for name in SKILLS:
                files[folder / name] = skills / name
    return files


def changes(home: Path, files: dict[Path, bytes | Path]) -> dict[Path, bytes | Path]:
    pending = {}
    for path, value in files.items():
        safe_directory(home, path.parent)
        if os.path.lexists(path):
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                if isinstance(value, Path) and points_to(path, value):
                    continue
            elif stat.S_ISREG(info.st_mode):
                if isinstance(value, bytes) and path.read_bytes() == value:
                    continue
            elif not (path.name in SKILLS and plain_directory(info)):
                raise ValueError(f"Refusing to replace directory or special file: {path}")
        pending[path] = value
    return pending


def backup_name(path: Path) -> Path:
    # Keep old SKILL.md files out of discovery and preserve relative link depth.
    skill = path.name in SKILLS
    base = f"{path.parent if skill else path}.bak-{date.today()}"
    candidate = Path(base)
    index = 0
    while os.path.lexists(candidate):
        if skill and plain_directory(candidate.lstat()) and not os.path.lexists(candidate / path.name):
            break
        index += 1
        candidate = Path(f"{base}.{index}")
    if skill:
        candidate.mkdir(exist_ok=True)
        return candidate / path.name
    return candidate


def install(home: Path, files: dict[Path, bytes | Path], pending: dict[Path, bytes | Path],
            replace: bool) -> None:
    home.mkdir(parents=True, exist_ok=True)
    # Stage *all* files and symlinks before moving even one existing setting.
    with TemporaryDirectory(dir=home, prefix=".overstack-") as temp:
        staged = {}
        for index, (path, value) in enumerate(pending.items()):
            src = Path(temp) / str(index)
            if isinstance(value, Path):
                try:
                    src.symlink_to(value, target_is_directory=path.name in SKILLS)
                except OSError as exc:
                    raise OSError(f"Cannot create symlinks. On Windows check Developer Mode. {exc}") from exc
            else:
                src.write_bytes(value)
                if path.parent.name == ".harness":
                    src.chmod(0o700)
            staged[path] = src

        installed: list[Path] = []
        backups: dict[Path, Path] = {}
        try:
            for path, src in staged.items():
                safe_directory(home, path.parent)
                path.parent.mkdir(parents=True, exist_ok=True)
                if os.path.lexists(path):
                    if not replace:
                        raise FileExistsError(path)
                    backup = backup_name(path)
                    path.rename(backup)
                    backups[path] = backup
                    print(f"Backup {backup}")
                src.rename(path)
                installed.append(path)
            if changes(home, files):
                raise OSError("Profile verification failed")
        except BaseException:
            for path in reversed(installed):
                path.unlink()
            for path, backup in reversed(backups.items()):
                backup.rename(path)
            raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Install the previewed files and links.")
    mode.add_argument("--check", action="store_true", help="Return 1 for missing or changed entries.")
    parser.add_argument("--replace", action="store_true", help="Back up conflicts before replacing them.")
    parser.add_argument("--home", type=Path, default=Path.home(), help="Profile home (default: current user).")
    args = parser.parse_args()
    if args.replace and not args.apply:
        parser.error("--replace requires --apply")
    try:
        home = args.home.expanduser().resolve()
        if home == ROOT:
            raise ValueError("The template itself cannot be the profile home")
        files = profile(home)
        pending = changes(home, files)
        if not pending:
            print("Shared profile verified.")
            return 0
        conflict = False
        for path, value in pending.items():
            action = "Link" if isinstance(value, Path) else "Copy"
            if os.path.lexists(path):
                action = "Conflict"
                conflict = True
            print(f"{action} {path}" + (f" -> {value}" if isinstance(value, Path) else ""))
        if conflict and not args.replace:
            print("Review conflicts before using --apply --replace.", file=sys.stderr)
            return 1
        if args.apply:
            install(home, files, pending, args.replace)
            print("Shared profile installed and verified.")
        elif not args.check:
            print("Preview only. Use --apply to install.")
        return int(args.check)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Profile error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
