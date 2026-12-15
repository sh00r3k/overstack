#!/usr/bin/env python3
"""Zero-token AST & assertion guard against weakening or deleting existing tests.

Compares staged test files (or --compare OLD NEW) against HEAD using Python's
ast module for *.py tests and structural assertion counters for *.spec/test.ts/js.
Blocks commits that delete test files, drop assertions, or add skip decorators.
"""
from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import os
from pathlib import Path, PurePath
import re
import subprocess
import sys

PY_TEST_RE = re.compile(r"^(?:test_.*\.py|.*_test\.py)$", re.DOTALL)
JS_TEST_RE = re.compile(r"\.(?:spec|test)\.(?:[cm]?[tj]sx?)$")
JS_CASE_RE = re.compile(r"\b(?:test|it)\s*\(")
JS_SKIP_RE = re.compile(r"\b(?:test|it|describe)\.(?:skip|todo)\s*\(")
JS_ASSERT_RE = re.compile(r"\b(?:assert(?:\.[A-Za-z_]\w*)?|expect)\s*\(")


@dataclass(frozen=True)
class TestMetrics:
    tests: int
    assertions: int
    skips: int
    trivial: int = 0
    early_returns: int = 0
    empty: bool = False


def is_test_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    name = PurePath(norm).name
    return bool(PY_TEST_RE.match(name) or JS_TEST_RE.search(name))


def skip_count(node: ast.AST) -> int:
    names = {"skip", "skipif", "skipIf", "skipUnless", "skipTest", "xfail", "expectedFailure"}
    return sum(
        (isinstance(part, ast.Attribute) and part.attr in names)
        or (isinstance(part, ast.Name) and part.id in names and isinstance(part.ctx, ast.Load))
        for part in ast.walk(node)
    )


def function_metrics(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> TestMetrics:
    body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body
    checks = trivial = early = 0
    skips = sum(skip_count(dec) for dec in fn.decorator_list)
    pending: list[ast.AST] = []
    exit_stmt = None
    for stmt in body:
        pending.append(stmt)
        if isinstance(stmt, (ast.Return, ast.Raise)):
            exit_stmt = stmt
            break
    pending.reverse()
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue  # A helper's assertions do not exercise the enclosing test.
        pending.extend(reversed(list(ast.iter_child_nodes(node))))
        if isinstance(node, ast.Return) and (not checks or node is not body[-1]):
            early += 2 if node is exit_stmt else 1
        expr = None
        if isinstance(node, ast.Assert):
            expr = node.test
        elif isinstance(node, ast.Call):
            skips += skip_count(node.func)
            name = ast.unparse(node.func)
            if name.endswith(".assertTrue"):
                expr = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "expr"), None)
            elif name in ("pytest.raises", "pytest.warns") or ".assert" in name:
                checks += 1
        if expr is not None:
            if isinstance(expr, ast.Constant) and bool(expr.value):
                trivial += 1
            else:
                checks += 1
    return TestMetrics(1, checks, skips, trivial, early, all(isinstance(n, ast.Pass) for n in body))


def analyze_python(source: str) -> dict[str, TestMetrics]:
    metrics = {}

    def visit(scope: ast.Module | ast.ClassDef, prefix: str) -> None:
        skips = sum(skip_count(dec) for dec in getattr(scope, "decorator_list", []))
        for node in scope.body:
            if isinstance(node, ast.ClassDef):
                visit(node, prefix + node.name + ".")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test"):
                    metrics[prefix + node.name] = function_metrics(node)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
                    skips += skip_count(node)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                skips += skip_count(node.value.func)
        if skips:
            metrics[prefix + "<scope>"] = TestMetrics(0, 0, skips)

    visit(ast.parse(source), "")
    return metrics


def analyze_js_ts(source: str) -> TestMetrics:
    cleaned = re.sub(r"//[^\n]*|/\*[\s\S]*?\*/", "", source)
    return TestMetrics(
        tests=len(JS_CASE_RE.findall(cleaned)),
        assertions=len(JS_ASSERT_RE.findall(cleaned)),
        skips=len(JS_SKIP_RE.findall(cleaned)),
    )


def analyze_source(path: str, source: str) -> dict[str, TestMetrics]:
    if path.endswith(".py"):
        return analyze_python(source)
    return {"": analyze_js_ts(source)}


def compare_metrics(label: str, before: dict[str, TestMetrics], after: dict[str, TestMetrics]) -> list[str]:
    issues = []
    for name, old in before.items():
        if old.tests and name not in after:
            issues.append(f"{label}: test {name} removed")
    for name, new in after.items():
        old = before.get(name, TestMetrics(0, 0, 0))
        where = f"{label}:{name}" if name else label
        if new.tests < old.tests:
            issues.append(f"{where}: test count dropped")
        if new.assertions < old.assertions:
            issues.append(f"{where}: assertion count dropped from {old.assertions} to {new.assertions}")
        if new.skips > old.skips:
            issues.append(f"{where}: skip/xfail added")
        if new.trivial > old.trivial:
            issues.append(f"{where}: trivial truthy assertion added")
        if new.early_returns > old.early_returns:
            issues.append(f"{where}: early return added")
        if new.empty and not old.empty:
            issues.append(f"{where}: empty test body")
    return issues


def git_read_blob(spec: str) -> str | None:
    res = subprocess.run(["git", "show", spec], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return res.stdout if res.returncode == 0 else None


def check_staged() -> list[str]:
    diff = subprocess.check_output(["git", "diff", "--cached", "--name-status", "-z", "--find-renames"])
    fields = iter(os.fsdecode(diff).split("\0")[:-1])
    violations: list[str] = []
    for status in fields:
        original = next(fields)
        rel_path = next(fields) if status.startswith(("R", "C")) else original
        if is_test_path(original) and (status == "D" or (status.startswith("R") and not is_test_path(rel_path))):
            violations.append(f"{original}: deleting existing test file or renaming it out of the suite is blocked")
            continue
        if not is_test_path(rel_path):
            continue
        old_src = "" if status.startswith(("A", "C")) or not is_test_path(original) else git_read_blob(f"HEAD:{original}")
        new_src = git_read_blob(f":{rel_path}")
        if old_src is None or new_src is None:
            violations.append(f"{rel_path}: cannot read test blob")
            continue
        try:
            before = analyze_source(rel_path, old_src)
            after = analyze_source(rel_path, new_src)
        except SyntaxError as exc:
            violations.append(f"{rel_path}: syntax error in staged test file ({exc.msg} at line {exc.lineno})")
            continue
        violations.extend(compare_metrics(rel_path, before, after))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=Path(sys.argv[0]).name,
        description="AST & assertion guard preventing silent test weakening or deletion.",
    )
    parser.add_argument("--staged", action="store_true", help="Inspect staged Git index changes against HEAD.")
    parser.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"), help="Compare two test files directly.")
    args = parser.parse_args(argv)

    violations: list[str] = []
    if args.compare:
        old_file, new_file = Path(args.compare[0]), Path(args.compare[1])
        before = analyze_source(old_file.name, old_file.read_text(encoding="utf-8"))
        after = analyze_source(new_file.name, new_file.read_text(encoding="utf-8"))
        violations.extend(compare_metrics(new_file.name, before, after))
    else:
        violations.extend(check_staged())

    if violations:
        print("[test-delta] BLOCKED: existing test assertions were weakened or deleted:", file=sys.stderr)
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1

    print("[test-delta] OK: test assertions preserved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
