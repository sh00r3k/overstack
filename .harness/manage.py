#!/usr/bin/env python3
"""Select Overstack components in this checkout. Disabled files are kept as *.disabled."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bindings
import doctor
from components import CONFIG, DEPENDENCIES, GIT, HOOKS, PROFILES, SKILLS, TOOLS, enabled, install_hooks, inventory, load


def select(config: dict, args: argparse.Namespace) -> None:
    active = enabled(config)
    if args.action == "clients":
        config["clients"] = list(dict.fromkeys(args.names))
    elif args.action == "profile":
        active = PROFILES[args.name]
    elif args.action in ("enable", "disable"):
        for name in args.names:
            if args.action == "enable":
                active.add(name)
                if name in DEPENDENCIES:
                    active.add(DEPENDENCIES[name])
                if name == "cross_review":
                    active.add("cross-review")
            else:
                active.discard(name)
                active.difference_update(child for child, parent in DEPENDENCIES.items() if parent == name)
    config["tools"] = {name: name in active for name in TOOLS}
    config["git"] = {name: name in active for name in GIT}
    config["skills"] = [name for name in SKILLS if name in active]


def regular(path: Path) -> bool:
    if path.resolve() != path or path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Refusing non-regular path: {path}")
    return path.is_file()


def replace(path: Path, content: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def apply(root: Path, config: dict) -> None:
    moves = []
    edits = []
    for _, rel, active in inventory(config):
        live = root / rel
        parked = root / (rel + ".disabled")
        if regular(live) and regular(parked):
            raise ValueError(f"Both {rel} and {rel}.disabled exist. Resolve the conflict first.")
        src, dst = (parked, live) if active else (live, parked)
        if regular(src):
            moves.append((src, dst))
        elif active and not regular(dst):
            raise ValueError(f"Missing {rel}. Restore it from the template before enabling.")
    for client, rel in bindings.PATHS.items():
        path = root / rel
        selected = client in config["clients"]
        if not selected and (client == "opencode" or not path.exists()):
            continue
        if not regular(path):
            if selected:
                raise ValueError(f"Missing {rel} for {client}")
            continue
        before = path.read_bytes()
        source = before.decode("utf-8").replace("\r\n", "\n")
        if not selected and ".harness/" not in source:
            continue
        new = bindings.sync(client, source, enabled(config) & set(HOOKS) if selected else set())
        if new != source:
            if b"\r\n" in before:
                new = new.replace("\n", "\r\n")
            edits.append((path, before, new.encode()))
    path = root / CONFIG
    regular(path)
    before = path.read_bytes()
    if json.loads(before) != config:
        edits.append((path, before, (json.dumps(config, indent=2) + "\n").encode()))

    undo = []
    try:
        for src, dst in moves:
            src.rename(dst)
            undo.append((dst.rename, src))
        for path, before, after in edits:
            if path.read_bytes() != before:
                raise ValueError(f"{path} changed during update. Retry.")
            replace(path, after)
            undo.append((replace, path, before))
    except Exception:
        for fn, *params in reversed(undo):
            fn(*params)
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="Show selected clients and components")
    commands.add_parser("profile").add_argument("name", choices=PROFILES)
    commands.add_parser("clients").add_argument("names", nargs="+", choices=bindings.PATHS)
    for verb in ("enable", "disable"):
        commands.add_parser(verb).add_argument("names", nargs="+", choices=sorted(PROFILES["full"]))
    commands.add_parser("apply", help="Synchronize files and client hooks after editing config.json")
    commands.add_parser("install-hooks", help="Connect .githooks locally if no other hooks are configured")
    check = commands.add_parser("doctor")
    check.add_argument("--strict", action="store_true")
    check.add_argument("--json", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    options = ["--cwd", str(root)]
    if args.action == "doctor":
        return doctor.main(options + [f"--{k}" for k in ("json", "strict") if getattr(args, k)])
    config = load(root)
    if args.action == "list":
        print("Clients:", ", ".join(config["clients"]))
        for name in (*TOOLS, *GIT, *SKILLS):
            print(f"{name:16} {'enabled' if name in enabled(config) else 'disabled'}")
        return 0
    if args.action == "install-hooks":
        _, healthy = doctor.inspect_workspace(root, strict=False)
        if not healthy:
            return doctor.main(options)
        install_hooks(root)
    else:
        select(config, args)
        apply(root, config)
    return doctor.main(options)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"[manage] {exc}")
