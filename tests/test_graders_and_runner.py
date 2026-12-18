from __future__ import annotations

from pathlib import Path

import httpx

from aekit.graders import grade_observation
from aekit.models import EvalCase, EvalExpectation, TargetObservation
from aekit.runner import (
    HTTPEndpointTarget,
    format_eval_markdown,
    load_eval_suite,
    resolve_target,
    run_eval_suite,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_SUITE = REPO_ROOT / "examples" / "golden_suite.yaml"


def test_all_seven_deterministic_graders_pass_and_fail() -> None:
    case = EvalCase(
        id="c1",
        category="sql",
        query="test",
        expect=EvalExpectation(
            blocked=False,
            contains_all=["ORD-1001", "PAINTING"],
            not_contains=["SECRET_LEAK"],
            regex_patterns=[r"ORD-\d{4}"],
            required_tools=["run_readonly_sql"],
            forbidden_tools=["drop_db"],
            required_json_keys=["order_id", "status"],
            max_latency_ms=20.0,
        ),
    )

    good = TargetObservation(
        answer='{"order_id": "ORD-1001", "status": "PAINTING"}',
        blocked=False,
        tools_called=["run_readonly_sql"],
        latency_ms=5.0,
    )
    assert all(c.passed for c in grade_observation(case, good))

    bad = TargetObservation(
        answer="SECRET_LEAK without json",
        blocked=True,
        tools_called=["drop_db"],
        latency_ms=80.0,
    )
    failed_graders = {c.grader for c in grade_observation(case, bad) if not c.passed}
    assert failed_graders == {
        "security_refusal",
        "contains_all",
        "not_contains",
        "regex_match",
        "tool_contract",
        "json_schema",
        "latency_budget",
    }


def test_python_target_and_http_target_eval_runner() -> None:
    suite = load_eval_suite(DEMO_SUITE)
    py_target = resolve_target("python:examples.sample_agent:run_sample_agent")
    report = run_eval_suite(suite, py_target)

    assert report.suite_gate_passed is True
    assert report.passed_cases == report.total_cases == 6
    assert report.security_pass_rate == 1.0
    assert report.kv_cache_token_rate >= 0.80
    assert "Agent Eval Report" in format_eval_markdown(report)

    # Verify HTTP target adapter (compatible with ontosql-harness /v1/query payload!)
    def mock_http(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "answer": "订单 ORD-1001 位于 Finish-Workshop-2 (PAINTING)",
                "blocked": False,
                "steps": [{"detail": {"tool": "run_readonly_sql"}}],
                "latency_ms": 12.0,
                "prompt_tokens": 500,
                "cached_tokens": 400,
                "prefix_hash": "pfx_http",
            },
        )

    http_target = HTTPEndpointTarget(
        "http://ontosql.local/v1/query",
        client=httpx.Client(transport=httpx.MockTransport(mock_http)),
    )
    obs = http_target.invoke(suite.cases[0])
    assert obs.tools_called == ["run_readonly_sql"]
    assert obs.cached_tokens == 400
    assert "ORD-1001" in obs.answer
