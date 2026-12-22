"""Shared component inventory for Overstack, its hooks and Doctor."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from bindings import PATHS, unique_keys

CONFIG = ".harness/config.json"
CORE = ("run.sh", "manage.py", "doctor.py", "skills.py", "components.py", "bindings.py", "config.json")
HOOKS = ("guard", "loop", "stop")
TOOLS = (*HOOKS, "brief", "changed", "worktree", "cross_review", "diff_budget")
GIT = {"pre_commit": "pre-commit", "pre_push": "pre-push", "test_delta": "test_delta.py"}
SKILLS = ("checkpoint", "bugfix", "cross-review")
DEPENDENCIES = {"diff_budget": "stop", "test_delta": "pre_commit", "cross-review": "cross_review"}
PROFILES = {
    "lite": {"guard", "brief", "pre_commit", "pre_push"},
    "standard": {"guard", "brief", "pre_commit", "pre_push", "loop", "stop", "changed", "worktree", "checkpoint", "bugfix"},
    "full": set(TOOLS) | set(GIT) | set(SKILLS),
}


def load(root: Path) -> dict:
    config = json.loads((root / CONFIG).read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(config, dict) or set(config) != {"clients", "tools", "git", "skills"}:
        raise ValueError(f"{CONFIG} must contain clients, tools, git and skills")
    for key, allowed in (("clients", PATHS), ("skills", SKILLS)):
        names = config[key]
        if (not isinstance(names, list) or any(not isinstance(n, str) or n not in allowed for n in names)
                or len(set(names)) != len(names)):
            raise ValueError(f"Expected unique {key} from {', '.join(allowed)}")
    for key, allowed in (("tools", TOOLS), ("git", GIT)):
        flags = config[key]
        if not isinstance(flags, dict) or set(flags) != set(allowed) or any(type(v) is not bool for v in flags.values()):
            raise ValueError(f"Expected boolean {key} flags for {', '.join(allowed)}")
    selected = enabled(config)
    for child, parent in DEPENDENCIES.items():
        if child in selected and parent not in selected:
            raise ValueError(f"{child} requires {parent}")
    return config


def enabled(config: dict) -> set[str]:
    return set(config["skills"]) | {name for group in ("tools", "git") for name, on in config[group].items() if on}


def inventory(config: dict):
    for name, active in config["tools"].items():
        if name != "diff_budget":
            yield name, f".harness/{name}.py", active
    for name, path in GIT.items():
        yield name, f".githooks/{path}", config["git"][name]
    for name in SKILLS:
        for folder in (".agents", ".claude"):
            active = name in config["skills"] and (folder != ".claude" or "claude" in config["clients"])
            yield name, f"{folder}/skills/{name}/SKILL.md", active


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.PIPE,
                                   stdin=subprocess.DEVNULL, timeout=3).strip()


def hooks_active(root: Path) -> bool:
    return (root / git(root, "rev-parse", "--git-path", "hooks")).resolve() == root / ".githooks"


def install_hooks(root: Path) -> None:
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("Run install-hooks in the project root")
    hooks = root / git(root, "rev-parse", "--git-path", "hooks")
    if not hooks_active(root):
        configured = subprocess.run(["git", "config", "--get", "core.hooksPath"], cwd=root, capture_output=True)
        if configured.returncode != 1 or (hooks.is_dir() and any(
            f.is_file() and not f.name.endswith(".sample") for f in hooks.iterdir()
        )):
            raise ValueError("Existing Git hooks found. Preserve the chain and integrate Overstack manually.")
    config = load(root)
    directory = root / ".githooks"
    if directory.resolve() != directory:
        raise ValueError("Refusing symlinked .githooks")
    if not config["git"]["pre_commit"] and not config["git"]["pre_push"]:
        raise ValueError("Select a Git hook before installation")
    for name in ("pre_commit", "pre_push"):
        path = root / ".githooks" / GIT[name]
        if not config["git"][name] and path.exists():
            raise ValueError(f"Unexpected active {path.name}. Run manage.py apply first.")
        if config["git"][name] and (not path.is_file() or path.is_symlink() or not os.access(path, os.X_OK)):
            raise ValueError(f"Missing or non-executable hook: {path.name}")
    if not hooks_active(root):
        for path in directory.iterdir():
            if path.name not in GIT.values() and not path.name.endswith(".disabled") and os.access(path, os.X_OK):
                raise ValueError(f"Review unrecognized hook before installing: {path.name}")
        git(root, "config", "--local", "core.hooksPath", ".githooks")


def check_if_changed(root: Path, config: dict) -> None:
    """Cache diagnostics per checkout, outside the index. Never write hook protocol output."""
    import hashlib
    import sys
    import tempfile

    git_dir = root / ".git"
    common = git_dir
    if not git_dir.is_dir():
        git_dir = root / git(root, "rev-parse", "--absolute-git-dir")
        common = root / git(root, "rev-parse", "--git-common-dir")
    cache = git_dir / "overstack-doctor.sha256"
    fingerprint = hashlib.sha256()
    paths = ["AGENTS.md", "CLAUDE.md", ".gitignore", *PATHS.values(), common / "config", git_dir / "config.worktree"]
    paths.extend(".harness/" + name for name in CORE)
    paths.extend(rel for _, rel, _ in inventory(config))
    for rel in paths:
        try:
            info = (root / rel).stat()
        except FileNotFoundError:
            fingerprint.update(b"missing")
        else:
            fingerprint.update(f"{info.st_mtime_ns},{info.st_size},{info.st_mode};".encode())
    digest = fingerprint.hexdigest()
    if not cache.is_symlink() and cache.is_file() and cache.read_bytes() == digest.encode():
        return
    from doctor import inspect_workspace
    checks, _ = inspect_workspace(root, strict=False)
    for item in checks:
        if item["status"] in ("warn", "fail"):
            print(f"[doctor] {item['check']}: {item['detail']}", file=sys.stderr)
    with tempfile.NamedTemporaryFile(dir=git_dir, delete=False) as tmp:
        tmp.write(digest.encode())
    Path(tmp.name).replace(cache)


def run_hook() -> None:
    import runpy
    import sys

    root = Path(__file__).resolve().parents[1]
    if len(sys.argv) != 2 or sys.argv[1] not in {f".harness/{name}.py" for name in HOOKS}:
        sys.exit("Use manage.py to select tools.")
    script = root / sys.argv[1]
    try:
        config = load(root)
        if not config["tools"][script.stem]:
            print("{}")
            return
        if script.stem == next(name for name in HOOKS if config["tools"][name]):
            check_if_changed(root, config)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"[doctor] {exc}", file=sys.stderr)
    if not script.is_file():
        print(f"[doctor] Missing enabled hook {script.name}", file=sys.stderr)
        sys.exit(2)
    sys.argv = [str(script)]
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    run_hook()
