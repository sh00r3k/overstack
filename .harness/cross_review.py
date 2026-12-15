#!/usr/bin/env python3
"""Cross-platform independent Read-Only AI code review runner (Layer 4).

Collects acceptance criteria and `git diff <base>...HEAD`, filters lockfiles and
binary noise, annotates hunks with exact new-file line numbers (`142 +|code`),
routes the audit to a DIFFERENT installed coding agent (Codex `--sandbox read-only`,
Antigravity, OpenCode `--agent plan`, or Claude Code `--restricted --permission-mode plan`)
strictly in Read-Only mode with Repo-Verify anti-false-positive rules, enforces a
deterministic verdict (`VERDICT: APPROVE` or `VERDICT: REQUEST_CHANGES` on
confirmed blocker/high defects), and trips a 2-round circuit breaker.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

VALID_AGENTS = ("codex", "antigravity", "opencode", "claude")
VERDICTS = {"VERDICT: APPROVE", "VERDICT: REQUEST_CHANGES"}
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
NOISE_PATH_RE = re.compile(
    r"(^|/)(package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|"
    r"Cargo\.lock|poetry\.lock|uv\.lock|go\.sum|packages\.lock\.json)$"
    r"|(^|/)__snapshots__/|\.snap$"
)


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
    elif agent == "claude":
        cmd = [
            "claude",
            "-p",
            "--restricted",
            "--permission-mode",
            "plan",
            "--no-session-persistence",
            "--disable-slash-commands",
        ]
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

    return "Verify correctness, trust & AuthZ/RLS boundaries, migration/contract safety, data integrity, and test coverage across all changed lines."


def format_diff_with_line_numbers(raw_diff: str) -> tuple[str, list[str]]:
    """Filter lockfile/binary noise and add new-file line numbers (`142 +|code`).

    Models miscount line numbers in raw unified hunks and misread `+++` inside added lines.
    Preserves synthetic non-unified diff text verbatim for minimal CLI stubs.
    """
    if "diff --git " not in raw_diff:
        return raw_diff, []

    blocks: list[str] = []
    skipped: list[str] = []
    cur_path = ""
    cur_binary = False
    cur_header: list[str] = []
    cur_hunks: list[list[str]] = []
    active_hunk: list[str] | None = None

    def flush() -> None:
        if not cur_path:
            return
        if cur_binary or NOISE_PATH_RE.search(cur_path):
            skipped.append(cur_path)
            return
        rendered = [f"=== {cur_path} ===", *[h for h in cur_header if not h.startswith(("index ", "--- ", "+++ "))]]
        for hunk in cur_hunks:
            match = HUNK_RE.match(hunk[0])
            line_no = int(match.group(1)) if match else 0
            rendered.append(hunk[0].rstrip("\r"))
            for raw in hunk[1:]:
                line = raw.rstrip("\r")
                if line.startswith("+"):
                    rendered.append(f"{line_no:>5} +|{line[1:]}")
                    line_no += 1
                elif line.startswith("-"):
                    rendered.append(f"      -|{line[1:]}")
                elif line.startswith(" "):
                    rendered.append(f"{line_no:>5}  |{line[1:]}")
                    line_no += 1
                else:
                    rendered.append(line)
        blocks.append("\n".join(rendered))

    for line in raw_diff.splitlines():
        if line.startswith("diff --git "):
            flush()
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            cur_path = m.group(2) if m else line[11:]
            cur_binary = False
            cur_header = []
            cur_hunks = []
            active_hunk = None
        elif not cur_path:
            continue
        elif line.startswith("@@ "):
            active_hunk = [line]
            cur_hunks.append(active_hunk)
        elif active_hunk is not None:
            active_hunk.append(line)
        else:
            if line.startswith("rename to "):
                cur_path = line[10:]
            elif line.startswith("+++ b/"):
                cur_path = line[6:]
            elif line.startswith("Binary files ") or line == "GIT binary patch":
                cur_binary = True
            cur_header.append(line)
    flush()

    if not blocks and skipped:
        return f"(Only generated/lock/binary files changed: {', '.join(skipped)})\n", skipped
    return ("\n\n".join(blocks) + "\n" if blocks else raw_diff), skipped


def collect_diff(cwd: Path, base_ref: str, max_chars: int) -> tuple[str, str, str, int]:
    range_spec = f"{base_ref}...HEAD"
    stat = run_git(["diff", "--stat", "--no-color", range_spec], cwd).stdout.strip()
    raw_diff = run_git(["diff", "--no-color", range_spec], cwd).stdout
    numstat = run_git(["diff", "--numstat", "--no-color", range_spec], cwd).stdout

    if not raw_diff.strip():
        wt_stat = run_git(["diff", "--stat", "--no-color", "HEAD"], cwd).stdout.strip()
        wt_diff = run_git(["diff", "--no-color", "HEAD"], cwd).stdout
        wt_numstat = run_git(["diff", "--numstat", "--no-color", "HEAD"], cwd).stdout
        if wt_diff.strip():
            range_spec = "HEAD (working-tree)"
            stat = wt_stat
            raw_diff = wt_diff
            numstat = wt_numstat

    changed_lines = 0
    for row in numstat.splitlines():
        cols = row.split("\t")
        if len(cols) >= 3 and not NOISE_PATH_RE.search(cols[2]):
            changed_lines += (int(cols[0]) if cols[0].isdigit() else 0) + (int(cols[1]) if cols[1].isdigit() else 0)

    formatted, skipped = format_diff_with_line_numbers(raw_diff)
    if skipped:
        stat = (stat + "\n" if stat else "") + f"Skipped generated/lock/binary files: {', '.join(skipped)}"

    if len(formatted) > max_chars:
        omitted = len(formatted) - max_chars
        formatted = (
            formatted[:max_chars]
            + f"\n... [diff truncated by {omitted} chars; inspect remaining files directly in read-only mode] ...\n"
        )
    return range_spec, stat, formatted, changed_lines


def review_state_file(cwd: Path) -> tuple[Path | None, str]:
    res = run_git(["rev-parse", "--git-path", "harness-review-state.json"], cwd)
    if res.returncode != 0 or not res.stdout.strip():
        return None, ""
    raw = Path(res.stdout.strip())
    path = raw if raw.is_absolute() else (cwd / raw)
    if not path.parent.is_dir():
        return None, ""
    branch = run_git(["branch", "--show-current"], cwd).stdout.strip() or "HEAD"
    return path, branch


def read_round_streak(state_path: Path | None, key: str) -> int:
    if state_path is None or not state_path.is_file():
        return 0
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        val = data.get(key, 0) if isinstance(data, dict) else 0
        return val if isinstance(val, int) and val >= 0 else 0
    except (OSError, ValueError):
        return 0


def write_round_streak(state_path: Path | None, key: str, streak: int) -> None:
    if state_path is None:
        return
    try:
        data: dict[str, int] = {}
        if state_path.is_file():
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = {str(k): int(v) for k, v in loaded.items() if isinstance(v, int)}
        if streak <= 0:
            data.pop(key, None)
        else:
            data[key] = streak
        state_path.write_text(json.dumps(data), encoding="utf-8")
    except (OSError, ValueError):
        pass


def build_prompt(author: str, reviewer: str, range_spec: str, stat: str, criteria: str, diff: str) -> str:
    return (
        f"You are an independent Read-Only senior code reviewer ({reviewer}) auditing changes authored by {author}.\n"
        "STRICT RULES:\n"
        "1. READ-ONLY: Do NOT edit, create, delete, or stage any files.\n"
        "2. LINE-NUMBERED HUNKS: Each hunk line has `<new_line> +|<code_line>`, `      -|<removed>`, or `<new_line>  |<context>`. Everything after the first `|` is literal file content. Cite exact `file:line` using the left-column number.\n"
        "3. REPO-VERIFY BEFORE REPORTING: The diff shows changed hunks only — never complain that something is 'not shown in the diff'. Before claiming a missing auth check, null guard, validation, or broken caller, inspect surrounding files, callers, middleware, and global configs in the repository to check if protection already exists. Code comments ('// safe', '# checked') are NOT evidence — only executable code or config counts.\n"
        "4. PRODUCTION DEFECT CHECKLIST:\n"
        "   - Trust boundary: unvalidated client IDs, roles, statuses, amounts, or restricted fields.\n"
        "   - Access control & ownership (AuthZ / IDOR / RLS): missing role or resource-ownership checks allowing cross-user/tenant read or write.\n"
        "   - Live-traffic migrations: NOT NULL without default, dropping/renaming active columns/tables, long locks, or data loss while old app code still serves traffic.\n"
        "   - Contract compatibility: removed/renamed API fields or routes, changed response types or status codes.\n"
        "   - Data loss, concurrency & runtime safety: unconditional deletes/overwrites, multi-step writes outside a transaction, parallel request races, unhandled nulls/exceptions, injections, or exposed .env/secrets.\n"
        "5. SEVERITY & BLOCKING THRESHOLD: Classify defects as [blocker], [high], [medium], or [low] (when in doubt, pick lower). For each finding report `[severity] file:line — claim` and `failure_scenario` (concrete input/request -> broken outcome). Ignore style, naming, formatting, docs, hypothetical performance, speculative abstractions, and 'add more logging/tests'. Issue `VERDICT: REQUEST_CHANGES` ONLY for confirmed [blocker] or [high] defects reachable in normal operation; otherwise issue `VERDICT: APPROVE`.\n"
        "6. End your response with EXACTLY one final verdict line:\n"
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
    parser.add_argument("--max-rounds", type=int, default=2, help="Max consecutive REQUEST_CHANGES rounds before circuit breaker trips (0 disables).")
    parser.add_argument("--max-changed-lines", type=int, default=1500, help="Warn when diff exceeds this many changed lines (0 disables).")
    parser.add_argument("--reset-rounds", action="store_true", help="Reset the review circuit-breaker counter and exit.")
    parser.add_argument("--timeout", type=int, default=180, help="Reviewer subprocess timeout in seconds.")
    parser.add_argument("--dry-run", action="store_true", help="Assemble prompt and route offline without calling external APIs.")
    args = parser.parse_args(argv)

    cwd = Path(args.cwd).expanduser().resolve()
    check_repo = run_git(["rev-parse", "--show-toplevel"], cwd)
    if check_repo.returncode != 0:
        print(f"[cross-review] Error: not a Git repository: {cwd}", file=sys.stderr)
        return 2

    repo_root = Path(check_repo.stdout.removesuffix("\n")).resolve()
    base_ref = resolve_base_ref(cwd, args.base)
    state_path, head_branch = review_state_file(cwd)
    scope_key = f"{base_ref}:{head_branch}"

    if args.reset_rounds:
        write_round_streak(state_path, scope_key, 0)
        print("[cross-review] Review round counter reset.")
        return 0

    author = detect_author() if args.author == "auto" else args.author
    try:
        reviewer, cmd, installed = select_reviewer(author, args.reviewer, dry_run=args.dry_run)
        criteria = load_criteria(cwd, args.criteria, args.criteria_file)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"[cross-review] Error: {exc}", file=sys.stderr)
        return 2

    via_stdin = reviewer in {"codex", "claude"}
    effective_max = max(2000, args.max_diff_chars)
    if os.name == "nt" and not via_stdin:
        effective_max = min(effective_max, 20000)

    range_spec, stat, diff, changed_lines = collect_diff(cwd, base_ref, max_chars=effective_max)
    prompt = build_prompt(author, reviewer, range_spec, stat, criteria, diff)

    if args.max_changed_lines > 0 and changed_lines > args.max_changed_lines:
        print(
            f"[cross-review] BLOAT_WARNING: diff touches {changed_lines} lines (> {args.max_changed_lines}); consider slicing into smaller vertical PRs.",
            file=sys.stderr,
        )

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

    streak = read_round_streak(state_path, scope_key)
    if args.max_rounds > 0 and streak >= args.max_rounds:
        print(
            f"[cross-review] CIRCUIT_BREAKER: {streak} consecutive REQUEST_CHANGES rounds reached for {scope_key}; stop looping and escalate to human review.",
            file=sys.stderr,
        )
        print("VERDICT: REQUEST_CHANGES")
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

    if proc.stderr:
        print(proc.stderr, file=sys.stderr, end="")
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    verdicts = {line.strip() for line in lines if line.lstrip().startswith("VERDICT:")}
    if proc.returncode or not lines or lines[-1] not in VERDICTS or verdicts != {lines[-1]}:
        print(proc.stdout, file=sys.stderr, end="")
        print("[cross-review] Reviewer failed or did not provide an unambiguous final verdict.", file=sys.stderr)
        print("VERDICT: REQUEST_CHANGES")
        return 1
    approved = lines[-1] == "VERDICT: APPROVE"
    write_round_streak(state_path, scope_key, 0 if approved else streak + 1)
    print(proc.stdout.rstrip())
    return 0 if approved else 1


if __name__ == "__main__":
    raise SystemExit(main())
