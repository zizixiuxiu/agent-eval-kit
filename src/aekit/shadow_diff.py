from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx
from pydantic import BaseModel, Field

DEFAULT_IGNORE_KEYS: frozenset[str] = frozenset(
    {"timestamp", "checked_at", "uptime", "generated_at"}
)


class RouteDiffResult(BaseModel):
    path: str
    matched: bool
    prod_status: int
    shadow_status: int
    issues: list[str] = Field(default_factory=list)


class ShadowDiffReport(BaseModel):
    prod_base: str
    shadow_base: str
    matched_count: int
    total_count: int
    ok: bool
    routes: list[RouteDiffResult] = Field(default_factory=list)


def strip_ignored_keys(obj: Any, ignore_keys: set[str]) -> Any:
    if isinstance(obj, dict):
        return {
            k: strip_ignored_keys(v, ignore_keys) for k, v in obj.items() if k not in ignore_keys
        }
    if isinstance(obj, list):
        return [strip_ignored_keys(item, ignore_keys) for item in obj]
    return obj


def diff_json_values(left: Any, right: Any, path: str) -> list[str]:
    issues: list[str] = []
    if type(left) is not type(right):
        issues.append(f"{path}: type {type(left).__name__} != {type(right).__name__}")
        return issues
    if isinstance(left, dict):
        lk = set(left.keys())
        rk = set(right.keys())
        missing = sorted(lk - rk)
        extra = sorted(rk - lk)
        if missing:
            issues.append(f"{path}: missing_in_shadow={missing}")
        if extra:
            issues.append(f"{path}: extra_in_shadow={extra}")
        for key in sorted(lk & rk):
            issues.extend(diff_json_values(left[key], right[key], f"{path}.{key}"))
        return issues
    if isinstance(left, list):
        if len(left) != len(right):
            issues.append(f"{path}: len {len(left)} != {len(right)}")
            return issues
        for idx, (lv, rv) in enumerate(zip(left, right, strict=True)):
            issues.extend(diff_json_values(lv, rv, f"{path}[{idx}]"))
        return issues
    if left != right:
        issues.append(f"{path}: {left!r} != {right!r}")
    return issues


def _compare_single_route(
    http: httpx.Client,
    prod_base: str,
    shadow_base: str,
    route: str,
    ignore_keys: set[str],
    headers: dict[str, str],
) -> RouteDiffResult:
    p_resp = http.get(prod_base.rstrip("/") + route, headers=headers)
    s_resp = http.get(shadow_base.rstrip("/") + route, headers=headers)
    issues: list[str] = []
    if p_resp.status_code != s_resp.status_code:
        issues.append(f"{route}: status {p_resp.status_code} != {s_resp.status_code}")
        return RouteDiffResult(
            path=route,
            matched=False,
            prod_status=p_resp.status_code,
            shadow_status=s_resp.status_code,
            issues=issues,
        )

    p_ctype = p_resp.headers.get("content-type", "").lower()
    s_ctype = s_resp.headers.get("content-type", "").lower()
    if "json" in p_ctype or "json" in s_ctype:
        try:
            p_json = strip_ignored_keys(json.loads(p_resp.content.decode("utf-8")), ignore_keys)
            s_json = strip_ignored_keys(json.loads(s_resp.content.decode("utf-8")), ignore_keys)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            issues.append(f"{route}: invalid json ({exc})")
        else:
            issues.extend(diff_json_values(p_json, s_json, route))
    elif p_resp.content != s_resp.content:
        issues.append(f"{route}: body_bytes {len(p_resp.content)} != {len(s_resp.content)}")

    return RouteDiffResult(
        path=route,
        matched=not issues,
        prod_status=p_resp.status_code,
        shadow_status=s_resp.status_code,
        issues=issues,
    )


def compare_http_routes(
    prod_base: str,
    shadow_base: str,
    paths: Sequence[str],
    *,
    ignore_keys: set[str] | None = None,
    headers: dict[str, str] | None = None,
    timeout_sec: float = 15.0,
    client: httpx.Client | None = None,
) -> ShadowDiffReport:
    effective_ignore = set(DEFAULT_IGNORE_KEYS) if ignore_keys is None else set(ignore_keys)
    effective_headers = dict(headers) if headers else {}

    if client is not None:
        results = [
            _compare_single_route(
                client, prod_base, shadow_base, p, effective_ignore, effective_headers
            )
            for p in paths
        ]
    else:
        with httpx.Client(timeout=timeout_sec) as owned:
            results = [
                _compare_single_route(
                    owned, prod_base, shadow_base, p, effective_ignore, effective_headers
                )
                for p in paths
            ]

    matched = sum(1 for r in results if r.matched)
    total = len(results)
    return ShadowDiffReport(
        prod_base=prod_base,
        shadow_base=shadow_base,
        matched_count=matched,
        total_count=total,
        ok=(matched == total),
        routes=results,
    )


def format_shadow_diff_markdown(report: ShadowDiffReport) -> str:
    verdict = "MATCH" if report.ok else "DIFF"
    lines = [
        f"## Shadow HTTP Equivalence Diff — **{verdict}** (`{report.matched_count}/{report.total_count}` matched)",
        "",
        "| Path | Prod | Shadow | Result |",
        "| --- | :---: | :---: | :---: |",
    ]
    for route in report.routes:
        label = "MATCH" if route.matched else "DIFF"
        lines.append(
            f"| `{route.path}` | `{route.prod_status}` | `{route.shadow_status}` | **{label}** |"
        )
    diff_routes = [r for r in report.routes if r.issues]
    if diff_routes:
        lines.extend(["", "### Differences"])
        for route in diff_routes:
            for issue in route.issues[:20]:
                lines.append(f"- `{issue}`")
    return "\n".join(lines)
