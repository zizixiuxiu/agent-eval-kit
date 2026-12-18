# ADR-001: Eliminating Rework & "Vibe-Testing" in Enterprise AI Agent Engineering

1. **Declarative Multi-Grader Suites Over Manual Chat Spot-Checking**: Every prompt edit, tool schema refactor, or model swap runs the identical YAML suite (`aekit eval`) enforcing deterministic checks (facts, forbidden leaks, citations, JSON keys, tool call contracts, security refusals, latency budgets).
2. **Baseline Snapshot Regression Diffing (`aekit diff`)**: Absolute pass rates hide silent flips (e.g., fixing 1 SQL bug while breaking 1 ACL block). Comparing every PR candidate against `baseline.json` blocks merges on any `PASS -> FAIL` regression, P95 latency spike, or KV Prefix Cache degradation.
3. **Deterministic SHA-256 LLM Cassettes (`LLMCassette`)**: Recording real LLM/Agent responses once and replaying them in CI eliminates flaky network timeouts and recurring API spend during refactoring.
4. **Static Context-Tax & KV Prefix Cache Linting (`aekit lint-context`)**: Prevents bloated `AGENTS.md` / `SKILL.md` files and catches dynamic timestamps/UUIDs embedded inside static system prompts before they silently wreck KV cache hit rates.
5. **One-Command Convention Scaffolding (`aekit scaffold`)**: Guarantees every new AI Agent repo starts on Day 1 with an RFC, concise `AGENTS.md`, portable `SKILL.md`, Golden Eval Suite, and PR Eval CI Gate.
