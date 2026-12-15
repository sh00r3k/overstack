---
name: skill-template
description: Create a new on-demand agent skill under .agents/skills/<name>/SKILL.md following the Progressive Disclosure standard with a crisp YAML trigger and verifiable steps.
---

# Progressive Disclosure Skill Authoring Template

1. Create `.agents/skills/<kebab-name>/SKILL.md` where `<kebab-name>` matches the YAML `name` field.
2. Write minimal YAML frontmatter (agents pre-load only `name` and `description` at session start):
   ```yaml
   ---
   name: <kebab-name>
   description: <When to trigger this skill + what verifiable outcome it produces, in 1-2 sentences.>
   ---
   ```
3. Keep the Markdown body concise (15–45 lines) and deterministic:
   - **Pre-check:** read-only commands to inspect state before acting.
   - **Procedure:** numbered steps with exact CLI flags and file paths.
   - **Verification & stop rules:** acceptance command to run and conditions requiring user approval.
4. Put heavy fixtures or helper scripts in sibling files inside `.agents/skills/<kebab-name>/` and reference them lazily instead of pasting large blobs into `SKILL.md` or `AGENTS.md`.
5. If Claude Code shares the repository, expose `.claude/skills` as a symlink or bridge to `../.agents/skills`.
