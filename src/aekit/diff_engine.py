from __future__ import annotations

import json
from pathlib import Path

from aekit.models import CaseFlip, EvalReport, RegressionDiff


def load_eval_report(path: Path | str) -> EvalReport:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return EvalReport.model_validate(raw)


def diff_reports(
    baseline: EvalReport,
    candidate: EvalReport,
    *,
    allow_regressions: int = 0,
    max_p95_delta_ms: float | None = None,
    min_kv_delta: float | None = None,
) -> RegressionDiff:
    """Compare candidate EvalReport against locked baseline snapshot to catch regressions in PR CI."""
    base_map = {c.case_id: c for c in baseline.cases}
    cand_map = {c.case_id: c for c in candidate.cases}

    regressions: list[CaseFlip] = []
    improvements: list[CaseFlip] = []

    for cid, base_case in base_map.items():
        cand_case = cand_map.get(cid)
        if cand_case is None:
            regressions.append(
                CaseFlip(
                    case_id=cid,
                    category=base_case.category,
                    direction="REGRESSION",
                    baseline_passed=base_case.passed,
                    candidate_passed=False,
                    candidate_failures=["case_missing_in_candidate"],
                )
            )
            continue

        if base_case.passed and not cand_case.passed:
            failures = [f"{ck.grader}: {ck.detail}" for ck in cand_case.checks if not ck.passed]
            regressions.append(
                CaseFlip(
                    case_id=cid,
                    category=cand_case.category,
                    direction="REGRESSION",
                    baseline_passed=True,
                    candidate_passed=False,
                    candidate_failures=failures,
                )
            )
        elif not base_case.passed and cand_case.passed:
            improvements.append(
                CaseFlip(
                    case_id=cid,
                    category=cand_case.category,
                    direction="IMPROVEMENT",
                    baseline_passed=False,
                    candidate_passed=True,
                )
            )

    pass_delta = round(candidate.pass_rate - baseline.pass_rate, 4)
    sec_delta = round(candidate.security_pass_rate - baseline.security_pass_rate, 4)
    p95_delta = round(candidate.p95_latency_ms - baseline.p95_latency_ms, 3)
    kv_delta = round(candidate.kv_cache_token_rate - baseline.kv_cache_token_rate, 4)

    gate_failures: list[str] = []
    if len(regressions) > allow_regressions:
        gate_failures.append(
            f"Found {len(regressions)} PASS->FAIL regression(s) (allowed={allow_regressions})"
        )
    if sec_delta < 0:
        gate_failures.append(f"Security/ACL refusal rate dropped by {sec_delta * 100:.1f}pp")
    if max_p95_delta_ms is not None and p95_delta > max_p95_delta_ms:
        gate_failures.append(
            f"P95 latency regressed by +{p95_delta:.2f}ms (budget +{max_p95_delta_ms:.2f}ms)"
        )
    if min_kv_delta is not None and kv_delta < min_kv_delta:
        gate_failures.append(
            f"KV Prefix Cache hit rate dropped by {kv_delta * 100:.1f}pp "
            f"(floor {min_kv_delta * 100:.1f}pp)"
        )

    return RegressionDiff(
        suite_id=candidate.suite_id,
        baseline_target=baseline.target_name,
        candidate_target=candidate.target_name,
        passed_gate=not gate_failures,
        pass_rate_delta=pass_delta,
        security_rate_delta=sec_delta,
        p95_latency_delta_ms=p95_delta,
        kv_cache_rate_delta=kv_delta,
        regressions=regressions,
        improvements=improvements,
        gate_failures=gate_failures,
    )


def format_diff_markdown(diff: RegressionDiff) -> str:
    verdict = "MERGE ALLOWED (PASS)" if diff.passed_gate else "MERGE BLOCKED (REGRESSION)"
    lines = [
        f"## PR Regression Diff Gate — `{diff.suite_id}` · **{verdict}**",
        "",
        "| Metric | Delta (Candidate vs Baseline) |",
        "| --- | --- |",
        f"| Pass Rate Delta | `{diff.pass_rate_delta * 100:+.1f} pp` |",
        f"| Security / ACL Gate Delta | `{diff.security_rate_delta * 100:+.1f} pp` |",
        f"| P95 Latency Delta | `{diff.p95_latency_delta_ms:+.2f} ms` |",
        f"| KV Prefix Cache Hit Delta | `{diff.kv_cache_rate_delta * 100:+.1f} pp` |",
        f"| Case Flips | **Regressions: `{len(diff.regressions)}`** · Improvements: `{len(diff.improvements)}` |",
        "",
    ]
    if diff.gate_failures:
        lines.append("### Blocking Gate Violations")
        for msg in diff.gate_failures:
            lines.append(f"- {msg}")
        lines.append("")

    if diff.regressions:
        lines.extend(
            [
                "### Regressed Cases (`PASS -> FAIL`)",
                "",
                "| Case ID | Category | Failure Details |",
                "| --- | --- | --- |",
            ]
        )
        for reg in diff.regressions:
            lines.append(
                f"| `{reg.case_id}` | `{reg.category}` | {'; '.join(reg.candidate_failures)} |"
            )
    return "\n".join(lines)
