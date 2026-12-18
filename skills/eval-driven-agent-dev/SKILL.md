---
name: eval-driven-agent-dev
description: Zero-rework AI engineering loop combining RFC specs, deterministic LLM cassette replay, multi-grader golden suites, baseline regression diffing, and KV prefix context linting via aekit.
---

# Eval-Driven Agent Development Workflow (`aekit`)

Follow this 4-step loop so prompt tweaks, model migrations, and tool refactors never require manual re-testing from scratch.

## Step 1 · Freeze Baseline Once
```bash
uv run aekit eval evals/golden_suite.yaml --target python:app.agent:run --out evals/baseline.json --strict
```

## Step 2 · Capture Deterministic CI Cassette (Optional for Live LLMs)
```bash
uv run aekit eval evals/golden_suite.yaml --target http://127.0.0.1:8080/v1/query \
  --cassette evals/cassette.json --cassette-mode record
# Replay deterministically in CI at $0 cost:
uv run aekit eval evals/golden_suite.yaml --target replay \
  --cassette evals/cassette.json --cassette-mode replay --strict
```

## Step 3 · Gate Every PR With Regression Diff + Context Lint
```bash
uv run aekit diff evals/baseline.json evals/candidate.json --max-p95-delta-ms 200 --min-kv-delta -0.05 --fail-on-regression
uv run aekit lint-context . --strict
```

## Step 4 · Promote New Baseline Only After Review
Replace `evals/baseline.json` only when regressions = 0 and any intentional answer change is peer-reviewed.
