# ADR-002: Multi-Repo Gate Runner, Zero-Comment Gate & Shadow Refactor Verification

- **Status**: Accepted (`v2.0.0`)
- **Date**: 2026-12-25
- **Context**: As AI-assisted refactoring scales across multiple heterogeneous services (Python, JavaScript, background workers, and HTTP APIs), prompt-level evals alone do not protect production cutovers from subtle behavior drift, runaway test subprocesses, comment/docstring rot, or unverified HTTP contract changes.

## Decision

Introduce four generic, zero-service-specific verification primitives directly inside `aekit`:

1. **Finite Numeric Tolerance Grader (`numeric_close`)**
   - Extends `EvalExpectation` to validate numeric fields inside structured JSON responses with explicit `expected` and `tolerance`.
   - Enforces `math.isfinite` on actual, expected, and tolerance values, and rejects `bool` and non-numeric types so `NaN` / `Inf` cannot silently bypass `abs(a - b) > tol`.

2. **Zero-Comment Static Gate (`aekit lint-comments`)**
   - Pure-Python gate covering Python (`tokenize` + `ast.get_docstring`) and JavaScript/MJS (state-machine lexer handling single/double quotes, template literals with nested `${...}`, regex literals vs division, and character classes).
   - Prevents stale narration comments and contradictory docstrings from degrading code readability and AI agent context accuracy.

3. **Process-Group Isolated Multi-Repo Gate Runner (`aekit gates`)**
   - Executes heterogeneous repository checks from a declarative YAML/JSON manifest with relative `cwd` resolution.
   - Launches each gate command in a dedicated process group (`start_new_session=True`) and terminates the entire group (`SIGKILL`) on timeout so grandchild processes cannot leak or stall CI.
   - Supports `exclusive: true` repos that run serially after the parallel pool drains, isolating latency or resource-sensitive checks.

4. **Shadow HTTP Equivalence Diff & Sanitized Audit Trail (`aekit shadow-diff`, `aekit trail`)**
   - Compares production vs shadow HTTP/JSON routes side by side while ignoring volatile keys (e.g., `timestamp`, `uptime`, `checked_at`) at any nesting depth.
   - Records execution history in append-only TSV files with control-character stripping and formula-prefix neutralization (`=`, `+`, `-`, `@`), plus atomic JSON writes via temp file + `os.replace`.

## Shadow Refactor Cutover Protocol

1. Clone target service into an isolated shadow workspace; leave production untouched.
2. Refactor module boundaries under behavioral parity constraints and enforce `aekit lint-comments --strict`.
3. Verify offline unit tests, `aekit shadow-diff --strict`, and adversarial edge-case probes (timeouts, boundary inputs, invalid types).
4. Append immutable verification evidence via `aekit trail append`.
5. Cut over only after snapshot backup and a green `aekit gates --strict` run across all dependent repositories.

## Consequences

- Teams reuse one CLI (`aekit`) across both LLM agent regression testing (`eval`/`diff`/`lint-context`) and deterministic multi-repo refactoring gates (`gates`/`lint-comments`/`shadow-diff`/`trail`).
- Zero external runtime dependencies are added beyond the existing `httpx`, `pydantic`, and `pyyaml` stack.

## Addendum (`v2.1.0`): API Contract & HTML Bundle Parity Gates

Added two pure-stdlib verification gates to prevent documentation drift and modularization regressions during refactoring:

- **`aekit lint-contracts`**: Diffs documented HTTP endpoints (Markdown tables, JSON, or YAML) against Python (decorator and stdlib handler patterns) and JS/MJS route checks, reporting `missing_from_docs` and `phantom_in_docs`.
- **`aekit check-html-parity`**: Diffs baseline monolithic HTML against modularly assembled candidate HTML for leftover build placeholders (`__INLINE_STYLE__`, `__INLINE_SCRIPT__`, markup/style `{{...}}`), DOM `id` sets, inline `on[a-z]+` handlers, and normalized `/api/...` URLs.
