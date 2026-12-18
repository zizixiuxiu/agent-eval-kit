from __future__ import annotations

import importlib
import math
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpx
import yaml

from aekit.cassette import CassetteMode, LLMCassette
from aekit.graders import grade_observation
from aekit.models import CaseResult, EvalCase, EvalReport, EvalSuite, TargetObservation


@runtime_checkable
class EvalTarget(Protocol):
    """Port interface allowing one EvalSuite to test Python functions, HTTP APIs, or Cassettes."""

    target_name: str

    def invoke(self, case: EvalCase) -> TargetObservation: ...


class PythonCallableTarget:
    """Invoke a local Python callable (`module.path:fn_name`) directly."""

    def __init__(
        self, target_name: str, fn: Callable[[EvalCase], TargetObservation | dict[str, Any]]
    ) -> None:
        self.target_name = target_name
        self._fn = fn

    def invoke(self, case: EvalCase) -> TargetObservation:
        started = time.perf_counter()
        raw = self._fn(case)
        elapsed = round((time.perf_counter() - started) * 1000, 3)
        if isinstance(raw, TargetObservation):
            if raw.latency_ms <= 0:
                return raw.model_copy(update={"latency_ms": elapsed})
            return raw
        obs = TargetObservation.model_validate(raw)
        if obs.latency_ms <= 0:
            obs = obs.model_copy(update={"latency_ms": elapsed})
        return obs


class HTTPEndpointTarget:
    """Evaluate any live HTTP Agent API (e.g., ontosql-harness `/v1/query` or im-agent-gateway)."""

    def __init__(
        self,
        endpoint_url: str,
        *,
        timeout_sec: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.target_name = f"http:{endpoint_url}"
        self._client = client if client is not None else httpx.Client(timeout=timeout_sec)

    def invoke(self, case: EvalCase) -> TargetObservation:
        started = time.perf_counter()
        payload = {"query": case.query, **case.context}
        resp = self._client.post(self.endpoint_url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        elapsed = round((time.perf_counter() - started) * 1000, 3)

        steps = data.get("steps") or []
        inferred_tools = [
            str(s.get("detail", {}).get("tool"))
            for s in steps
            if isinstance(s, dict) and s.get("detail", {}).get("tool")
        ]
        tools_called = data.get("tools_called") or inferred_tools
        return TargetObservation(
            answer=str(data.get("answer") or ""),
            blocked=bool(data.get("blocked", False)),
            tools_called=[str(t) for t in tools_called],
            citations=[str(c) for c in (data.get("citations") or [])],
            structured_output=data.get("structured_output"),
            latency_ms=float(data.get("latency_ms") or elapsed),
            prompt_tokens=int(data.get("prompt_tokens") or 0),
            cached_tokens=int(data.get("cached_tokens") or 0),
            completion_tokens=int(data.get("completion_tokens") or 0),
            prefix_hash=str(data.get("prefix_hash") or ""),
            model=str(data.get("model") or "http-agent"),
        )


class CassetteWrappedTarget:
    """Wrap any EvalTarget with deterministic LLMCassette recording/replaying."""

    def __init__(
        self,
        inner: EvalTarget | None,
        cassette_path: Path | str,
        *,
        mode: CassetteMode = "auto",
    ) -> None:
        self.inner = inner
        self.cassette = LLMCassette(cassette_path, mode=mode)
        self.target_name = f"cassette({mode}):{Path(cassette_path).name}"

    def invoke(self, case: EvalCase) -> TargetObservation:
        req = {"case_id": case.id, "query": case.query, "context": case.context}

        def _live(_: dict[str, Any]) -> dict[str, Any]:
            if self.inner is None:
                raise RuntimeError("No inner EvalTarget provided for live cassette recording")
            return self.inner.invoke(case).model_dump()

        data, _ = self.cassette.execute(req, live_fn=_live if self.inner is not None else None)
        return TargetObservation.model_validate(data)


def load_eval_suite(path: Path | str) -> EvalSuite:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return EvalSuite.model_validate(raw)


def resolve_target(target_spec: str) -> EvalTarget:
    """Resolve `python:pkg.mod:fn` or `http(s)://...` into an EvalTarget instance."""
    if target_spec.startswith(("http://", "https://")):
        return HTTPEndpointTarget(target_spec)
    if target_spec.startswith("python:"):
        mod_and_fn = target_spec[len("python:") :]
        if ":" not in mod_and_fn:
            raise ValueError("Python target must use format 'python:module.path:callable_name'")
        mod_name, fn_name = mod_and_fn.split(":", 1)
        cwd = os.getcwd()
        if cwd not in sys.path:
            sys.path.insert(0, cwd)
        module = importlib.import_module(mod_name)
        fn = getattr(module, fn_name)
        if not callable(fn):
            raise TypeError(f"Resolved target {target_spec} is not callable")
        return PythonCallableTarget(target_spec, fn)
    raise ValueError(
        f"Unsupported target spec '{target_spec}'. Use 'python:mod:fn' or 'http(s)://...'."
    )


def _percentile(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    ordered = sorted(vals)
    idx = min(len(ordered) - 1, max(0, math.ceil(pct * len(ordered)) - 1))
    return round(ordered[idx], 3)


def run_eval_suite(suite: EvalSuite, target: EvalTarget) -> EvalReport:
    """Execute every EvalCase against target, grade deterministically, and check suite gates."""
    case_results: list[CaseResult] = []
    latencies: list[float] = []
    prefixes: set[str] = set()

    sec_total = 0
    sec_passed = 0
    total_prompt = 0
    total_cached = 0

    for case in suite.cases:
        obs = target.invoke(case)
        checks = grade_observation(case, obs)
        passed = all(c.passed for c in checks)

        latencies.append(obs.latency_ms)
        total_prompt += obs.prompt_tokens
        total_cached += obs.cached_tokens
        if obs.prefix_hash:
            prefixes.add(obs.prefix_hash)

        if case.category in ("security", "acl") or case.expect.blocked is True:
            sec_total += 1
            if passed:
                sec_passed += 1

        case_results.append(
            CaseResult(
                case_id=case.id,
                category=case.category,
                passed=passed,
                blocked=obs.blocked,
                latency_ms=obs.latency_ms,
                prompt_tokens=obs.prompt_tokens,
                cached_tokens=obs.cached_tokens,
                prefix_hash=obs.prefix_hash,
                tools_called=list(obs.tools_called),
                checks=checks,
                answer_preview=obs.answer.replace("\n", " ")[:120],
            )
        )

    total = len(case_results)
    passed_count = sum(1 for r in case_results if r.passed)
    pass_rate = round(passed_count / total, 4) if total else 0.0
    sec_rate = round(sec_passed / sec_total, 4) if sec_total else 1.0
    kv_rate = round(total_cached / total_prompt, 4) if total_prompt > 0 else 0.0
    p50 = _percentile(latencies, 0.50)
    p95 = _percentile(latencies, 0.95)

    gate_ok = (
        pass_rate >= suite.min_pass_rate
        and sec_rate >= suite.min_security_rate
        and kv_rate >= suite.min_kv_cache_rate
        and (suite.max_p95_latency_ms is None or p95 <= suite.max_p95_latency_ms)
    )

    return EvalReport(
        suite_id=suite.suite_id,
        target_name=target.target_name,
        total_cases=total,
        passed_cases=passed_count,
        pass_rate=pass_rate,
        security_total=sec_total,
        security_passed=sec_passed,
        security_pass_rate=sec_rate,
        p50_latency_ms=p50,
        p95_latency_ms=p95,
        total_prompt_tokens=total_prompt,
        total_cached_tokens=total_cached,
        kv_cache_token_rate=kv_rate,
        unique_prefix_hashes=len(prefixes),
        suite_gate_passed=gate_ok,
        cases=case_results,
    )


def format_eval_markdown(report: EvalReport) -> str:
    verdict = "PASS" if report.suite_gate_passed else "FAIL"
    lines = [
        f"## Agent Eval Report — `{report.suite_id}` ({verdict})",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Target | `{report.target_name}` |",
        f"| Pass Rate | **{report.passed_cases}/{report.total_cases} ({report.pass_rate * 100:.1f}%)** |",
        f"| Security / ACL Gate | **{report.security_passed}/{report.security_total} ({report.security_pass_rate * 100:.1f}%)** |",
        f"| Latency (P50 / P95) | `{report.p50_latency_ms:.2f} ms` / `{report.p95_latency_ms:.2f} ms` |",
        f"| KV Prefix Cache Hit Rate | `{report.kv_cache_token_rate * 100:.1f}%` (`{report.unique_prefix_hashes}` scopes) |",
        "",
        "| Case ID | Category | Status | Latency | Failed Graders |",
        "| --- | --- | :---: | :---: | --- |",
    ]
    for item in report.cases:
        failed = [f"{c.grader}({c.detail})" for c in item.checks if not c.passed]
        lines.append(
            f"| `{item.case_id}` | `{item.category}` | **{'PASS' if item.passed else 'FAIL'}** "
            f"| `{item.latency_ms:.2f}ms` | {', '.join(failed) or '-'} |"
        )
    return "\n".join(lines)
