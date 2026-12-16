#!/usr/bin/env python3
"""Zero-token Overstack health diagnostic (rules budget, sandboxes, hooks, CLIs).

Usage:
  python3 .harness/doctor.py [--cwd .] [--json] [--strict]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bindings
from components import CORE, HOOKS, enabled, hooks_active, inventory, load


def check_bindings(path: Path, selected: set[str] | None = None) -> tuple[str, str]:
    client = next(key for key, rel in bindings.PATHS.items() if path.name == Path(rel).name)
    try:
        bindings.validate(client, path.read_text(encoding="utf-8"), set(HOOKS) if selected is None else selected)
    except (ValueError, OSError) as exc:
        return "fail", f"Invalid {client} config: {exc}"
    if client == "codex" and bindings.tomllib is None:
        return "warn", "Canonical hooks checked. Full TOML validation requires Python 3.11+."
    return "ok", "Configuration present." if client == "opencode" else "Selected bindings verified. Check client trust separately."


def detect_clis() -> list[str]:
    found: list[str] = []
    for name, bins in (
        ("codex", ("codex",)),
        ("antigravity", ("agy", "gemini")),
        ("opencode", ("opencode",)),
        ("claude", ("claude",)),
    ):
        if any(shutil.which(b) for b in bins):
            found.append(name)
    return found


def inspect_workspace(root: Path, strict: bool) -> tuple[list[dict[str, str]], bool]:
    checks: list[dict[str, str]] = []

    def record(name: str, status: str, detail: str) -> None:
        checks.append({"check": name, "status": status, "detail": detail})

    agents_md = root / "AGENTS.md"
    if not agents_md.is_file():
        record("agents_md", "fail", "Missing AGENTS.md at project root.")
    else:
        lines = agents_md.read_text(encoding="utf-8").strip().splitlines()
        if len(lines) <= 15:
            record("agents_md", "ok", f"AGENTS.md is lean ({len(lines)} lines, <= 15-line budget).")
        else:
            record("agents_md", "warn", f"AGENTS.md has {len(lines)} lines (> 15-line budget; trim /init bloat).")

    try:
        config = load(root)
    except (ValueError, OSError) as exc:
        record("config", "fail", str(exc))
        return checks, False

    missing = [name for name in CORE if not (root / ".harness" / name).is_file()]
    record("core", "fail" if missing else "ok", f"Missing {missing}" if missing else "Core files present.")
    ignore = root / ".gitignore"
    lines = ignore.read_text(encoding="utf-8").splitlines() if ignore.is_file() else []
    ignored = ".env" in lines and (not config["tools"]["worktree"] or ".worktrees/" in lines)
    record("gitignore", "ok" if ignored else "fail", "Exclusions present." if ignored else "Check .env and .worktrees/ exclusions.")

    selected = enabled(config)
    for client, rel in bindings.PATHS.items():
        path = root / rel
        if client not in config["clients"]:
            if client != "opencode" and path.is_file() and ".harness/" in path.read_text(encoding="utf-8"):
                status, detail = check_bindings(path, set())
                if status == "fail":
                    record(client, "fail", f"{detail} Run manage.py apply.")
                    continue
            record(client, "disabled", "Not selected.")
        elif client == "claude" and (not (root / "CLAUDE.md").is_file() or
                                    "@AGENTS.md" not in (root / "CLAUDE.md").read_text(encoding="utf-8")):
            record(client, "fail", "Missing CLAUDE.md bridge to @AGENTS.md.")
        else:
            record(client, *check_bindings(path, selected & set(HOOKS)))

    for name, rel, active in inventory(config):
        path = root / rel
        if not active:
            parked = (root / (rel + ".disabled")).is_file()
            if path.is_file() and (name in ("pre_commit", "pre_push") or path.name == "SKILL.md"):
                record(name, "fail", f"{rel} is still discoverable. Run manage.py apply.")
            else:
                record(name, "disabled" if parked or path.is_file() else "absent", rel)
        elif not path.is_file():
            record(name, "fail", f"Missing {rel}")
        elif name in ("pre_commit", "pre_push") and not os.access(path, os.X_OK):
            record(name, "fail", f"Not executable: {rel}")
        else:
            record(name, "ok", rel)
    record("diff_budget", "ok" if "diff_budget" in selected else "disabled", "Uses configured limits in stop.py.")
    if selected & {"pre_commit", "pre_push"}:
        try:
            active = hooks_active(root)
        except (OSError, subprocess.SubprocessError):
            active = False
        if active:
            record("git_hooks", "ok", "Git resolves hooks to .githooks.")
        else:
            record("git_hooks", "fail" if strict else "warn", "Review hooks, then run python3 .harness/manage.py install-hooks")

    clis = detect_clis()
    record(
        "agent_clis",
        "ok",
        f"Detected agent CLIs in PATH: {', '.join(clis)}" if clis else "No agent CLIs detected in PATH (offline/GUI mode).",
    )

    healthy = all(item["status"] != "fail" for item in checks)
    return checks, healthy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=Path(sys.argv[0]).name, description=__doc__)
    parser.add_argument("--cwd", default=".", help="Project root to inspect (default: current directory).")
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    parser.add_argument("--strict", action="store_true", help="Fail if optional local git core.hooksPath is not yet configured.")
    args = parser.parse_args(argv)

    root = Path(args.cwd).expanduser().resolve()
    checks, healthy = inspect_workspace(root, strict=args.strict)

    if args.json:
        print(json.dumps({"cwd": str(root), "ok": healthy, "checks": checks}))
    else:
        icons = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL", "disabled": "OFF ", "absent": "N/A "}
        for item in checks:
            print(f"[doctor] {icons[item['status']]} {item['check']:13s} {item['detail']}")
        verdict = "READY" if healthy else "FAILED"
        active = [c for c in checks if c["status"] not in ("disabled", "absent")]
        print(f"[doctor] {verdict} ({sum(c['status'] == 'ok' for c in checks)}/{len(active)} enabled checks ok)")
    return 0 if healthy else 1


if __name__ == "__main__":
    raise SystemExit(main())
