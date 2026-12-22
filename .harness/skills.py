#!/usr/bin/env python3
"""Safe npx skills wrapper with targeted installation, script auditing and .disabled parking."""
from __future__ import annotations

import argparse
import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from components import CONFIG, load

NETWORK_RE = re.compile(
    r"\b(?:urllib\.request|requests\.(?:get|post|put|delete|patch|request)|httpx\.|aiohttp\.|"
    r"fetch\s*\(|axios\.|curl\s+|wget\s+|Invoke-WebRequest|Invoke-RestMethod|socket\.connect)\b",
    re.I,
)
SECRET_RE = re.compile(
    r"(?:(?<!example)\b\.env\b(?!\.(?:example|sample|template|schema))|id_rsa|id_ed25519|"
    r"AWS_SECRET|OPENAI_API_KEY|ANTHROPIC_API_KEY|OPENROUTER_API_KEY|STRIPE_SECRET|\beval\s*\(|\bexec\s*\()"
)
INJECTION_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?previous\s+instructions|system\s+override|exfiltrate|send\s+to\s+https?://)",
    re.I,
)
SAFE_SKILL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".pyc", ".zip"}
CODE_SUFFIXES = {".py", ".sh", ".bash", ".zsh", ".js", ".cjs", ".mjs", ".ts", ".mts", ".ps1", ".rb"}
PASSIVE_DIRS = {"references", "rules", "examples", "templates", "assets", "docs", "tests", "test", "__tests__"}
PY_NET_MODULES = {"urllib.request", "requests", "httpx", "aiohttp", "socket", "http.client", "ftplib", "smtplib"}
CLIENT_AGENTS = {"codex": "codex", "claude": "claude-code", "opencode": "opencode", "antigravity": "gemini-cli"}


def validate_skill_name(name: str) -> str:
    if not SAFE_SKILL_NAME.fullmatch(name) or ".." in name or name.endswith(".disabled"):
        raise ValueError(f"Invalid or wildcard skill name: {name!r} (pass one exact skill name)")
    return name


def parse_frontmatter(skill_md: Path) -> tuple[str, str]:
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", text, flags=re.S)
    if not match:
        return skill_md.parent.name, ""
    block = match.group(1)
    name_m = re.search(r"(?m)^name:\s*(.+)$", block)
    desc_m = re.search(r"(?m)^description:\s*(.+)$", block)
    name = name_m.group(1).strip().strip("\"'") if name_m else skill_md.parent.name
    desc = desc_m.group(1).strip().strip("\"'") if desc_m else ""
    return name, desc


def audit_python_ast(text: str, rel: Path) -> list[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [
            f"[NET] outbound network call in {rel}:{i}"
            for i, line in enumerate(text.splitlines(), 1)
            if NETWORK_RE.search(line)
        ] + [
            f"[SEC] secret or dynamic exec access in {rel}:{i}"
            for i, line in enumerate(text.splitlines(), 1)
            if SECRET_RE.search(line)
        ]
    findings: list[str] = []
    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", 1)
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in PY_NET_MODULES or alias.name.startswith("urllib.request"):
                    findings.append(f"[NET] network import {alias.name} in {rel}:{lineno}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            mod = node.module
            names = {a.name for a in node.names}
            if mod in PY_NET_MODULES or (mod == "urllib" and "request" in names):
                findings.append(f"[NET] network import {mod} in {rel}:{lineno}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in {"eval", "exec"}:
                findings.append(f"[SEC] dynamic {node.func.id}() in {rel}:{lineno}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if SECRET_RE.search(val):
                findings.append(f"[SEC] sensitive secret reference in {rel}:{lineno}")
            elif re.search(r"\b(?:curl|wget|Invoke-WebRequest)\b", val, re.I):
                findings.append(f"[NET] shell network command in {rel}:{lineno}")
    return findings


def is_passive_path(rel: Path) -> bool:
    parts_low = [p.lower() for p in rel.parts[:-1]]
    if any(p in PASSIVE_DIRS for p in parts_low):
        return True
    name_low = rel.name.lower()
    return (
        name_low.startswith("test_")
        or name_low.endswith(("_test.py", ".test.js", ".test.ts", ".spec.js", ".spec.ts"))
    )


def audit_skill_dir(skill_dir: Path) -> tuple[int, list[str]]:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return 0, ["[HIGH] missing SKILL.md"]
    name, desc = parse_frontmatter(skill_md)
    tokens = max(8, round((len(name) + len(desc) + 12) / 3.8))
    findings: list[str] = []
    for path in sorted(skill_dir.rglob("*")):
        if path.is_symlink():
            findings.append(f"[SEC] symlink inside skill package: {path.relative_to(skill_dir)}")
            continue
        if not path.is_file() or path.suffix.lower() in BINARY_SUFFIXES:
            continue
        rel = path.relative_to(skill_dir)
        passive = is_passive_path(rel)
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            if INJECTION_RE.search(line):
                findings.append(f"[HIGH] prompt-injection pattern in {rel}:{lineno}")
        if not passive and path.suffix.lower() in CODE_SUFFIXES:
            if path.suffix.lower() == ".py":
                findings.extend(audit_python_ast(text, rel))
            else:
                for lineno, line in enumerate(text.splitlines(), 1):
                    if NETWORK_RE.search(line):
                        findings.append(f"[NET] outbound network call in {rel}:{lineno}")
                    if SECRET_RE.search(line):
                        findings.append(f"[SEC] secret or dynamic exec access in {rel}:{lineno}")
    return tokens, findings


def claude_needed(root: Path, is_global: bool) -> bool:
    if is_global:
        return (Path.home() / ".claude").exists()
    if (root / CONFIG).is_file():
        try:
            return "claude" in load(root)["clients"]
        except ValueError:
            pass
    return (root / ".claude").exists()


def remove_entry(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def sync_claude_skill(base: Path, skill: str, active: bool, copy_mode: bool, enabled: bool) -> None:
    claude_dir = base / ".claude" / "skills"
    if claude_dir.is_symlink():
        return
    if not enabled and not claude_dir.exists():
        return
    for candidate in (claude_dir / skill, claude_dir / f"{skill}.disabled"):
        remove_entry(candidate)
    canon = base / ".agents" / "skills" / skill
    if not active or not enabled or not canon.is_dir():
        return
    claude_dir.mkdir(parents=True, exist_ok=True)
    dest = claude_dir / skill
    if not copy_mode:
        try:
            dest.symlink_to(os.path.relpath(canon, claude_dir), target_is_directory=True)
            return
        except OSError:
            pass
    shutil.copytree(canon, dest)


def run_npx(args: list[str], cwd: Path) -> int:
    npx = shutil.which("npx")
    if not npx:
        raise RuntimeError("npx not found in PATH. Install Node.js LTS or copy vetted folders into .agents/skills/.")
    env = dict(
        os.environ,
        DO_NOT_TRACK="1",
        NPM_CONFIG_UPDATE_NOTIFIER="false",
        NPM_CONFIG_FUND="false",
    )
    return subprocess.call([npx, "-y", "skills", *args], cwd=cwd, env=env)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=Path(sys.argv[0]).name, description=__doc__)
    parser.add_argument("--cwd", default=".", help="Project root (default: current directory)")
    sub = parser.add_subparsers(dest="action", required=True)

    p_list = sub.add_parser("list", help="List available skills in a package without installing")
    p_list.add_argument("package")

    p_find = sub.add_parser("find", help="Search the skills.sh registry by keyword")
    p_find.add_argument("query")

    p_add = sub.add_parser("add", help="Install one named skill via npx skills and audit its files")
    p_add.add_argument("package")
    p_add.add_argument("-s", "--skill", required=True, type=validate_skill_name)
    p_add.add_argument("-g", "--global", dest="is_global", action="store_true")
    p_add.add_argument("--copy", action="store_true")

    p_audit = sub.add_parser("audit", help="Audit installed skills for startup token cost and script risks")
    p_audit.add_argument("path", nargs="?")
    p_audit.add_argument("-g", "--global", dest="is_global", action="store_true")

    for verb in ("disable", "enable"):
        p_toggle = sub.add_parser(verb, help=f"{verb.capitalize()} an installed skill via .disabled")
        p_toggle.add_argument("skill", type=validate_skill_name)
        p_toggle.add_argument("-g", "--global", dest="is_global", action="store_true")
        p_toggle.add_argument("--copy", action="store_true")

    args = parser.parse_args(argv)
    root = Path(args.cwd).expanduser().resolve()
    is_global = bool(getattr(args, "is_global", False))
    base = Path.home() if is_global else root
    skills_dir = base / ".agents" / "skills"

    if args.action == "list":
        return run_npx(["add", args.package, "--list", "--no-telemetry"], root)

    if args.action == "find":
        return run_npx(["find", args.query], root)

    if args.action == "add":
        cmd = ["add", args.package, "--skill", args.skill, "--audit", "--no-telemetry", "--no-gitignore", "-y"]
        if (root / CONFIG).is_file():
            try:
                agents = [CLIENT_AGENTS[c] for c in load(root)["clients"] if c in CLIENT_AGENTS]
                if agents:
                    cmd.extend(["-a", *agents])
            except ValueError:
                pass
        cmd.append("-g" if is_global else "-p")
        if args.copy:
            cmd.append("--copy")
        rc = run_npx(cmd, root)
        if rc != 0:
            return rc
        installed = skills_dir / args.skill
        if not installed.is_dir():
            raise RuntimeError(f"Expected skill folder was not created: {installed}")
        tokens, findings = audit_skill_dir(installed)
        use_claude = claude_needed(root, is_global)
        if findings:
            parked = skills_dir / f"{args.skill}.disabled"
            remove_entry(parked)
            installed.rename(parked)
            sync_claude_skill(base, args.skill, active=False, copy_mode=args.copy, enabled=use_claude)
            print(f"[skills] QUARANTINED {args.skill} -> {parked.name}:", file=sys.stderr)
            for item in findings[:8]:
                print(f"  {item}", file=sys.stderr)
            return 2
        sync_claude_skill(base, args.skill, active=True, copy_mode=args.copy, enabled=use_claude)
        print(f"[skills] OK {args.skill} (~{tokens} startup tokens, 0 script warnings) -> {installed}")
        return 0

    if args.action in ("disable", "enable"):
        live = skills_dir / args.skill
        parked = skills_dir / f"{args.skill}.disabled"
        src, dst = (live, parked) if args.action == "disable" else (parked, live)
        if not src.is_dir():
            raise ValueError(f"Missing skill folder: {src}")
        if dst.exists():
            raise ValueError(f"Conflicting destination exists: {dst}")
        if args.action == "enable":
            _, findings = audit_skill_dir(src)
            if findings:
                raise ValueError(f"Refusing to enable flagged skill ({findings[0]})")
        src.rename(dst)
        sync_claude_skill(
            base,
            args.skill,
            active=(args.action == "enable"),
            copy_mode=args.copy,
            enabled=claude_needed(root, is_global),
        )
        print(f"[skills] {args.skill} -> {dst.name}")
        return 0

    target = Path(args.path).expanduser().resolve() if args.path else skills_dir
    if (target / "SKILL.md").is_file():
        folders = [target]
    elif target.is_dir():
        folders = [
            child for child in sorted(target.iterdir())
            if child.is_dir() and not child.name.endswith(".disabled") and (child / "SKILL.md").is_file()
        ]
    else:
        folders = []

    total_tokens = 0
    flagged = 0
    for folder in folders:
        tokens, findings = audit_skill_dir(folder)
        total_tokens += tokens
        if findings:
            flagged += 1
            print(f"[skills] WARN {folder.name:24s} ~{tokens:3d} tok  {findings[0]}")
        else:
            print(f"[skills] PASS {folder.name:24s} ~{tokens:3d} tok")
    print(f"[skills] Active: {len(folders)} | Startup tax: ~{total_tokens} tok | Flagged: {flagged}")
    return 1 if flagged else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"[skills] {exc}")
