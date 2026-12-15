#!/usr/bin/env python3
"""Fold consecutive successes, progress frames and duplicates without clipping diagnostics.

Usage: python3 .harness/brief.py pytest -v
       python3 .harness/brief.py --stdin --exit-code 1 < test.log
"""
from __future__ import annotations

import argparse
from itertools import groupby
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import BinaryIO, Iterator

SGR = re.compile(r"\x1b\[[0-9;:]*m")
PASS = re.compile(
    r"test\w* \([\w.]+\) \.\.\. ok"
    r"|test [\w:]+ \.\.\. ok"
    r"|[A-Za-z_][\w./:-]* \.\.\. ok"
    r"|ok \d+\b.*|[✓✔] \S.*|test_[A-Za-z0-9_.-]+ ok"
    r"|[\w./-]+\.py(?:::\w+)+(?:\[[\w.,/-]+\])? +PASSED(?: +\[ *\d+%\])?"
)
PROGRESS = re.compile(r"\[\s*\d+%\]")


def open_log() -> BinaryIO:
    dirs = []
    if os.environ.get("BRIEF_LOG_DIR"):
        dirs.append(Path(os.environ["BRIEF_LOG_DIR"]).expanduser())
    dirs.extend([Path.home() / ".cache/agents/brief", Path(tempfile.gettempdir()) / "harness-brief"])
    for directory in dirs:
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            return tempfile.NamedTemporaryFile(dir=directory, suffix=".log", delete=False)
        except OSError:
            continue
    raise OSError("No writable brief log directory")


def frames(source: BinaryIO, log: BinaryIO) -> Iterator[str]:
    pending = bytearray()
    after_cr = False
    while chunk := source.read1(65536):
        log.write(chunk)
        if after_cr:
            chunk = chunk.removeprefix(b"\n")
        after_cr = chunk.endswith(b"\r")
        start = 0
        for sep in re.finditer(rb"\r\n?|\n", chunk):
            pending.extend(chunk[start:sep.start()])
            yield SGR.sub("", pending.decode("utf-8", "replace"))
            pending.clear()
            start = sep.end()
        pending.extend(chunk[start:])
    if pending:
        yield SGR.sub("", pending.decode("utf-8", "replace"))


def group_key(line: str) -> tuple[str, str]:
    if PASS.fullmatch(line):
        return "passed", ""
    if PROGRESS.fullmatch(line.strip()):
        return "progress", ""
    return "repeated", line


def line_is_assertion(line: str) -> bool:
    return line.lstrip().startswith(("assert ", "AssertionError:"))


def fold(source: BinaryIO, log: BinaryIO) -> None:
    for (kind, _), group in groupby(frames(source, log), group_key):
        first = next(group)
        if kind == "repeated":
            print(first, flush=True)
        if kind == "repeated" and line_is_assertion(first):
            for line in group:
                print(line, flush=True)
            continue
        count = 1 + sum(1 for _ in group)
        if count > 1:
            print(f"  ... [{count} {kind} lines]", flush=True)
        elif kind != "repeated":
            print(first, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=4096, help="Keep the raw log above this byte count or on failure.")
    parser.add_argument("--stdin", action="store_true")
    parser.add_argument("--exit-code", type=int, default=0, help="Exit code to assume with --stdin.")
    parser.add_argument("cmd", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd and sys.stdin.isatty() and not args.stdin:
        parser.error("Provide a command or --stdin")

    with open_log() as log:
        if args.stdin or not cmd:
            fold(sys.stdin.buffer, log)
            code = args.exit_code
        else:
            try:
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                )
            except FileNotFoundError:
                message = f"Command not found: {cmd[0]}\n"
                log.write(message.encode())
                print(message, file=sys.stderr, end="")
                code = 127
            else:
                with proc:
                    fold(proc.stdout, log)
                code = proc.returncode
        size = log.tell()
        path = Path(log.name)

    detail = ""
    if code or size > args.limit:
        detail = f", full log: {path}"
    else:
        path.unlink()
    status = "[brief] FAIL" if code else "[brief] PASS"
    print(f"{status} (exit={code}, {size} bytes{detail})")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
