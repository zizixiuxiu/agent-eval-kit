# Agent Eval Kit (`aekit`)

**Zero-Rework AI R&D Collaboration, Spec-Driven Scaffolding, LLM Cassette Replay, KV Prefix Linter & PR Regression Eval Gate**

> 不再反复造轮子、不再每次改 Prompt/换模型都从头手工重测的 AI 研发协同与评测规范包 — 把黄金集多维断言、Baseline 回归 Diff 门禁、VCR 录制回放、KV Prefix Cache 与上下文底座税静态审计、新项目一键脚手架和可移植 Agent Skills 打包成统一 CLI 工具链。

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](#3-command-quickstart)
[![Typing: mypy strict](https://img.shields.io/badge/typing-mypy%20strict-047857.svg)](#quality--ci-verification)
[![Linter: Ruff](https://img.shields.io/badge/linter-ruff-0f4c81.svg)](#quality--ci-verification)
[![License: MIT](https://img.shields.io/badge/license-MIT-gray.svg)](LICENSE)

---

## Why Teams Need `agent-eval-kit`

| Recurring AI Team Pain Point | How `aekit` Eliminates Rework Permanently |
| --- | --- |
| **Starting every new AI project from scratch** (copying rules, RFCs, CI, eval boilerplate) | **`aekit scaffold --name <proj> --out <dir>`** generates a convention-compliant repo with `AGENTS.md`, `RFC-001`, portable `SKILL.md`, `golden_suite.yaml`, and PR Eval CI in 1 second. |
| **Re-testing 20 questions by hand after every prompt tweak or model switch** | **`aekit eval`** runs one reusable YAML suite against **Python callables, live HTTP Agent endpoints (`ontosql-harness` / `im-agent-gateway`), or recorded Cassettes** across **7 deterministic graders**. |
| **Fixing 1 bug while silently breaking ACL security or KV Cache hit rates** | **`aekit diff baseline.json candidate.json --fail-on-regression`** catches exact `PASS -> FAIL` flips, security drops, P95 latency spikes, and KV Prefix Cache regressions directly in PR CI. |
| **Burning API credits & suffering flaky live LLM timeouts in CI** | **`LLMCassette`** (`--cassette ... --cassette-mode record/replay`) records real responses once via SHA-256 request digests and replays deterministically in 5ms at `$0` cost. |
| **Bloated `AGENTS.md` / broken `SKILL.md` / timestamps killing KV Prefix Cache** | **`aekit lint-context . --strict`** audits always-loaded instruction token tax, validates `SKILL.md` YAML frontmatter, and blocks dynamic timestamps/UUIDs inside static system prompts. |

---

## Eval-First AI R&D Lifecycle

```mermaid
flowchart LR
    S["1. aekit scaffold<br/>AGENTS.md + RFC + Skill + Eval CI"] --> L["2. aekit lint-context<br/>Token Tax & KV Prefix Hygiene"]
    L --> E["3. aekit eval<br/>Python / HTTP / Cassette Replay<br/>(7 Deterministic Graders)"]
    E --> D["4. aekit diff<br/>Baseline vs Candidate<br/>(PASS->FAIL, P95, KV Delta)"]
    D -->|Zero Regressions| M["Merge & Promote Baseline"]
    D -->|Any Regression| B["CI Blocks PR With Exact Case Diff"]
```

---

## 3-Command Quickstart (Zero API Key Required)

```bash
# 1. Install
uv sync --extra dev

# 2. Run the 6-case multi-grader Golden Suite & compare against locked baseline
uv run aekit eval examples/golden_suite.yaml --target python:examples.sample_agent:run_sample_agent --out /tmp/cand.json --strict
uv run aekit diff examples/baseline_snapshot.json /tmp/cand.json --fail-on-regression

# 3. See how the PR gate catches a regressed candidate (ACL break + KV cache collapse + P95 spike)
uv run aekit diff examples/baseline_snapshot.json examples/candidate_regressed.json --max-p95-delta-ms 50 --min-kv-delta -0.10
```

### Scaffold a New Eval-First AI Agent Project in 1 Second

```bash
uv run aekit scaffold --name invoice-copilot --out /tmp/invoice-copilot
uv run aekit lint-context /tmp/invoice-copilot --strict
```

### Evaluate Any Live HTTP Agent (e.g., `ontosql-harness`) With Zero-Cost VCR Replay

```bash
# Record once against live ontosql-harness:
uv run aekit eval examples/golden_suite.yaml \
  --target http://127.0.0.1:8080/v1/query \
  --cassette evals/cassette.json --cassette-mode record

# Replay deterministically in CI forever with zero API cost:
uv run aekit eval examples/golden_suite.yaml \
  --target replay --cassette evals/cassette.json --cassette-mode replay --strict
```

---

## What's New in `v2.1.0`

| Capability | CLI Command | Problem Solved |
| --- | --- | --- |
| **API Contract Drift Gate** | `aekit lint-contracts api.md --source src/ --strict` | Parses Markdown/JSON/YAML contracts and scans Python (FastAPI/Flask/stdlib) + JS/MJS routes to flag `missing_from_docs` and `phantom_in_docs` endpoints. |
| **HTML Bundle Parity Gate** | `aekit check-html-parity base.html cand.html --strict` | Verifies modularly assembled HTML against monolithic baselines for leftover placeholders (`__INLINE_STYLE__`, `__INLINE_SCRIPT__`, `{{...}}`), DOM `id` parity, inline `on*` handlers, and `/api/...` URL parity. |

```bash
# Detect undocumented or phantom HTTP endpoints (pure stdlib)
uv run aekit lint-contracts examples/api_contracts.md --source examples/sample_api.py --strict --json

# Verify modular HTML bundle matches monolithic baseline
uv run aekit check-html-parity baseline.html candidate.html --strict --json
```

---

## What's New in `v2.0.0`

| Capability | CLI Command / Field | Problem Solved |
| --- | --- | --- |
| **Multi-Repo Gate Runner** | `aekit gates manifest.yaml --fast --strict` | Runs parallel + `exclusive` serial gates across repositories with process-group (`SIGKILL`) timeout cleanup so background child processes never leak. |
| **Zero-Comment Static Gate** | `aekit lint-comments src/ --strict` | Pure-Python scanner for `.py`, `.js`, and `.mjs` catching `#`, `//`, `/* */`, and Python docstrings while respecting strings, nested template literals, and regexes. |
| **Shadow HTTP Equivalence Diff** | `aekit shadow-diff --prod URL --shadow URL --paths /health` | Compares production vs shadow HTTP/JSON routes side by side while ignoring volatile keys at any nesting depth. |
| **Sanitized Audit Trail** | `aekit trail append/show trail.tsv` | Append-only TSV audit trail with control-char stripping, spreadsheet formula neutralization (`=`, `+`, `-`, `@`), and atomic JSON writes. |
| **Finite Numeric Grader (#8)** | `expect.numeric_close` | Checks structured JSON numeric fields within tolerance while rejecting `bool`, `NaN`, and `Inf`. |

```bash
# Multi-repo gate runner (parallel + exclusive serial isolation + TSV trail)
uv run aekit gates examples/gates_manifest.yaml --fast --record-tsv /tmp/gates.tsv --strict

# Pure-Python zero-comment gate for Python and JS/MJS
uv run aekit lint-comments examples/clean_module.py --strict

# Side-by-side production vs shadow HTTP/JSON diff
uv run aekit shadow-diff --prod http://127.0.0.1:8000 --shadow http://127.0.0.1:18000 --paths /health /api/status --strict

# Inspect append-only audit trail
uv run aekit trail show /tmp/gates.tsv --tail 10
```

---

## Reusable Engineering Assets Included

- **Drop-In Templates (`templates/`)**:
  - [`AGENTS.template.md`](templates/AGENTS.template.md) — Concise AI collaboration & KV cache contract
  - [`RFC_TEMPLATE.md`](templates/RFC_TEMPLATE.md) — Goal / Non-Goals / DoD / Threat-Model RFC
  - [`PR_EVAL_CHECKLIST.md`](templates/PR_EVAL_CHECKLIST.md) — PR merge governance checklist
- **Portable Agent Skills (`skills/`)** (compatible with Claude Code, Cursor, Codex & Antigravity):
  - [`skills/enterprise-ontology-template/SKILL.md`](skills/enterprise-ontology-template/SKILL.md)
  - [`skills/eval-driven-agent-dev/SKILL.md`](skills/eval-driven-agent-dev/SKILL.md)
- **Architecture Decision Records**:
  - [`docs/ADR-001-eval-first-workflow.md`](docs/ADR-001-eval-first-workflow.md)
  - [`docs/ADR-002-multi-repo-gates-and-shadow-refactor.md`](docs/ADR-002-multi-repo-gates-and-shadow-refactor.md)

---

## Quality & CI Verification

```bash
make check
# Runs: ruff format/check -> mypy --strict -> pytest --cov -> self-dogfood eval -> regression diff -> context lint
```

## License

[MIT](LICENSE)
