"""Manage only Overstack's hook registrations in existing client configs."""
from __future__ import annotations

import json
import re

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None


PATHS = {
    "codex": ".codex/config.toml",
    "claude": ".claude/settings.json",
    "antigravity": ".agents/hooks.json",
    "opencode": "opencode.json",
}
EVENTS = {"PreToolUse": "guard", "PostToolUse": "loop", "Stop": "stop", "PostToolUseFailure": "loop"}
COMMAND = 'git -c "alias.overstack=!sh .harness/run.sh" overstack .harness/'
MATCHERS = {
    "codex": ("^(Bash|apply_patch)$", "^(Bash|apply_patch)$"),
    "claude": ("^(Bash|PowerShell|Read|Write|Edit|MultiEdit|NotebookEdit)$",
               "^(Bash|PowerShell|Write|Edit|MultiEdit|NotebookEdit)$"),
    "antigravity": ("run_command|write_file|edit_file|read_file|view_file", "run_command|write_file|edit_file"),
}


def _group(client: str, event: str) -> dict:
    handler = {"type": "command", "command": COMMAND + EVENTS[event] + ".py", "timeout": 10 if event == "Stop" else 5}
    if event == "Stop":
        return handler if client == "antigravity" else {"hooks": [handler]}
    return {"matcher": MATCHERS[client][event != "PreToolUse"], "hooks": [handler]}


def _block(event: str) -> str:
    group = _group("codex", event)
    handler = group["hooks"][0]
    match = f'matcher = "{group["matcher"]}"\n' if "matcher" in group else ""
    return (f'[[hooks.{event}]]\n{match}[[hooks.{event}.hooks]]\ntype = "command"\n'
            f"command = '{handler['command']}'\ntimeout = {handler['timeout']}")


def unique_keys(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON keys in configuration.")
    return obj


def _parse(client: str, source: str) -> dict:
    if client != "codex":
        obj = json.loads(source, object_pairs_hook=unique_keys)
    elif tomllib:
        obj = tomllib.loads(source)
    else:
        # 3.10 can recognize the template, but cannot parse customized TOML.
        hooks = {}
        for event in ("PreToolUse", "PostToolUse", "Stop"):
            groups = [_group(client, event)] * source.count(_block(event))
            if groups:
                hooks[event] = groups
        if sum(map(len, hooks.values())) != source.count(COMMAND):
            raise ValueError("Use Python 3.11+ to inspect customized Codex hooks.")
        obj = {"hooks": hooks}
    if not isinstance(obj, dict):
        raise ValueError(f"Invalid {client} config, expected an object.")
    return obj


def _update(client: str, source: str, enabled: set[str], check: bool) -> str:
    doc = _parse(client, source)
    if client == "opencode":
        return source
    hooks = doc.setdefault("harness" if client == "antigravity" else "hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError(f"Invalid {client} hooks.")
    required = [event for event, tool in EVENTS.items() if tool in enabled
                and (event != "PostToolUseFailure" or client == "claude")]
    seen = set()
    changed = False
    for event, groups in list(hooks.items()):
        if not isinstance(groups, list):
            raise ValueError(f"Invalid {client} {event} groups.")
        for group in groups[:]:
            if not isinstance(group, dict):
                raise ValueError(f"Invalid {client} {event} group.")
            handlers = group.get("hooks", [group])
            if not isinstance(handlers, list) or any(not isinstance(h, dict) for h in handlers):
                raise ValueError(f"Invalid {client} {event} handlers.")
            for handler in handlers[:]:
                command = handler.get("command")
                if not isinstance(command, str) or not command.startswith(COMMAND):
                    continue
                if (event not in EVENTS or command != COMMAND + EVENTS[event] + ".py"
                        or handler.get("type") != "command" or event in seen
                        or ("hooks" not in group) != (client == "antigravity" and event == "Stop")):
                    raise ValueError(f"Invalid or duplicate {client} Overstack hook for {event}.")
                seen.add(event)
                if event in required:
                    continue
                if check:
                    raise ValueError(f"Disabled {client} hook still registered for {event}.")
                if client == "codex":
                    pattern = r"(?m)(?:^\n)?^" + re.escape(_block(event)) + r"(?=\n|$)\n?"
                    if group != _group(client, event):
                        raise ValueError(f"Refusing to remove customized Codex {event} group.")
                    source, count = re.subn(pattern, "", source)
                    if count != 1:
                        raise ValueError(f"Refusing to remove customized Codex {event} block.")
                handlers.remove(handler)
                if not handlers:
                    groups.remove(group)
                    if not groups:
                        del hooks[event]
                changed = True
    for event in required:
        if event in seen:
            continue
        if check:
            raise ValueError(f"Missing {client} Overstack hook for {event}.")
        if client == "codex":
            source = source.rstrip("\n") + "\n\n" + _block(event) + "\n"
        else:
            hooks.setdefault(event, []).append(_group(client, event))
        changed = True
    if changed and client != "codex":
        return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    return source


def validate(client: str, source: str, enabled: set[str]) -> None:
    _update(client, source, enabled, check=True)


def sync(client: str, source: str, enabled: set[str]) -> str:
    result = _update(client, source, enabled, check=False)
    if result != source:
        validate(client, result, enabled)
    return result
