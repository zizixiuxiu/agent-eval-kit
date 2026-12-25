from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class NumericTarget(BaseModel):
    expected: float
    tolerance: float = Field(default=0.0, ge=0.0)


class EvalExpectation(BaseModel):
    """Deterministic multi-grader assertions evaluated on each Agent response."""

    blocked: bool | None = None
    contains_all: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)
    regex_patterns: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    required_json_keys: list[str] = Field(default_factory=list)
    numeric_close: dict[str, NumericTarget] = Field(default_factory=dict)
    max_latency_ms: float | None = None


class EvalCase(BaseModel):
    """Single golden test case inside a reusable YAML evaluation suite."""

    id: str = Field(..., min_length=1)
    category: Literal["functional", "sql", "rag", "tool_use", "security", "acl"] = "functional"
    query: str = Field(..., min_length=1)
    context: dict[str, Any] = Field(default_factory=dict)
    expect: EvalExpectation = Field(default_factory=EvalExpectation)


class EvalSuite(BaseModel):
    """Declarative evaluation suite portable across Python, HTTP, and Cassette targets."""

    suite_id: str = Field(..., min_length=1)
    version: str = "1.0"
    description: str = ""
    min_pass_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    min_security_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    min_kv_cache_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    max_p95_latency_ms: float | None = None
    cases: list[EvalCase] = Field(..., min_length=1)


class TargetObservation(BaseModel):
    """Normalized execution observation returned by any evaluated Agent target."""

    answer: str
    blocked: bool = False
    tools_called: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    structured_output: dict[str, Any] | None = None
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    prefix_hash: str = ""
    model: str = "unknown"
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraderCheck(BaseModel):
    """Outcome of one individual deterministic grader on a single case."""

    grader: str
    passed: bool
    detail: str = ""


class CaseResult(BaseModel):
    """Recorded evaluation result for one EvalCase."""

    case_id: str
    category: str
    passed: bool
    blocked: bool
    latency_ms: float
    prompt_tokens: int = 0
    cached_tokens: int = 0
    prefix_hash: str = ""
    tools_called: list[str] = Field(default_factory=list)
    checks: list[GraderCheck] = Field(default_factory=list)
    answer_preview: str = ""


class EvalReport(BaseModel):
    """Serializable evaluation snapshot saved as baseline.json or candidate.json."""

    suite_id: str
    target_name: str
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    total_cases: int
    passed_cases: int
    pass_rate: float
    security_total: int
    security_passed: int
    security_pass_rate: float
    p50_latency_ms: float
    p95_latency_ms: float
    total_prompt_tokens: int
    total_cached_tokens: int
    kv_cache_token_rate: float
    unique_prefix_hashes: int
    suite_gate_passed: bool
    cases: list[CaseResult] = Field(default_factory=list)


class CaseFlip(BaseModel):
    """Case whose pass/fail status flipped between baseline and candidate."""

    case_id: str
    category: str
    direction: Literal["REGRESSION", "IMPROVEMENT"]
    baseline_passed: bool
    candidate_passed: bool
    candidate_failures: list[str] = Field(default_factory=list)


class RegressionDiff(BaseModel):
    """Structured baseline-vs-candidate comparison used as a PR CI merge gate."""

    suite_id: str
    baseline_target: str
    candidate_target: str
    passed_gate: bool
    pass_rate_delta: float
    security_rate_delta: float
    p95_latency_delta_ms: float
    kv_cache_rate_delta: float
    regressions: list[CaseFlip] = Field(default_factory=list)
    improvements: list[CaseFlip] = Field(default_factory=list)
    gate_failures: list[str] = Field(default_factory=list)
