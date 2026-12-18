from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml

SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "dist",
        "build",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
    }
)

_KV_BREAKER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "dynamic_timestamp_in_prefix",
        re.compile(
            r"(\{\{\s*(now|today|current_date|current_time|timestamp)\s*\}\}|"
            r"datetime\.now\(|date\.today\(\)|time\.time\(\))",
            re.IGNORECASE,
        ),
    ),
    (
        "random_uuid_in_prefix",
        re.compile(r"(\{\{\s*(uuid|trace_id|request_id)\s*\}\}|uuid\.uuid4\(\))", re.IGNORECASE),
    ),
)

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)


@dataclass(frozen=True)
class ContextFinding:
    severity: Literal["ERROR", "WARN"]
    code: str
    file: str
    message: str


@dataclass(frozen=True)
class ContextFileMetric:
    file: str
    kind: Literal["always_loaded", "skill", "prompt"]
    est_tokens: int


@dataclass(frozen=True)
class ContextLintReport:
    root_name: str
    ok: bool
    always_loaded_tokens: int
    max_always_loaded_tokens: int
    files_scanned: list[ContextFileMetric] = field(default_factory=list)
    findings: list[ContextFinding] = field(default_factory=list)


def estimate_tokens(text: str) -> int:
    """Fast bilingual token estimator (~1.5 chars/token for CJK, ~4 chars/token for ASCII)."""
    cjk_chars = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other_chars = len(text) - cjk_chars
    return max(1, int(cjk_chars / 1.5 + other_chars / 4.0)) if text.strip() else 0


def _check_skill_frontmatter(rel_path: str, text: str) -> list[ContextFinding]:
    findings: list[ContextFinding] = []
    match = _FRONTMATTER_RE.match(text)
    if not match:
        findings.append(
            ContextFinding(
                severity="ERROR",
                code="SKILL_MISSING_FRONTMATTER",
                file=rel_path,
                message="SKILL.md must start with YAML frontmatter defining 'name' and 'description'.",
            )
        )
        return findings

    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        findings.append(
            ContextFinding(
                severity="ERROR",
                code="SKILL_INVALID_YAML",
                file=rel_path,
                message=f"Invalid YAML frontmatter: {exc}",
            )
        )
        return findings

    if not isinstance(meta, dict) or not meta.get("name") or not meta.get("description"):
        findings.append(
            ContextFinding(
                severity="ERROR",
                code="SKILL_INCOMPLETE_METADATA",
                file=rel_path,
                message="SKILL.md frontmatter must include non-empty 'name' and 'description'.",
            )
        )
    return findings


def lint_context_directory(
    root_dir: Path | str,
    *,
    max_always_loaded_tokens: int = 4000,
    max_single_skill_tokens: int = 3500,
) -> ContextLintReport:
    """Audit AGENTS.md / CLAUDE.md / SKILL.md / system prompts for token bloat and KV cache breakers."""
    root = Path(root_dir).resolve()
    metrics: list[ContextFileMetric] = []
    findings: list[ContextFinding] = []
    always_loaded_tokens = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in SKIP_DIRS]
        for fname in sorted(filenames):
            path = Path(dirpath) / fname
            rel = path.relative_to(root).as_posix()
            lower_name = fname.lower()
            parts_lower = [p.lower() for p in path.relative_to(root).parts]

            kind: Literal["always_loaded", "skill", "prompt"] | None = None
            if lower_name in {"agents.md", "claude.md", "cursorrules", ".cursorrules"}:
                kind = "always_loaded"
            elif lower_name == "skill.md":
                kind = "skill"
            elif "prompts" in parts_lower and path.suffix.lower() in {".md", ".txt", ".j2"}:
                kind = "prompt"

            if kind is None:
                continue

            text = path.read_text(encoding="utf-8", errors="ignore")
            tokens = estimate_tokens(text)
            metrics.append(ContextFileMetric(file=rel, kind=kind, est_tokens=tokens))

            if kind == "always_loaded":
                always_loaded_tokens += tokens

            if kind == "skill":
                findings.extend(_check_skill_frontmatter(rel, text))
                if tokens > max_single_skill_tokens:
                    findings.append(
                        ContextFinding(
                            severity="WARN",
                            code="SKILL_TOKEN_BLOAT",
                            file=rel,
                            message=(
                                f"SKILL.md is ~{tokens} tokens (recommended <= {max_single_skill_tokens}). "
                                "Move verbose examples into references/ for progressive disclosure."
                            ),
                        )
                    )

            if kind in ("always_loaded", "prompt"):
                for rule_code, rx in _KV_BREAKER_PATTERNS:
                    if rx.search(text):
                        findings.append(
                            ContextFinding(
                                severity="ERROR",
                                code=f"KV_PREFIX_{rule_code.upper()}",
                                file=rel,
                                message=(
                                    f"Static context file contains dynamic expression ({rule_code}) "
                                    "which invalidates provider KV Prefix Cache on every request."
                                ),
                            )
                        )

    if always_loaded_tokens > max_always_loaded_tokens:
        findings.append(
            ContextFinding(
                severity="ERROR",
                code="ALWAYS_LOADED_CONTEXT_OVER_BUDGET",
                file=".",
                message=(
                    f"Always-loaded rules total ~{always_loaded_tokens} tokens "
                    f"(budget <= {max_always_loaded_tokens}). Trim rules or split into on-demand skills."
                ),
            )
        )

    errors = [f for f in findings if f.severity == "ERROR"]
    return ContextLintReport(
        root_name=root.name,
        ok=not errors,
        always_loaded_tokens=always_loaded_tokens,
        max_always_loaded_tokens=max_always_loaded_tokens,
        files_scanned=metrics,
        findings=findings,
    )


def format_context_lint_markdown(report: ContextLintReport) -> str:
    verdict = "PASS" if report.ok else "FAIL"
    lines = [
        f"## Context Tax & KV Prefix Hygiene Audit — `{report.root_name}` ({verdict})",
        "",
        f"- Files Scanned: `{len(report.files_scanned)}`",
        f"- Always-Loaded Instruction Tax: **`~{report.always_loaded_tokens}` tokens** "
        f"(budget `<= {report.max_always_loaded_tokens}`)",
        "",
    ]
    if report.files_scanned:
        lines.extend(["| File | Kind | Est. Tokens |", "| --- | --- | :---: |"])
        for m in report.files_scanned:
            lines.append(f"| `{m.file}` | `{m.kind}` | `~{m.est_tokens}` |")
        lines.append("")

    if not report.findings:
        lines.append(
            "Zero KV Prefix Cache breakers, frontmatter errors, or context budget violations found."
        )
        return "\n".join(lines)

    lines.extend(["| Severity | Code | File | Message |", "| :---: | --- | --- | --- |"])
    for f in report.findings:
        lines.append(f"| **{f.severity}** | `{f.code}` | `{f.file}` | {f.message} |")
    return "\n".join(lines)
