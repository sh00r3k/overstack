#!/usr/bin/env python3
"""PreToolUse guard for Codex, Antigravity, Claude Code and direct --command / --path checks."""
from __future__ import annotations

import argparse
from itertools import chain
import json
import os
from pathlib import Path
import re
import shlex
import sys

SAFE_ENV_NAMES = {".env.example", ".env.sample", ".env.template", ".env.schema"}
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Delete File|Update File|Move to):\s*(.+)$", re.M)
POSIX_SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
PWSH_SHELLS = {"powershell", "pwsh"}
EMBEDDED_ENV = re.compile(r"(?:^|[\s'\"/\\=(,:])(\.env(?:\.[A-Za-z0-9_.-]+)?)(?=$|[\s'\"/\\),;:])", re.I)


def protected(path: str) -> bool:
    name = Path(path.replace("\\", "/")).name.lower()
    return (name == ".env" or name.startswith(".env.")) and name not in SAFE_ENV_NAMES


def check_path(path: str, root: Path, write: bool = True) -> str | None:
    resolved = Path(os.path.realpath(root / path))
    if protected(path) or protected(str(resolved)):
        return "Blocked access to a protected .env file."
    if write and not resolved.is_relative_to(root):
        return "Blocked write outside the workspace root."
    return None


def flags(args: list[str]) -> set[str]:
    result = set()
    for arg in args:
        if arg == "--":
            break
        if arg.startswith("--"):
            result.add(arg.split("=", 1)[0])
        elif arg.startswith("-"):
            result.update(arg[1:])
    return result


def git_subcommand(args: list[str]) -> tuple[str, list[str]]:
    while args and args[0].startswith("-"):
        args = args[2:] if args[0] in {"-C", "-c", "--git-dir", "--work-tree", "--namespace"} else args[1:]
    return (args[0], args[1:]) if args else ("", [])


def check_git(args: list[str]) -> str | None:
    action, rest = git_subcommand(args)
    if not action:
        return None
    opts = flags(rest)
    if action == "reset" and "--hard" in opts:
        return "git reset --hard"
    if action == "clean" and opts & {"f", "--force"} and not opts & {"n", "--dry-run"}:
        return "git clean with force"
    if action == "push":
        if (
            opts & {"f", "--force", "--mirror", "--force-with-lease"}
            or any(ref.startswith("+") for ref in rest)
        ):
            return "forced git push"
        if not (opts & {"n", "--dry-run"}):
            return "git push without explicit user execution"
    if action in {"checkout", "restore"} and any(path in {".", "./"} for path in rest):
        return f"git {action} ."
    return None


def executable(words: list[str]) -> tuple[str, list[str]]:
    for i, word in enumerate(words):
        name = os.path.basename(word.replace("\\", "/"))
        if name not in {"sudo", "env", "command", "exec", "nohup"} and not (
            word.startswith("-") or re.match(r"\w+=", word)
        ):
            return name, words[i + 1:]
    return "", []


def check_skills_cli(args: list[str]) -> str | None:
    opts = flags(args)
    if "--bypass-audit" in opts:
        return "npx skills --bypass-audit"
    if "--all" in opts:
        return "blind npx skills --all (inspect with --list, then install one named --skill)"
    for i, arg in enumerate(args):
        val = None
        if arg in {"-s", "--skill"} and i + 1 < len(args):
            val = args[i + 1]
        elif arg.startswith("--skill="):
            val = arg.split("=", 1)[1]
        if val is not None and any(ch in val for ch in "*?["):
            return "wildcard npx skills --skill (install one named skill at a time)"
    sub = next((a for a in args if not a.startswith("-")), "")
    if sub in {"add", "a", "install", "i"} and (opts & {"y", "--yes"}) and not (opts & {"l", "--list", "s", "--skill"}):
        return "unscoped npx skills add -y without --skill (inspect with --list first)"
    return None


def check_invocation(name: str, args: list[str], remote_pipe: bool, root: Path) -> str | None:
    low = name.lower().removesuffix(".exe").removesuffix(".cmd")
    opts = flags(args)
    if low == "skills":
        if reason := check_skills_cli(args):
            return reason
    if low in {"npx", "pnpx", "bunx"}:
        rest = list(args)
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in {"-p", "--package", "-c", "--call"} else rest[1:]
        if rest and os.path.basename(rest[0]).split("@", 1)[0].lower() == "skills":
            if reason := check_skills_cli(rest[1:]):
                return reason
    if low == "rm" and opts & {"r", "R", "--recursive"}:
        return "recursive rm"
    if low in {"remove-item", "ri", "del", "erase"} and any(
        a.lower() in {"-r", "/s"} or a.lower().startswith("-rec") for a in args
    ):
        return "recursive Remove-Item"
    if low in {"rmdir", "rd"} and any(
        a.lower() in {"/s", "-r"} or a.lower().startswith("-rec") for a in args
    ):
        return "recursive rmdir"
    if low == "git":
        if reason := check_git(args):
            return reason
    if low == "chmod" and opts & {"R", "--recursive"} and {"777", "0777"}.intersection(args):
        return "recursive chmod 777"
    if low in {"tee", "touch", "mkdir", "cp", "mv"}:
        destinations = args[-1:] if low in {"cp", "mv"} else args
        for path in destinations:
            if not path.startswith("-") and path != "/dev/null":
                if reason := check_path(path, root):
                    return reason
    if low in POSIX_SHELLS:
        if remote_pipe:
            return "piping a remote script into a shell"
        for i, arg in enumerate(args[:-1]):
            if re.fullmatch(r"-\w*c\w*", arg):
                return inspect_command(args[i + 1], root)
    if low in PWSH_SHELLS:
        if remote_pipe or any(a.lower().startswith("-enc") for a in args):
            return "piped or encoded PowerShell execution"
        for i, arg in enumerate(args[:-1]):
            if arg.lower() in {"-c", "-command"}:
                if reason := inspect_command(args[i + 1], root):
                    return reason
    if low == "cmd":
        for i, arg in enumerate(args[:-1]):
            if arg.lower() in {"/c", "/k"}:
                if reason := inspect_command(args[i + 1], root):
                    return reason
    is_git_commit = low == "git" and git_subcommand(args)[0] == "commit"
    if low not in {"echo", "printf"} and not is_git_commit:
        for arg in args:
            for match in EMBEDDED_ENV.finditer(arg):
                if protected(match.group(1)):
                    return "Blocked inline access to a protected .env file."
    if low not in {"echo", "printf"} and re.search(r"\bDROP\s+(DATABASE|TABLE)\b", " ".join([name, *args]), re.I):
        return "destructive SQL DROP"
    return None


def inspect_command(command: str, root: Path) -> str | None:
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lexer.commenters = ""
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    words = []
    remote_pipe = False
    redirect = False
    for token in chain(lexer, [";"]):
        if re.fullmatch(r"[();\n|&]+", token):
            name, args = executable(words)
            if reason := check_invocation(name, args, remote_pipe, root):
                return reason
            remote_pipe = name.lower().removesuffix(".exe") in {"curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod"} and token.strip() in {"|", "|&"}
            words = []
            redirect = False
        elif token in {">", ">>", ">|", "&>", "&>>"}:
            redirect = True
        else:
            path = token.split("=", 1)[-1]
            if protected(path) or protected(os.path.realpath(root / path)):
                return "Blocked shell access to a protected .env file."
            if redirect:
                redirect = False
                if token != "/dev/null" and (reason := check_path(token, root)):
                    return reason
            else:
                words.append(token)
    return None


def evaluate(payload: dict, commands: list[str], paths: list[str]) -> str | None:
    root = Path(os.path.realpath(payload.get("cwd") or Path.cwd()))
    call = payload.get("toolCall") or {}
    tool = call.get("name") or payload.get("tool_name")
    write = bool(paths) or tool in {"write_file", "edit_file", "apply_patch", "Write", "Edit", "MultiEdit"}
    inputs = call.get("args") or payload.get("tool_input") or {}
    if isinstance(inputs, str):
        try:
            inputs = json.loads(inputs)
        except json.JSONDecodeError:
            inputs = {"input" if tool == "apply_patch" else "command": inputs}
    for key in ("Path", "TargetFile", "path", "file_path", "filePath", "destination",
                "AbsolutePath", "DirectoryPath", "SearchPath", "paths"):
        if inputs.get(key):
            value = inputs[key]
            paths.extend(value if isinstance(value, list) else [value])
    if tool == "apply_patch":
        for key in ("input", "patch", "diff", "command"):
            paths.extend(p.strip() for p in PATCH_PATH.findall(inputs.get(key) or ""))
    else:
        for key in ("command", "cmd", "CommandLine", "script"):
            value = inputs.get(key)
            if value:
                commands.append(shlex.join(value) if isinstance(value, list) else value)
    for path in paths:
        if reason := check_path(path, root, write):
            return reason
    for command in commands:
        if reason := inspect_command(command, root):
            return f"Blocked: {reason}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", action="append", default=[])
    parser.add_argument("--path", action="append", default=[])
    args = parser.parse_args()
    payload = {}
    if not args.command and not args.path and not sys.stdin.isatty():
        raw = sys.stdin.read()
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                payload = data
        except json.JSONDecodeError:
            args.command.append(raw)
    try:
        reason = evaluate(payload, args.command, args.path)
    except (ValueError, TypeError, AttributeError, OSError, RecursionError):
        reason = "Cannot safely parse tool input."
    agy = payload.get("hookEventName") == "PreToolUse"
    if not agy and "tool_name" in payload:
        if reason:
            print(reason, file=sys.stderr)
            return 2
        print("{}")
    else:
        print(json.dumps({"decision": "deny", "reason": reason} if reason else {"decision": "allow"}))
    return 2 if reason and not agy else 0


if __name__ == "__main__":
    raise SystemExit(main())
