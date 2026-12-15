# Overstack

**4-layer, zero-dependency harness for AI coding agents** — `OpenAI Codex`, `Google Antigravity`, `OpenCode`, and `Claude Code`.

Interactive file explorer & bilingual setup guide: **[openpromt.com/harness](https://openpromt.com/harness/)** · Telegram: **[@overpromt](https://t.me/overpromt)**

---

## Why Overstack

Out-of-the-box coding agents burn token quotas on bloated `/init` files, leak `.env` secrets, loop on identical failures, and weaken failing tests to report false green checks.

**Overstack** wraps any frontier model in four lightweight, inspectable layers using only plain Markdown, JSON/TOML configs, and the Python 3.10+ standard library (zero third-party packages, zero opaque installer scripts):

| Layer | Files | Purpose |
|---|---|---|
| **1. Foundation & Sandbox** | `AGENTS.md`, `CLAUDE.md`, `.gitignore`, `.codex/config.toml`, `opencode.json`, `.agents/skills/worktree/SKILL.md` | 12-line universal `Working agreement` (~185 tokens, ~45% BPE savings vs Cyrillic `/init`), `.env` git/client guards, workspace-write sandbox, isolated `.worktrees/<task>` drafts |
| **2. Memory & Skills** | `.agents/skills/{checkpoint,agents-diet,skill-template}/SKILL.md` | On-demand Progressive Disclosure skills and off-index `.git/agent-checkpoint.md` session handoff (<= 15 lines) |
| **3. Zero-Token Tools & Hooks** | `.harness/{brief,guard,loop,stop}.py`, `.githooks/{pre-commit,test_delta.py}`, `.codex/hooks.toml`, `.agents/hooks.json` | Lossless test-log compression, `PreToolUse` `.env` & destructive bash blocker, `PostToolUse` 3x failure loop breaker, `Stop` readiness bridge, and AST test-tamper gate at 0 LLM tokens |
| **4. Independent Read-Only Review** | `.harness/cross_review.py`, `.agents/skills/cross-review/SKILL.md` | Dispatches `git diff <base>...HEAD` + acceptance criteria to a **different** installed agent strictly in Read-Only mode (`VERDICT: APPROVE` / `REQUEST_CHANGES`) |

---

## Quick Start (Manual Setup)

### 1. Copy files into your project root

```sh
git clone https://github.com/sh00r3k/overstack.git /tmp/overstack
cp -rn /tmp/overstack/. .
rm -rf .git && git init
```
*(In an existing Git repository, copy the files without touching your `.git/` directory.)*

### 2. Enable executable hooks & Git pre-commit guard (Layers 3 & 4)

```sh
chmod +x .harness/*.py .githooks/pre-commit .githooks/test_delta.py
git config core.hooksPath .githooks
```

### 3. Wire agent-specific hooks & Claude Code skills bridge

```sh
# OpenAI Codex CLI 0.177+: append [[hooks.*]] tables into .codex/config.toml
cat .codex/hooks.toml >> .codex/config.toml

# Claude Code (optional): point .claude/skills to .agents/skills
mkdir -p .claude && ln -sfn ../.agents/skills .claude/skills

# Verify Layer 4 cross-review route offline (0 API calls)
python3 .harness/cross_review.py --dry-run
```

- **Google Antigravity** discovers `.agents/hooks.json` and `.agents/skills/*/SKILL.md` automatically.
- **OpenCode** discovers `opencode.json`, `AGENTS.md`, and `.agents/skills/*/SKILL.md` automatically.

### 4. Global profile paths (optional one-time user setup)

| Agent | Global Rules & Config | Global Hooks & Skills |
|---|---|---|
| **OpenAI Codex** | `~/.codex/AGENTS.md`, `~/.codex/config.toml` | Append `hooks.toml` (pointing to `~/.harness/*.py`), `~/.codex/skills/*` |
| **Google Antigravity** | `~/.gemini/GEMINI.md` | `~/.gemini/config/hooks.json` (pointing to `~/.harness/*.py`), `~/.agents/skills/*` |
| **OpenCode** | `~/.config/opencode/AGENTS.md`, `~/.config/opencode/opencode.json` | `~/.config/opencode/skills/*`, `~/.harness/brief.py` |
| **Claude Code** | `~/.claude/CLAUDE.md`, `~/.claude/settings.json` | `~/.claude/skills/*` |

---

<details>
<summary><b>🇷🇺 Документация на русском — архитектура 4 слоёв и ручная раскладка</b></summary>

### Что такое Overstack

**Overstack** — продуманный 4-слойный харнес для ИИ-агентов (`OpenAI Codex`, `Google Antigravity`, `OpenCode` и `Claude Code`) без внешних зависимостей и без чёрных ящиков автоустановщиков. Все шаблоны инструкций намеренно написаны на компактном английском языке — на каждом шаге агента это экономит около **45% BPE-токенов** по сравнению с кириллицей, при этом в самом чате с агентом можно спокойно общаться по-русски.

Интерактивная витрина с раскрытием и копированием каждого файла в 1 клик: **[openpromt.com/harness](https://openpromt.com/harness/)**.

1. **Слой 1 (Каркас и песочница):** 12-строчный `AGENTS.md` (`# Working agreement`, ~185 токенов вместо вредного `/init`), однострочный мост `CLAUDE.md` (`@AGENTS.md`), защита `.env` и `.worktrees/` в `.gitignore`, песочница `.codex/config.toml`, правила разрешений `opencode.json` и скилл изолированного черновика `.agents/skills/worktree/SKILL.md`.
2. **Слой 2 (Память и навыки `SKILL.md`):** подгрузка регламентов по триггеру (`Progressive Disclosure`) и внерепозиторная межсессионная эстафета `.git/agent-checkpoint.md` до 15 строк.
3. **Слой 3 (Инструменты и хуки за 0 токенов):** сжатие шумных логов без потери стектрейсов (`.harness/brief.py`), блокировка чтения `.env` и разрушительных команд (`.harness/guard.py`), детектор 3 одинаковых падений подряд (`.harness/loop.py`), мост статуса (`.harness/stop.py`) и Git/AST-защита от утечки ключей и ослабления тестов (`.githooks/pre-commit`, `.githooks/test_delta.py`).
4. **Слой 4 (Независимое Read-Only кросс-ревью):** `.harness/cross_review.py` собирает `git diff <base>...HEAD` и критерии приёмки и вызывает **другого** установленного агента строго в режиме чтения до вердикта `VERDICT: APPROVE` или `VERDICT: REQUEST_CHANGES`.

</details>

## License

MIT
