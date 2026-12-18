# Pull Request AI Eval & Governance Checklist

- [ ] **No Re-Testing by "Vibe"**: Attached `aekit diff` Markdown scorecard comparing PR candidate against locked `evals/baseline.json`.
- [ ] **Zero Regressions**: `0` `PASS -> FAIL` case flips and `0` Security/ACL drops.
- [ ] **KV Prefix Stability**: `aekit lint-context . --strict` passes with zero dynamic timestamp/UUID leaks into static prompts.
- [ ] **Cassette Updated**: If prompt/tool schemas changed intentionally, refreshed cassette fixtures via `aekit eval --cassette ... --cassette-mode record`.
- [ ] **Clean Desensitization**: Zero real customer IDs, credentials, or production dumps committed.
