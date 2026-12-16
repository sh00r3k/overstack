# Overstack

**Universal project starter template & 4-layer harness for AI coding agents** — `OpenAI Codex`, `Google Antigravity`, `OpenCode`, and `Claude Code`.

Interactive file explorer & bilingual guide: **[openpromt.com/harness](https://openpromt.com/harness/)** · Telegram: **[@overpromt](https://t.me/overpromt)**

---

## Start a new project

1. [Use this template](https://github.com/sh00r3k/overstack/generate) or select **Use this template → Create a new repository** on GitHub.
2. Pick the owner, name and visibility. Leave **Include all branches** off and click **Create repository from template**.
3. On **your new repository**, copy the clone URL from **Code**. Run `git clone <your-repository-url>` and open the cloned folder in your coding agent.
4. Adapt `AGENTS.md` to your project. Add your build and test commands. Review the client configs before trusting hooks.

The new repository has its own history. Later Overstack changes do not sync automatically. The template works without a global installation. Python 3.10+ is needed for the tools and hooks.

**Existing project?** Copy just the files you need, including hidden directories. Merge settings and rules with your own and keep your current `.git/`.

## Why Overstack

Out-of-the-box coding agents guess unstated requirements silently, sprawl across unrelated modules during simple bugfixes, burn token quotas on bloated `/init` files and verbose test logs, read or stage `.env` secrets, loop on identical failures, spiral in false-positive reviews, and weaken failing tests to report false green checks.

**Overstack** is a lean, battle-tested project skeleton (`23` canonical files + `3` pre-synced `.claude/skills/*` mirrors, no third-party Python packages). Deterministic operations live in zero-token Python tools (`.harness/`), while `.agents/skills/` holds only real LLM cognitive workflows:

```text
my-project/
├── AGENTS.md
├── CLAUDE.md
├── .gitattributes
├── .gitignore
├── opencode.json
├── .codex/
│   └── config.toml
├── .claude/
│   ├── settings.json
│   └── skills/{checkpoint,bugfix,cross-review}/SKILL.md
├── .agents/
│   ├── hooks.json
│   └── skills/{checkpoint,bugfix,cross-review}/SKILL.md
├── .harness/
│   ├── run.sh
│   ├── worktree.py
│   ├── brief.py
│   ├── changed.py
│   ├── guard.py
│   ├── loop.py
│   ├── stop.py
│   ├── doctor.py
│   └── cross_review.py
└── .githooks/
    ├── pre-commit
    ├── pre-push
    └── test_delta.py
```

---

## Four Layers (`23` Canonical Files)

| Layer | Files | Purpose |
|---|---|---|
| **1. Foundation & Sandbox (`7`)** | `AGENTS.md`, `CLAUDE.md`, `.gitattributes`, `.gitignore`, `.codex/config.toml`, `.claude/settings.json`, `opencode.json` | 12-line universal `Working agreement` (Zero-Ambiguity upfront questioning, vertical slicing with `.git/agent-checkpoint.md` relay, `.worktrees/<task>` isolation, consent gates & AuthZ/RLS rules) plus `.env` and destructive-shell blocks across all 4 agents |
| **2. Memory & Role Skills (`2`)** | `.agents/skills/{checkpoint,bugfix}/SKILL.md` *(mirrored to `.claude/skills/*`)* | Off-index `.git/agent-checkpoint.md` session relay (`<= 15` lines with post-goal cleanup) and surgical `/bugfix` mode (reproduce first, `1–3` root-cause files, strict diff budget, dirty-tree preservation) |
| **3. Zero-Token Tools & Hooks (`12`)** | `.harness/{worktree,brief,changed,guard,loop,stop,doctor}.py`, `.githooks/{pre-commit,pre-push,test_delta.py}`, `.harness/run.sh`, `.agents/hooks.json` | Deterministic `.worktrees/<task>` CLI (`worktree.py`), lossless test-log folding (`brief.py`), incremental changed-file lint/format (`changed.py`), `PreToolUse` `.env` / PowerShell / `git push` guard (`guard.py`), `PostToolUse` 3x loop breaker (`loop.py`), `Stop` readiness & diff-budget gate (`stop.py`), 0.5s health diagnostic (`doctor.py`), secret scanner (`pre-commit`), branch/tag protection (`pre-push`), and AST test-tamper gate (`test_delta.py`) |
| **4. Independent Read-Only Review (`2`)** | `.harness/cross_review.py`, `.agents/skills/cross-review/SKILL.md` *(mirrored to `.claude/skills/*`)* | Routes line-numbered hunks (`142 +|code`, lockfiles filtered) + acceptance criteria to a **different** installed agent (`Codex`, `Antigravity`, `OpenCode`, or `Claude Code`) strictly in Read-Only mode with `Repo-Verify` false-positive elimination, `[blocker]`/`[high]` gating, and a 2-round `CIRCUIT_BREAKER` |

### Windows 11 and hook activation

1. Install Git for Windows and Python 3.10+ on PATH. Restart the terminal and agent. Check `git --version` and `python --version` (or `py -3 --version`). On macOS/Linux use Git and `python3`.
2. Open the repository root. For a fresh ZIP run `git init`. Review the files before trusting the project. Hook commands use Git's bundled shell on Windows and select a working interpreter. Keep `.gitattributes` for LF shell scripts.
3. Codex reads the hooks in `.codex/config.toml`. When upgrading, keep one copy of each hook and review the new commands in `/hooks`. Project trust alone may leave hooks untrusted. Claude Code uses `.claude/settings.json`, including failed tool calls. Antigravity uses `.agents/hooks.json`. Check each client's trust prompts and restart after changes.
4. For optional Git hooks check `git config --get core.hooksPath` first. If unset, run `git config --local core.hooksPath .githooks`. On Unix after ZIP extraction run `chmod +x .githooks/pre-commit .githooks/pre-push`.
5. Run `python .harness/doctor.py --strict` (omit `--strict` if skipping Git hooks). It checks configuration, not client permissions. Python 3.10 skips TOML validation. Cross-review requires a second installed and authenticated agent.

---

## Optional manual setup for all projects

Keep project-specific settings and hooks in their repository. To share personal rules, back up your existing files, merge the rules you want into `~/.agents/AGENTS.md` and link only the clients you use to that file. Keep selected skills in `~/.agents/skills/`. Review each file before copying it into your account.

| Client | Links to the shared rules | Skill discovery |
|---|---|---|
| Claude Code | `~/.claude/CLAUDE.md` | Per-skill links under `~/.claude/skills/` |
| Codex | `~/.codex/AGENTS.md` | Per-skill links under `~/.codex/skills/` |
| OpenCode | `~/.config/opencode/AGENTS.md` | Reads `~/.agents/skills/` directly |
| Antigravity CLI | `~/.gemini/AGENTS.md` and `~/.gemini/GEMINI.md` | Reads `~/.agents/skills/` directly since 1.5.16 |

Antigravity CLI 1.2.15+ deduplicates both rule names when linked to the same file. Skills with matching names in `~/.gemini` take priority. Client settings and project hooks stay untouched. Enable hooks separately in each trusted project.

---

<details>
<summary><b>🇷🇺 Документация на русском — полный боевой харнес для старта любого проекта</b></summary>

### Что такое Overstack

**Overstack** — универсальная стартовая папка-заготовка и 4-слойный харнес для разработки с ИИ-агентами (`OpenAI Codex`, `Google Antigravity`, `OpenCode` и `Claude Code`) без привязки к языку программирования, без внешних зависимостей и глобальной установки (`23` канонических файла + `3` зеркала `.claude/skills/*`). Все шаблоны написаны на компактном английском языке (экономия около **45% BPE-токенов** на каждом шаге агента), при этом общаться с агентом в чате можно по-русски.

Интерактивная витрина с раскрытием и копированием каждого файла в 1 клик: **[openpromt.com/harness](https://openpromt.com/harness/)**.

- **Новый проект.** Откройте [форму создания репозитория](https://github.com/sh00r3k/overstack/generate) или нажмите **Use this template → Create a new repository**. Выберите владельца, имя и видимость, оставьте **Include all branches** выключенным и нажмите **Create repository from template**.
- **Начало работы.** В новом репозитории скопируйте адрес из меню **Code**, выполните `git clone <адрес-вашего-репозитория>` и откройте папку в агенте. Добавьте команды сборки и тестов в `AGENTS.md`. У проекта своя история, обновления Overstack автоматически не переносятся.
- **Существующий проект.** Скопируйте нужные файлы, включая скрытые папки. Объедините правила и настройки с вашими. Сохраните текущую папку `.git/`.
- **Общие правила для всех проектов (необязательно).** Сохраните резервные копии прежних настроек. Вручную перенесите нужные правила в `~/.agents/AGENTS.md` и подключите его ссылками по [таблице клиентов](#optional-manual-setup-for-all-projects). Хуки оставьте в проектах.
- **Windows 11.** Установите Git for Windows и Python 3.10+ с добавлением в PATH, перезапустите терминал и агент. Проверьте `git --version` и `python --version` (или `py -3 --version`). Для ZIP выполните `git init` в корне проекта.
- **Хуки.** Проверьте файлы перед подтверждением доверия. В Codex команды уже в `.codex/config.toml`, проверьте их отдельно в `/hooks`. При обновлении не дублируйте старые таблицы. У Claude Code настройки в `.claude/settings.json`, у Antigravity в `.agents/hooks.json`. Для Git проверьте `git config --get core.hooksPath`. Если путь не задан, можно включить `git config --local core.hooksPath .githooks`.
- **Диагностика.** `python .harness/doctor.py --strict` проверяет конфигурацию. Доверие проверяйте в самом клиенте. Без Git-хуков опустите `--strict`. На Python 3.10 проверка TOML пропускается. Для кросс-ревью нужен второй авторизованный агент.

</details>

## License

MIT
