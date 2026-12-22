# Overstack 1.4 · Choosing components

Run these commands in a trusted Git checkout with Python 3.10+. On Windows use `py -3` in place of `python3`. Python 3.11+ provides full TOML parsing for custom Codex settings.

## Start small

For a Codex-only project, review the files in `.githooks/` and run

```sh
python3 .harness/manage.py clients codex
python3 .harness/manage.py profile lite
python3 .harness/manage.py install-hooks
python3 .harness/manage.py doctor --strict
```

Review the changes with `git status --short` and `git diff`. Reopen the agent session and review its hook permissions. The manager changes tracked files in this checkout. Commit the whole selection, including renamed files, to share it.

Git hook activation is local to the repository and normally shared by its linked worktrees. Repeat `install-hooks` in each new clone. The command refuses to replace a different hook path or existing Git hooks. Integrate existing hooks manually, preserving the original pre-push input. Strict Doctor checks the resolved Git path and cannot verify custom chains.

## Profiles

| Profile | Enabled |
| --- | --- |
| `lite` | Guard, Brief, pre-commit secret checks and pre-push history checks |
| `standard` | Lite plus Loop, Stop, Changed and Worktree |
| `full` (default) | Standard plus test delta, diff budget support and independent cross-review (`cross_review.py`) |

Doctor and the manager are always available. Switching profiles preserves the client list. Use `python3 .harness/manage.py clients codex claude antigravity opencode` with the names you want. Unselected clients lose their Overstack hook registrations. Their other settings remain in place. OpenCode uses permission settings only.

## Customize or restore

```sh
python3 .harness/manage.py list
python3 .harness/manage.py disable loop cross_review
python3 .harness/manage.py enable loop
python3 .harness/manage.py profile full
```

Disabling a file parks it next to the original with a `.disabled` suffix. The manager updates client registrations and skill files. You can omit the parked files when distributing a smaller kit. To enable a removed file again, restore the matching version from the template first. The manager never downloads code. It refuses to overwrite colliding files or remove a customized Codex hook block.

Disabling Stop also disables `diff_budget`. Disabling `pre_commit` disables `test_delta`. Enabling either dependent check restores its parent. Run `python3 .harness/cross_review.py --base main --criteria "..."` for an independent second-agent review; a live review requires a separate invocation and can consume model quota. When budget support is on, set positive limits in `.harness/budget.json` such as `{"max_prod_files":3,"max_prod_loc":100}`. No numerical limits are imposed by default.

For manual changes, edit `.harness/config.json` and run `python3 .harness/manage.py apply`. Use all the boolean keys and keep dependencies consistent. The manager runs Doctor after changes.

## Third-party skills (`npx skills`)

`skills.py` wraps `npx skills` (`skills.sh`) with targeted selection, local script auditing and `.claude/skills` synchronization (requires Node.js LTS):

```sh
python3 .harness/skills.py list nextlevelbuilder/ui-ux-pro-max-skill
python3 .harness/skills.py add nextlevelbuilder/ui-ux-pro-max-skill --skill ui-ux-pro-max -g
python3 .harness/skills.py audit
python3 .harness/skills.py disable ui-ux-pro-max -g
```

Guard blocks blind `--all`, wildcard `--skill '*'` and `--bypass-audit` installs. Flagged skills with outbound network calls, secret reads or prompt-injection overrides are automatically quarantined as `<name>.disabled`.

## Diagnostics

Doctor reports `OFF` for disabled components and `N/A` for omitted ones. Both are excluded from the score. A missing enabled file fails. Missing Git activation is a warning unless you pass `--strict`. Use `python3 .harness/doctor.py --strict --json` for an uncached report.

The first enabled agent hook in the order Guard, Loop, Stop checks a fingerprint of local files and settings. On the first matching event or after a change, Doctor runs in the same interpreter. Only warnings and errors go to stderr. The cache lives in the Git metadata directory for this checkout. With no active agent hook, including OpenCode alone, invoke Doctor manually. A successful file check cannot verify that your agent trusts or invokes the hooks.
