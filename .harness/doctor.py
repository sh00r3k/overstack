#!/usr/bin/env python3
"""Zero-token Overstack health diagnostic (rules budget, sandboxes, hooks, CLIs).

Usage:
  python3 .harness/doctor.py [--cwd .] [--json] [--strict]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

EXPECTED_TOOLS = (
    ".harness/run.sh",
    ".harness/worktree.py",
    ".harness/brief.py",
    ".harness/changed.py",
    ".harness/guard.py",
    ".harness/loop.py",
    ".harness/stop.py",
    ".harness/doctor.py",
    ".harness/profile.py",
    ".harness/cross_review.py",
    ".githooks/pre-commit",
    ".githooks/pre-push",
    ".githooks/test_delta.py",
)
EXPECTED_SKILLS = ("checkpoint", "bugfix", "cross-review")


def check_bindings(path: Path) -> tuple[str, str]:
    """Inspect declarations without executing project commands or granting trust."""
    try:
        source = path.read_text(encoding="utf-8")
        if path.suffix == ".toml":
            try:
                import tomllib
            except ImportError:
                return "warn", "Codex config validation requires Python 3.11+."
            hooks = tomllib.loads(source)["hooks"]
        else:
            hooks = json.loads(source)["harness" if path.name == "hooks.json" else "hooks"]
        expected = {"PreToolUse": "guard", "PostToolUse": "loop", "Stop": "stop"}
        if path.name == "settings.json":
            expected["PostToolUseFailure"] = "loop"
        for event, tool in expected.items():
            command = f'git -c "alias.overstack=!sh .harness/run.sh" overstack .harness/{tool}.py'
            if not any(
                handler.get("type") == "command" and handler.get("command") == command
                for group in hooks[event] for handler in group.get("hooks", [group])
            ):
                return "fail", f"Missing Overstack {event} command in {path.name}."
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return "fail", f"Invalid hook config {path.name}: {exc}"
    return "ok", "Hook commands configured. Verify trust and activation in the client."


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

    claude_md = root / "CLAUDE.md"
    claude_cfg = root / ".claude" / "settings.json"
    if claude_md.is_file() and "@AGENTS.md" in claude_md.read_text(encoding="utf-8") and claude_cfg.is_file():
        record("claude_config", "ok", "CLAUDE.md -> @AGENTS.md bridge and .claude/settings.json present.")
    else:
        record("claude_config", "fail", "Missing CLAUDE.md (@AGENTS.md) or .claude/settings.json.")

    gitignore = root / ".gitignore"
    codex_cfg = root / ".codex" / "config.toml"
    opencode_cfg = root / "opencode.json"
    agy_hooks = root / ".agents" / "hooks.json"
    for client, path in (("codex", codex_cfg), ("claude", claude_cfg), ("agy", agy_hooks)):
        record(client + "_hooks", *check_bindings(path))
    if all(p.is_file() for p in (gitignore, codex_cfg, opencode_cfg, agy_hooks)):
        gi_text = gitignore.read_text(encoding="utf-8")
        if ".env" in gi_text and ".worktrees/" in gi_text:
            record("sandboxes", "ok", "Sandbox configs present for Codex, Antigravity, OpenCode, and Git (.env + .worktrees/).")
        else:
            record("sandboxes", "fail", ".gitignore is missing .env or .worktrees/ exclusions.")
    else:
        record("sandboxes", "fail", "Missing one or more sandbox files (.gitignore, .codex/config.toml, opencode.json, .agents/hooks.json).")

    missing_tools = [rel for rel in EXPECTED_TOOLS if not (root / rel).is_file()]
    if not missing_tools:
        record("tools", "ok", f"All {len(EXPECTED_TOOLS)} zero-token .harness/ and .githooks/ scripts present.")
    else:
        record("tools", "fail", f"Missing script(s): {', '.join(missing_tools)}")

    missing_skills = [
        name
        for name in EXPECTED_SKILLS
        if not (root / ".agents" / "skills" / name / "SKILL.md").is_file()
        or not (root / ".claude" / "skills" / name / "SKILL.md").is_file()
    ]
    if not missing_skills:
        record("skills", "ok", f"All {len(EXPECTED_SKILLS)} role skills synced across .agents/skills/ and .claude/skills/.")
    else:
        record("skills", "fail", f"Missing or unsynced skill(s): {', '.join(missing_skills)}")

    hooks_proc = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"],
        cwd=root,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    hooks_val = hooks_proc.stdout.strip()
    if hooks_proc.returncode == 0 and hooks_val in {".githooks", "./.githooks", str(root / ".githooks")}:
        record("git_hooks", "ok", f"Git hooks active (core.hooksPath = {hooks_val}).")
    else:
        status = "fail" if strict else "warn"
        record("git_hooks", status, "Git hooks not enabled yet; run: git config core.hooksPath .githooks")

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
        icons = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}
        for item in checks:
            print(f"[doctor] {icons[item['status']]} {item['check']:13s} {item['detail']}")
        verdict = "READY" if healthy else "FAILED"
        print(f"[doctor] {verdict} ({sum(c['status'] == 'ok' for c in checks)}/{len(checks)} checks ok)")
    return 0 if healthy else 1


if __name__ == "__main__":
    raise SystemExit(main())
