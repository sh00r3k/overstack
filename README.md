# Overstack

**Universal project starter template & 4-layer harness for AI coding agents** — `OpenAI Codex`, `Google Antigravity`, `OpenCode`, and `Claude Code`.

Interactive file explorer & bilingual guide: **[openpromt.com/harness](https://openpromt.com/harness/)** · Telegram: **[@overpromt](https://t.me/overpromt)**

---

## Why Overstack

Out-of-the-box coding agents guess unstated requirements silently, burn token quotas on bloated `/init` files, read or stage `.env` secrets, loop on identical failures, spiral in endless review nitpicks, and weaken failing tests to report false green checks.

**Overstack** is a clean, language-agnostic project skeleton (22 canonical files + pre-synced `.claude/skills/*` mirrors, zero third-party packages, zero installer scripts). Every relative path is already placed where your agent expects it:

```text
my-project/
├── AGENTS.md
├── CLAUDE.md
├── .gitignore
├── opencode.json
├── .codex/
│   ├── config.toml
│   └── hooks.toml
├── .claude/
│   ├── settings.json
│   └── skills/
├── .agents/
│   ├── hooks.json
│   └── skills/
├── .harness/
└── .githooks/
```

---

## Three Ways to Start

| Scenario | How to use Overstack |
|---|---|
| **1. New project (recommended)** | Click **Use this template** on GitHub (or download & extract `overstack.zip`, rename the folder, initialize Git, and make your first commit), then open the folder in your AI agent. Layers 1 & 2 work immediately without Python. |
| **2. Existing project** | Copy the files you need from the archive (or copy individual cards at [openpromt.com/harness](https://openpromt.com/harness/)) into your repository root while keeping your existing `.git/` and project rules. |
| **3. All projects (global profile)** | Copy rules and skills once into your agent's user profile directory (see the global paths table below). |

---

## Four Layers

| Layer | Files | Purpose |
|---|---|---|
| **1. Foundation & Sandbox (`7`)** | `AGENTS.md`, `CLAUDE.md`, `.gitignore`, `.codex/config.toml`, `.claude/settings.json`, `opencode.json`, `.agents/skills/worktree/SKILL.md` | 12-line universal `Working agreement` (Zero-Ambiguity upfront questioning, vertical Smart-Zone slicing, minimal surgical code, anti-slop-squatting & app-access rules), `.env` & shell guards across all 4 agents, isolated `.worktrees/<task>` drafts |
| **2. Memory & Skills (`4`)** | `.agents/skills/{grill-me,checkpoint,agents-diet,skill-template}/SKILL.md` *(mirrored to `.claude/skills/*`)* | On-demand Progressive Disclosure skills (`/grill-me` pre-code interview, `/agents-diet`, `/skill-template`) and off-index `.git/agent-checkpoint.md` Smart-Zone session handoff (`<= 15` lines) |
| **3. Zero-Token Tools & Hooks (`9`)** | `.harness/{brief,guard,loop,stop}.py`, `.githooks/{pre-commit,pre-push,test_delta.py}`, `.codex/hooks.toml`, `.agents/hooks.json` | Lossless test-log compression, cross-platform `PreToolUse` `.env` / inline-interpreter / Windows PowerShell / `git push` blocker, `PostToolUse` 3x failure loop breaker, `Stop` readiness bridge, expanded secret scanner, branch/tag `pre-push` guard, and AST test-tamper gate at 0 LLM tokens |
| **4. Independent Read-Only Review (`2`)** | `.harness/cross_review.py`, `.agents/skills/cross-review/SKILL.md` | Dispatches `git diff <base>...HEAD` + acceptance criteria to a **different** installed agent (`Codex`, `Antigravity`, `OpenCode`, or `Claude Code`) strictly in Read-Only mode with anti-nitpick rules, diff-bloat warnings, and a 2-round circuit breaker |

> **Optional Layers 3–4 activation (requires Python 3.10+):** Git intentionally never auto-enables hooks from cloned repositories. When you reach Layers 3–4, point local Git hooks to `.githooks` (`git config core.hooksPath .githooks`), and for `OpenAI Codex` append `.codex/hooks.toml` into `.codex/config.toml`. `Google Antigravity` picks up `.agents/hooks.json` automatically on Windows, macOS, and Linux.

---

## Global Profile Paths (Optional)

| Agent | Global Rules & Config | Global Hooks & Skills |
|---|---|---|
| **OpenAI Codex** | `~/.codex/AGENTS.md`, `~/.codex/config.toml` | `~/.codex/skills/*`, `~/.harness/*` |
| **Google Antigravity** | `~/.gemini/GEMINI.md` | `~/.gemini/config/hooks.json`, `~/.gemini/config/skills/*`, `~/.harness/*` |
| **OpenCode** | `~/.config/opencode/AGENTS.md`, `~/.config/opencode/opencode.json` | `~/.config/opencode/skills/*`, `~/.harness/*` |
| **Claude Code** | `~/.claude/CLAUDE.md`, `~/.claude/settings.json` | `~/.claude/skills/*` |

---

<details>
<summary><b>🇷🇺 Документация на русском — готовый шаблон для старта любого проекта</b></summary>

### Что такое Overstack

**Overstack** — универсальная стартовая папка-заготовка и 4-слойный харнес для разработки с ИИ-агентами (`OpenAI Codex`, `Google Antigravity`, `OpenCode` и `Claude Code`) без привязки к языку программирования, без внешних зависимостей и без установочных скриптов. Все шаблоны инструкций написаны на компактном английском языке (экономия около **45% BPE-токенов** на каждом шаге агента), при этом общаться с агентом в чате можно по-русски.

Интерактивная витрина с раскрытием и копированием каждого файла в 1 клик: **[openpromt.com/harness](https://openpromt.com/harness/)**.

- **Новый проект (основной способ):** нажмите **Use this template** на GitHub или скачайте и распакуйте `overstack.zip`, назовите папку под свой проект и откройте её в агенте (при распаковке из `.zip` инициализируйте локальный Git и сделайте первый коммит). Слои 1 и 2 (включая правило исключения неопределённости до кода, скилл интервью `/grill-me` и готовые копии скиллов в `.claude/skills/*`) работают сразу и не требуют Python.
- **Существующий проект:** скопируйте нужные файлы из шаблона или с витрины [openpromt.com/harness](https://openpromt.com/harness/) в корень своего репозитория, не затрагивая свой `.git/`.
- **Старшие слои (Python 3.10+):** в `Google Antigravity` хуки `.agents/hooks.json` работают на Windows 11, macOS и Linux сразу (`python3 || python`); для локального Git-хука (`pre-commit` + `pre-push`) укажите `git config core.hooksPath .githooks`, а для `Codex` добавьте таблицы из `.codex/hooks.toml` в `.codex/config.toml`.

</details>

## License

MIT
