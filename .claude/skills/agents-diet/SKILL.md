---
name: agents-diet
description: Slim a bloated AGENTS.md or CLAUDE.md down to a ~12-line (~190-token) permanent contract by removing /init fluff and extracting situational workflows into .agents/skills/<name>/SKILL.md.
---

# AGENTS.md Token Diet & Progressive Disclosure Audit

1. Measure current always-on instruction cost:
   - Count lines and words in `AGENTS.md` and `CLAUDE.md` (`wc -l -w`).
   - Target budget for `AGENTS.md`: **10–15 lines (~190 tokens)** loaded on every turn.
2. Classify every section of the existing file into three actions:
   - **Delete:** `/init` directory trees, prose summaries of `package.json` or `pyproject.toml`, and generic style advice already enforced by linters.
   - **Extract to `.agents/skills/<name>/SKILL.md`:** situational runbooks (migrations, release gates, `worktree` drafts, `checkpoint` handoffs) loaded on demand via YAML trigger frontmatter.
   - **Keep in `AGENTS.md`:** exact test/lint commands plus non-negotiable invariants (Plan Mode, isolated `git worktree`, `.env` secret boundary, verification before handoff).
3. Replace duplicated `CLAUDE.md` instructions with a single `@AGENTS.md` bridge line to prevent drift.
4. Report before/after line counts, estimated token savings per turn, and extracted skill paths; wait for approval before overwriting `AGENTS.md`.
