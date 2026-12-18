# RFC-001: <Feature / Agent Capability Title>

- **Owner**: `<Engineer>`
- **Status**: Draft | Approved | Shipped

## 1. Goal
State the exact business bottleneck and measurable target metric in 2–3 sentences.

## 2. Non-Goals
List explicitly what is OUT of scope for this milestone to prevent gold-plating and scope creep.

## 3. Architecture & Data Boundaries
- **Data Sources**: Read-only tables / APIs / Markdown handbooks
- **ACL Scope**: Required capability switches / restricted domains
- **Latency & Cache Budget**: Target P95 latency and minimum KV Prefix Cache hit ratio

## 4. Definition of Done (DoD)
- [ ] Golden Eval Suite pass rate >= 95% (`aekit eval ... --strict`)
- [ ] Security & ACL Refusal Gate = 100%
- [ ] Zero `PASS -> FAIL` regressions against `evals/baseline.json`
- [ ] Context & KV Prefix Lint clean (`aekit lint-context . --strict`)
- [ ] Unit + negative-path tests passing with `ruff` & `mypy --strict`
