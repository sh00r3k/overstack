#!/usr/bin/env python3
"""Cross-platform independent Read-Only AI code review runner (Layer 4).

Collects acceptance criteria and `git diff <base>...HEAD`, routes the audit to
a DIFFERENT installed coding agent (Codex in `--sandbox read-only`, Antigravity,
or OpenCode in `--agent plan`) strictly in Read-Only mode, and enforces a
deterministic verdict (`VERDICT: APPROVE` or `VERDICT: REQUEST_CHANGES` with
exact `file:line` citations).

Supports `--dry-run` for offline verification of prompt assembly and routing
without invoking external CLIs or paid LLM APIs.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

VALID_AGENTS = ("codex", "antigravity", "opencode")
VERDICTS = {"VERDICT: APPROVE", "VERDICT: REQUEST_CHANGES"}


def run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def fingerprint(repo_root: Path) -> bytes:
    digest = hashlib.sha256()

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=repo_root, stderr=subprocess.PIPE)

    for data in (
        git("status", "--porcelain=v1", "-z"),
        git("diff", "--binary"),
        git("diff", "--cached", "--binary"),
    ):
        digest.update(hashlib.sha256(data).digest())
    for name in git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if not name:
            continue
        path = repo_root / os.fsdecode(name)
        digest.update(name + b"\0")
        content = hashlib.sha256()
        if path.is_symlink():
            content.update(b"link\0" + os.fsencode(os.readlink(path)))
        elif path.is_file():
            with path.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    content.update(chunk)
        else:
            raise OSError("Cannot fingerprint a non-regular untracked file")
        digest.update(content.digest())
    return digest.digest()


def detect_author() -> str:
    if os.environ.get("CODEX_SANDBOX") or os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if os.environ.get("ANTIGRAVITY_CLI") or os.environ.get("GEMINI_CLI"):
        return "antigravity"
    if os.environ.get("OPENCODE") or os.environ.get("OPENCODE_SESSION"):
        return "opencode"
    return "codex"


def resolve_reviewer_command(agent: str) -> tuple[list[str], bool]:
    if agent == "codex":
        cmd = ["codex", "exec", "--sandbox", "read-only", "--ephemeral", "-"]
    elif agent == "antigravity":
        if not shutil.which("agy") and shutil.which("gemini"):
            cmd = ["gemini", "--approval-mode", "plan", "-p"]
        else:
            cmd = ["agy", "--mode", "plan", "--sandbox", "--disable-slash-commands", "-p"]
    elif agent == "opencode":
        cmd = ["opencode", "run", "--agent", "plan", "--archived"]
    else:
        raise ValueError(f"Unsupported agent: {agent}")
    binary = shutil.which(cmd[0])
    if binary:
        cmd[0] = binary
    return cmd, binary is not None


def select_reviewer(author: str, requested: str, dry_run: bool) -> tuple[str, list[str], bool]:
    if requested != "auto":
        if requested == author:
            raise ValueError(
                f"Independent review requires a DIFFERENT agent than author '{author}' (got --reviewer {requested})."
            )
        cmd, installed = resolve_reviewer_command(requested)
        if not installed and not dry_run:
            raise RuntimeError(f"Requested reviewer CLI '{requested}' is not installed in PATH.")
        return requested, cmd, installed

    candidates = [agent for agent in VALID_AGENTS if agent != author]
    for candidate in candidates:
        cmd, installed = resolve_reviewer_command(candidate)
        if installed:
            return candidate, cmd, True

    if dry_run:
        fallback = candidates[0]
        cmd, _ = resolve_reviewer_command(fallback)
        return fallback, cmd, False

    raise RuntimeError(
        f"No second coding agent CLI found in PATH (author={author}; checked {', '.join(candidates)})."
    )


def resolve_base_ref(cwd: Path, requested_base: str) -> str:
    if requested_base != "auto":
        return requested_base

    head_res = run_git(["rev-parse", "HEAD"], cwd)
    head_sha = head_res.stdout.strip() if head_res.returncode == 0 else ""

    for ref in ("origin/main", "origin/master", "main", "master"):
        ref_res = run_git(["rev-parse", "--verify", ref], cwd)
        if ref_res.returncode == 0 and ref_res.stdout.strip() != head_sha:
            return ref

    parent_res = run_git(["rev-parse", "--verify", "HEAD~1"], cwd)
    if parent_res.returncode == 0:
        return "HEAD~1"
    return "HEAD"


def load_criteria(cwd: Path, inline: str, criteria_file: str) -> str:
    parts: list[str] = []
    if inline.strip():
        parts.append(inline.strip())
    if criteria_file.strip():
        c_path = Path(criteria_file)
        if not c_path.is_absolute():
            c_path = cwd / c_path
        parts.append(c_path.read_text(encoding="utf-8").strip())
    if parts:
        return "\n\n".join(parts)

    cp_res = run_git(["rev-parse", "--git-path", "agent-checkpoint.md"], cwd)
    if cp_res.returncode == 0 and cp_res.stdout.strip():
        cp_path = Path(cp_res.stdout.strip())
        if not cp_path.is_absolute():
            cp_path = cwd / cp_path
        if cp_path.exists():
            return cp_path.read_text(encoding="utf-8").strip()

    return "Verify correctness, edge cases, security boundaries (.env / secrets), and test integrity across all changed lines."


def collect_diff(cwd: Path, base_ref: str, max_chars: int) -> tuple[str, str, str]:
    range_spec = f"{base_ref}...HEAD"
    stat = run_git(["diff", "--stat", "--no-color", range_spec], cwd).stdout.strip()
    diff = run_git(["diff", "--no-color", range_spec], cwd).stdout

    if not diff.strip():
        wt_stat = run_git(["diff", "--stat", "--no-color", "HEAD"], cwd).stdout.strip()
        wt_diff = run_git(["diff", "--no-color", "HEAD"], cwd).stdout
        if wt_diff.strip():
            range_spec = "HEAD (working-tree)"
            stat = wt_stat
            diff = wt_diff

    if len(diff) > max_chars:
        omitted = len(diff) - max_chars
        diff = diff[:max_chars] + f"\n... [diff truncated by {omitted} chars; inspect files directly in read-only mode] ...\n"
    return range_spec, stat, diff


def build_prompt(author: str, reviewer: str, range_spec: str, stat: str, criteria: str, diff: str) -> str:
    return (
        f"You are an independent Read-Only code reviewer ({reviewer}) auditing changes authored by {author}.\n"
        "STRICT RULES:\n"
        "1. Operate strictly in READ-ONLY mode. Do NOT edit, create, delete, or stage any files.\n"
        "2. Check every changed hunk against the Acceptance Criteria, edge cases, security boundaries (.env/secrets), and test integrity.\n"
        "3. Report concrete defects only. Cite exact `file:line` locations and explain the failure mode.\n"
        "4. End your response with EXACTLY one verdict line:\n"
        "   VERDICT: APPROVE\n"
        "   or\n"
        "   VERDICT: REQUEST_CHANGES\n\n"
        f"## Acceptance Criteria\n{criteria}\n\n"
        f"## Diff Summary ({range_spec})\n{stat or '(no stat output)'}\n\n"
        f"## Git Diff ({range_spec})\n```diff\n{diff.strip() or '(empty diff)'}\n```\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=Path(sys.argv[0]).name,
        description="Run an independent Read-Only AI code review using a second installed coding agent.",
    )
    parser.add_argument("--cwd", default=".", help="Git repository path (default: current directory).")
    parser.add_argument("--base", default="auto", help="Base Git revision for `git diff <base>...HEAD` (default: auto).")
    parser.add_argument("--author", choices=("auto", *VALID_AGENTS), default="auto", help="Authoring agent to exclude.")
    parser.add_argument("--reviewer", choices=("auto", *VALID_AGENTS), default="auto", help="Target reviewer agent.")
    parser.add_argument("--criteria", default="", help="Inline acceptance criteria text.")
    parser.add_argument("--criteria-file", default="", help="Path to Markdown/text file with acceptance criteria.")
    parser.add_argument("--max-diff-chars", type=int, default=48000, help="Maximum diff characters embedded in prompt.")
    parser.add_argument("--timeout", type=int, default=180, help="Reviewer subprocess timeout in seconds.")
    parser.add_argument("--dry-run", action="store_true", help="Assemble prompt and route offline without calling external APIs.")
    args = parser.parse_args(argv)

    cwd = Path(args.cwd).expanduser().resolve()
    check_repo = run_git(["rev-parse", "--show-toplevel"], cwd)
    if check_repo.returncode != 0:
        print(f"[cross-review] Error: not a Git repository: {cwd}", file=sys.stderr)
        return 2

    repo_root = Path(check_repo.stdout.removesuffix("\n")).resolve()
    author = detect_author() if args.author == "auto" else args.author
    try:
        reviewer, cmd, installed = select_reviewer(author, args.reviewer, dry_run=args.dry_run)
        criteria = load_criteria(cwd, args.criteria, args.criteria_file)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"[cross-review] Error: {exc}", file=sys.stderr)
        return 2

    base_ref = resolve_base_ref(cwd, args.base)
    range_spec, stat, diff = collect_diff(cwd, base_ref, max_chars=max(2000, args.max_diff_chars))
    prompt = build_prompt(author, reviewer, range_spec, stat, criteria, diff)

    via_stdin = reviewer == "codex"
    if args.dry_run:
        availability = "installed" if installed else "simulated-offline"
        print("[cross-review] mode=dry-run")
        print(f"[cross-review] route: author={author} -> reviewer={reviewer} (read-only, {availability})")
        preview = [Path(cmd[0]).name, *cmd[1:]]
        if not via_stdin:
            preview.append("<prompt>")
        print(f"[cross-review] command: {' '.join(preview)}")
        print(f"[cross-review] diff_range: {range_spec} ({len(diff)} chars)")
        print("--- BEGIN REVIEW PROMPT ---")
        print(prompt, end="" if prompt.endswith("\n") else "\n")
        print("--- END REVIEW PROMPT ---")
        return 0

    if not diff.strip():
        print(f"[cross-review] Error: empty diff for range {range_spec}; nothing to review.", file=sys.stderr)
        return 2

    try:
        before = fingerprint(repo_root)
    except (OSError, subprocess.CalledProcessError):
        print("[cross-review] Cannot verify initial repository state.", file=sys.stderr)
        return 2

    proc = None
    try:
        proc = subprocess.run(
            cmd if via_stdin else [*cmd, prompt],
            cwd=cwd,
            input=prompt if via_stdin else None,
            stdin=None if via_stdin else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1, args.timeout),
            check=False,
        )
    except OSError as exc:
        print(f"[cross-review] Error: cannot launch reviewer: {exc}", file=sys.stderr)
    except subprocess.TimeoutExpired:
        print(f"[cross-review] Error: reviewer '{reviewer}' timed out after {args.timeout}s.", file=sys.stderr)

    try:
        unchanged = fingerprint(repo_root) == before
    except (OSError, subprocess.CalledProcessError):
        unchanged = False
    if not unchanged:
        print("[cross-review] READ_ONLY_VIOLATION: working tree or index changed or became unreadable!", file=sys.stderr)
        print("VERDICT: REQUEST_CHANGES")
        return 1
    if proc is None:
        print("VERDICT: REQUEST_CHANGES")
        return 2

    # Codex may echo the prompt (including both example verdicts) on stderr.
    if proc.stderr:
        print(proc.stderr, file=sys.stderr, end="")
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    verdicts = {line.strip() for line in lines if line.lstrip().startswith("VERDICT:")}
    if proc.returncode or not lines or lines[-1] not in VERDICTS or verdicts != {lines[-1]}:
        print(proc.stdout, file=sys.stderr, end="")
        print("[cross-review] Reviewer failed or did not provide an unambiguous final verdict.", file=sys.stderr)
        print("VERDICT: REQUEST_CHANGES")
        return 1
    print(proc.stdout.rstrip())
    return 0 if lines[-1] == "VERDICT: APPROVE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
