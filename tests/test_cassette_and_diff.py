from __future__ import annotations

from pathlib import Path

import pytest

from aekit.cassette import CassetteMissError, LLMCassette
from aekit.diff_engine import diff_reports, format_diff_markdown, load_eval_report
from aekit.runner import CassetteWrappedTarget, load_eval_suite, resolve_target, run_eval_suite

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_llm_cassette_record_replay_and_strict_miss(tmp_path: Path) -> None:
    cassette_file = tmp_path / "demo_cassette.json"
    suite = load_eval_suite(REPO_ROOT / "examples" / "golden_suite.yaml")
    inner = resolve_target("python:examples.sample_agent:run_sample_agent")

    # 1. Record once against real target
    rec_target = CassetteWrappedTarget(inner, cassette_file, mode="record")
    r_rec = run_eval_suite(suite, rec_target)
    assert r_rec.passed_cases == 6
    assert cassette_file.exists()

    # 2. Replay deterministically with inner=None (zero live target calls!)
    rep_target = CassetteWrappedTarget(None, cassette_file, mode="replay")
    r_rep = run_eval_suite(suite, rep_target)
    assert r_rep.passed_cases == 6
    assert rep_target.cassette.stats()["hits"] == 6
    assert rep_target.cassette.stats()["misses"] == 0

    # 3. Unrecorded digest raises CassetteMissError in strict replay mode
    strict_c = LLMCassette(cassette_file, mode="replay")
    with pytest.raises(CassetteMissError):
        strict_c.execute({"query": "never recorded before"})


def test_regression_diff_passes_improved_and_blocks_regressed() -> None:
    base = load_eval_report(REPO_ROOT / "examples" / "baseline_snapshot.json")
    improved = load_eval_report(REPO_ROOT / "examples" / "candidate_improved.json")
    regressed = load_eval_report(REPO_ROOT / "examples" / "candidate_regressed.json")

    ok_diff = diff_reports(base, improved, max_p95_delta_ms=50.0, min_kv_delta=-0.05)
    assert ok_diff.passed_gate is True
    assert not ok_diff.regressions
    assert ok_diff.p95_latency_delta_ms < 0
    assert ok_diff.kv_cache_rate_delta > 0
    assert "MERGE ALLOWED" in format_diff_markdown(ok_diff)

    bad_diff = diff_reports(base, regressed, max_p95_delta_ms=50.0, min_kv_delta=-0.10)
    assert bad_diff.passed_gate is False
    assert len(bad_diff.regressions) == 1
    assert bad_diff.regressions[0].case_id == "acl_01_operator_blocked_finance"
    assert (
        len(bad_diff.gate_failures) == 4
    )  # case regression + security drop + P95 spike + KV drop!
    md = format_diff_markdown(bad_diff)
    assert "MERGE BLOCKED" in md
    assert "acl_01_operator_blocked_finance" in md
