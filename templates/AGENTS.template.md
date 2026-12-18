# Enterprise AI Engineering Collaboration Contract (`AGENTS.md` Template)

Keep this file concise (`< 1,500 tokens`) and strictly declarative so always-loaded system context stays lean.

## 1. Spec & Regression Eval Before Code
- Every new capability starts with a 1-page RFC (`Goal / Non-Goals / DoD`) and at least 1 positive + 1 negative/security case in `evals/golden_suite.yaml`.
- Never merge prompt edits, tool schema changes, or model switches without running `aekit diff evals/baseline.json candidate.json --fail-on-regression`.

## 2. KV Prefix Cache Discipline
- Keep static system instructions byte-identical across turns: sort schemas/rules deterministically and NEVER inject dates, timestamps, or random UUIDs into static system prompts.
- Put dynamic dates, conversation history, and user queries strictly into the user turn message.

## 3. Progressive Disclosure for Domain Knowledge
- Keep global rules short; move domain-specific workflows and table dictionaries into on-demand `skills/<skill-name>/SKILL.md` modules with valid YAML frontmatter.

## 4. Security & Privacy Guardrails
- Never commit secrets, real customer data, production `.db` files, or internal host IPs to Git.
- Enforce read-only DB credentials, AST SQL validation, and per-user ACL checks in backend code rather than prompt wording alone.
