---
name: grill-me
description: Interview the user to eliminate ambiguity and lock down requirements, data invariants, access rules, and acceptance checks before writing code.
---

# Zero-Ambiguity Pre-Code Interview

Never guess unstated product, UX, data-model, or security decisions silently.

1. Inspect the repository first (manifests, schemas, domain terms, and tests) so you never ask questions the codebase already answers.
2. Identify every open decision fork where two reasonable engineers could build different behavior:
   - Domain invariants (immutable IDs vs mutable emails, explicit state enums vs loose boolean flags).
   - User flow, empty/error states, and edge-case behavior.
   - Auth, row/resource ownership (`RLS` and server access checks), and secret boundaries.
   - Scope boundaries, rollback safety, and third-party dependencies.
3. Ask **3 to 6 concise, numbered questions** per round, offering a recommended default when one is clear.
4. Run short follow-up rounds until the decision space is zero. Do not edit application code during the interview.
5. Output a compact `<= 15`-line contract (`Goal`, `Invariants & Non-Goals`, `Vertical Slice`, `Acceptance Checks`) and wait for explicit approval before implementing.
