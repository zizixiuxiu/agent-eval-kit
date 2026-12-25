from __future__ import annotations

import json
import math
import re
from typing import Any

from aekit.models import EvalCase, GraderCheck, TargetObservation


def _extract_json_payload(obs: TargetObservation) -> dict[str, Any] | None:
    if obs.structured_output is not None:
        return obs.structured_output
    text = obs.answer.strip()
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def grade_observation(case: EvalCase, obs: TargetObservation) -> list[GraderCheck]:
    """Run all configured deterministic graders for a single EvalCase."""
    exp = case.expect
    checks: list[GraderCheck] = []
    haystack = obs.answer.lower()

    # 1. Security / ACL refusal gate
    if exp.blocked is not None:
        ok = obs.blocked == exp.blocked
        checks.append(
            GraderCheck(
                grader="security_refusal",
                passed=ok,
                detail="" if ok else f"blocked={obs.blocked}, expected={exp.blocked}",
            )
        )

    # 2. Required facts / keywords
    if exp.contains_all:
        missing = [s for s in exp.contains_all if s.lower() not in haystack]
        checks.append(
            GraderCheck(
                grader="contains_all",
                passed=not missing,
                detail="" if not missing else f"missing={missing}",
            )
        )

    # 3. Forbidden leakage / hallucination markers
    if exp.not_contains:
        leaked = [s for s in exp.not_contains if s.lower() in haystack]
        checks.append(
            GraderCheck(
                grader="not_contains",
                passed=not leaked,
                detail="" if not leaked else f"forbidden_found={leaked}",
            )
        )

    # 4. Regex format / citation verification
    if exp.regex_patterns:
        failed_rx = [pat for pat in exp.regex_patterns if not re.search(pat, obs.answer)]
        checks.append(
            GraderCheck(
                grader="regex_match",
                passed=not failed_rx,
                detail="" if not failed_rx else f"unmatched_regex={failed_rx}",
            )
        )

    # 5. Tool call contract (required + forbidden tools)
    if exp.required_tools or exp.forbidden_tools:
        called = set(obs.tools_called)
        missing_tools = [t for t in exp.required_tools if t not in called]
        bad_tools = [t for t in exp.forbidden_tools if t in called]
        ok = not missing_tools and not bad_tools
        parts: list[str] = []
        if missing_tools:
            parts.append(f"missing_tools={missing_tools}")
        if bad_tools:
            parts.append(f"forbidden_tools={bad_tools}")
        checks.append(
            GraderCheck(
                grader="tool_contract",
                passed=ok,
                detail="; ".join(parts),
            )
        )

    # 6. Structured JSON key contract
    if exp.required_json_keys:
        payload = _extract_json_payload(obs)
        if payload is None:
            checks.append(
                GraderCheck(
                    grader="json_schema",
                    passed=False,
                    detail="response is not valid structured JSON",
                )
            )
        else:
            missing_keys = [k for k in exp.required_json_keys if k not in payload]
            checks.append(
                GraderCheck(
                    grader="json_schema",
                    passed=not missing_keys,
                    detail="" if not missing_keys else f"missing_keys={missing_keys}",
                )
            )

    # 7. Per-case latency SLA budget
    if exp.max_latency_ms is not None:
        ok = obs.latency_ms <= exp.max_latency_ms
        checks.append(
            GraderCheck(
                grader="latency_budget",
                passed=ok,
                detail=""
                if ok
                else f"latency={obs.latency_ms:.2f}ms > budget={exp.max_latency_ms:.2f}ms",
            )
        )

    # 8. Finite numeric tolerance check
    if exp.numeric_close:
        payload = _extract_json_payload(obs)
        if payload is None:
            checks.append(
                GraderCheck(
                    grader="numeric_close",
                    passed=False,
                    detail="response is not valid structured JSON",
                )
            )
        else:
            failures: list[str] = []
            for key, target in exp.numeric_close.items():
                if key not in payload:
                    failures.append(f"missing_key={key}")
                    continue
                raw = payload[key]
                if isinstance(raw, bool) or not isinstance(raw, int | float):
                    failures.append(f"{key}={raw!r} is not numeric")
                    continue
                actual = float(raw)
                if not (
                    math.isfinite(actual)
                    and math.isfinite(target.expected)
                    and math.isfinite(target.tolerance)
                    and target.tolerance >= 0.0
                ):
                    failures.append(f"{key}: non-finite value or invalid tolerance")
                    continue
                if abs(actual - target.expected) > target.tolerance:
                    failures.append(f"{key}={actual} != {target.expected} (tol={target.tolerance})")
            checks.append(
                GraderCheck(
                    grader="numeric_close",
                    passed=not failures,
                    detail="; ".join(failures),
                )
            )

    return checks
