from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from aekit.cassette import CassetteMode
from aekit.comment_gate import format_comment_gate_markdown, lint_comments
from aekit.context_linter import format_context_lint_markdown, lint_context_directory
from aekit.contract_gate import compare_contracts, format_contract_diff_markdown
from aekit.diff_engine import diff_reports, format_diff_markdown, load_eval_report
from aekit.gate_runner import format_gates_markdown, load_gates_manifest, run_gates_manifest
from aekit.html_bundle_gate import compare_html_bundles, format_html_parity_markdown
from aekit.runner import (
    CassetteWrappedTarget,
    EvalTarget,
    format_eval_markdown,
    load_eval_suite,
    resolve_target,
    run_eval_suite,
)
from aekit.scaffolder import scaffold_agent_project
from aekit.shadow_diff import compare_http_routes, format_shadow_diff_markdown
from aekit.trail import (
    append_tsv_rows,
    format_trail_markdown,
    read_tsv_tail,
    save_json_atomic,
)

GATE_TRAIL_COLUMNS: tuple[str, ...] = (
    "ts",
    "run_id",
    "mode",
    "target",
    "git_sha",
    "passed",
    "failed",
    "pass_rate",
    "duration_sec",
    "status",
)


def _parse_kv_pairs(items: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"Expected KEY=VALUE, got {item!r}")
        key, val = item.split("=", 1)
        parsed[key.strip()] = val.strip()
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aekit",
        description="Zero-Rework AI R&D Collaboration, Multi-Repo Gates, Comment Gate, Shadow Diff & Regression Eval Kit",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_eval = sub.add_parser(
        "eval", help="Run declarative YAML Golden Eval Suite against any Agent target"
    )
    p_eval.add_argument("suite_yaml", help="Path to golden_suite.yaml")
    p_eval.add_argument(
        "--target",
        required=True,
        help="Target spec: 'python:module.path:fn' or 'http(s)://host/v1/query' or 'replay'",
    )
    p_eval.add_argument(
        "--cassette", default=None, help="Optional JSON cassette file for VCR record/replay"
    )
    p_eval.add_argument(
        "--cassette-mode",
        choices=["auto", "record", "replay"],
        default="auto",
        help="Cassette mode when --cassette is provided",
    )
    p_eval.add_argument(
        "--out", default=None, help="Save serialized EvalReport JSON (baseline/candidate)"
    )
    p_eval.add_argument("--strict", action="store_true", help="Exit non-zero if suite gate fails")

    p_diff = sub.add_parser(
        "diff", help="Compare candidate EvalReport against locked baseline snapshot"
    )
    p_diff.add_argument("baseline_json", help="Path to locked baseline EvalReport JSON")
    p_diff.add_argument("candidate_json", help="Path to new candidate EvalReport JSON")
    p_diff.add_argument("--allow-regressions", type=int, default=0)
    p_diff.add_argument("--max-p95-delta-ms", type=float, default=None)
    p_diff.add_argument("--min-kv-delta", type=float, default=None)
    p_diff.add_argument("--fail-on-regression", action="store_true")

    p_lint = sub.add_parser(
        "lint-context",
        help="Audit AGENTS.md / SKILL.md / system prompts for token bloat and KV Prefix Cache breakers",
    )
    p_lint.add_argument("root_dir", default=".", nargs="?")
    p_lint.add_argument("--max-always-loaded-tokens", type=int, default=4000)
    p_lint.add_argument("--max-skill-tokens", type=int, default=3500)
    p_lint.add_argument("--strict", action="store_true", help="Exit non-zero on ERROR findings")

    p_scaf = sub.add_parser(
        "scaffold",
        help="Generate a convention-compliant AI Agent starter repo (AGENTS.md, RFC, Skill, Eval CI)",
    )
    p_scaf.add_argument("--name", required=True, help="New AI Agent project name")
    p_scaf.add_argument("--out", required=True, help="Output directory")

    p_comments = sub.add_parser(
        "lint-comments",
        help="Enforce zero-comment (and optional zero-docstring) policy on Python/JS/MJS files",
    )
    p_comments.add_argument("targets", nargs="*", default=["."])
    p_comments.add_argument(
        "--extensions",
        default=".py,.js,.mjs",
        help="Comma-separated file extensions (default: .py,.js,.mjs)",
    )
    p_comments.add_argument("--allow-docstrings", action="store_true")
    p_comments.add_argument("--no-allow-shebang", action="store_true")
    p_comments.add_argument("--strict", action="store_true", help="Exit non-zero on violations")

    p_gates = sub.add_parser(
        "gates",
        help="Run multi-repo quality gates with process-group timeout isolation and exclusive serial mode",
    )
    p_gates.add_argument("manifest_path", help="Path to gates manifest (YAML or JSON)")
    p_gates.add_argument("--workers", type=int, default=4)
    p_gates.add_argument("--only", default="", help="Comma-separated repo names to run")
    p_gates.add_argument("--fast", action="store_true", help="Skip gates marked slow: true")
    p_gates.add_argument("--out", default=None, help="Write JSON report atomically")
    p_gates.add_argument("--record-tsv", default=None, help="Append run rows to TSV audit trail")
    p_gates.add_argument("--strict", action="store_true", help="Exit non-zero if any gate fails")

    p_shadow = sub.add_parser(
        "shadow-diff",
        help="Compare production vs shadow HTTP/JSON endpoints for structural equivalence",
    )
    p_shadow.add_argument("--prod", required=True, help="Production base URL")
    p_shadow.add_argument("--shadow", required=True, help="Shadow base URL")
    p_shadow.add_argument("--paths", nargs="+", required=True, help="Relative routes to compare")
    p_shadow.add_argument(
        "--ignore-keys",
        nargs="*",
        default=None,
        help="Volatile JSON keys to ignore at any nesting depth",
    )
    p_shadow.add_argument(
        "--header",
        action="append",
        default=[],
        help="Extra HTTP header in KEY=VALUE form (repeatable)",
    )
    p_shadow.add_argument("--timeout", type=float, default=15.0)
    p_shadow.add_argument("--strict", action="store_true", help="Exit non-zero on any diff")

    p_trail = sub.add_parser(
        "trail", help="Append or inspect sanitized append-only TSV audit trails"
    )
    trail_sub = p_trail.add_subparsers(dest="trail_command", required=True)

    p_trail_append = trail_sub.add_parser("append", help="Append one sanitized row to TSV trail")
    p_trail_append.add_argument("tsv_path", help="Target TSV file path")
    p_trail_append.add_argument("--columns", required=True, help="Comma-separated column names")
    p_trail_append.add_argument(
        "--field",
        action="append",
        default=[],
        help="Row value in COLUMN=VALUE form (repeatable)",
    )

    p_trail_show = trail_sub.add_parser("show", help="Render recent rows from a TSV trail")
    p_trail_show.add_argument("tsv_path", help="Target TSV file path")
    p_trail_show.add_argument("--tail", type=int, default=20)

    p_contracts = sub.add_parser(
        "lint-contracts",
        help="Check documented HTTP API contracts against Python/JS source implementations",
    )
    p_contracts.add_argument("contracts_file", help="Path to Markdown, JSON, or YAML contract file")
    p_contracts.add_argument(
        "--source",
        action="append",
        required=True,
        help="Source file or directory to scan (repeatable)",
    )
    p_contracts.add_argument(
        "--strict", action="store_true", help="Exit non-zero on contract drift"
    )
    p_contracts.add_argument("--json", action="store_true", help="Emit JSON report output")

    p_html = sub.add_parser(
        "check-html-parity",
        help="Compare baseline monolithic HTML vs candidate modularly assembled HTML",
    )
    p_html.add_argument("baseline_html", help="Path to baseline HTML file")
    p_html.add_argument("candidate_html", help="Path to candidate HTML file")
    p_html.add_argument("--strict", action="store_true", help="Exit non-zero on parity drift")
    p_html.add_argument("--json", action="store_true", help="Emit JSON report output")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "eval":
        suite = load_eval_suite(args.suite_yaml)
        inner: EvalTarget | None = None if args.target == "replay" else resolve_target(args.target)
        target: EvalTarget
        if args.cassette:
            mode: CassetteMode = args.cassette_mode
            target = CassetteWrappedTarget(inner, args.cassette, mode=mode)
        else:
            if inner is None:
                raise ValueError("--cassette is required when --target replay is used")
            target = inner

        report = run_eval_suite(suite, target)
        print(format_eval_markdown(report))
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return 1 if (args.strict and not report.suite_gate_passed) else 0

    if args.command == "diff":
        base = load_eval_report(args.baseline_json)
        cand = load_eval_report(args.candidate_json)
        diff = diff_reports(
            base,
            cand,
            allow_regressions=args.allow_regressions,
            max_p95_delta_ms=args.max_p95_delta_ms,
            min_kv_delta=args.min_kv_delta,
        )
        print(format_diff_markdown(diff))
        return 1 if (args.fail_on_regression and not diff.passed_gate) else 0

    if args.command == "lint-context":
        lint_report = lint_context_directory(
            args.root_dir,
            max_always_loaded_tokens=args.max_always_loaded_tokens,
            max_single_skill_tokens=args.max_skill_tokens,
        )
        print(format_context_lint_markdown(lint_report))
        return 1 if (args.strict and not lint_report.ok) else 0

    if args.command == "scaffold":
        files = scaffold_agent_project(args.name, args.out)
        print(f"Scaffolded {len(files)} files into {Path(args.out).resolve()}:")
        for f in files:
            print(f"  - {f}")
        return 0

    if args.command == "lint-comments":
        exts = tuple(e.strip() for e in args.extensions.split(",") if e.strip())
        c_report = lint_comments(
            args.targets,
            extensions=exts,
            allow_shebang=not args.no_allow_shebang,
            allow_docstrings=args.allow_docstrings,
        )
        print(format_comment_gate_markdown(c_report))
        return 1 if (args.strict and not c_report.ok) else 0

    if args.command == "gates":
        manifest = load_gates_manifest(args.manifest_path)
        only = {name.strip() for name in args.only.split(",") if name.strip()} or None
        g_report = run_gates_manifest(
            manifest,
            workers=args.workers,
            only=only,
            fast=args.fast,
        )
        print(format_gates_markdown(g_report))
        if args.out:
            save_json_atomic(args.out, g_report.model_dump(mode="json"))
        if args.record_tsv:
            ts = datetime.now(UTC).isoformat()
            run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            mode_name = "fast" if args.fast else "full"
            rows = []
            for repo in g_report.repos:
                passed = sum(1 for g in repo.gates if g.passed)
                failed = len(repo.gates) - passed
                rate = round(passed / len(repo.gates), 4) if repo.gates else 1.0
                rows.append(
                    {
                        "ts": ts,
                        "run_id": run_id,
                        "mode": mode_name,
                        "target": repo.name,
                        "git_sha": repo.git_sha,
                        "passed": passed,
                        "failed": failed,
                        "pass_rate": rate,
                        "duration_sec": repo.duration_sec,
                        "status": "PASS" if repo.passed else "FAIL",
                    }
                )
            append_tsv_rows(args.record_tsv, GATE_TRAIL_COLUMNS, rows)
        return 1 if (args.strict and not g_report.all_passed) else 0

    if args.command == "shadow-diff":
        ignore = set(args.ignore_keys) if args.ignore_keys is not None else None
        headers = _parse_kv_pairs(args.header)
        s_report = compare_http_routes(
            args.prod,
            args.shadow,
            args.paths,
            ignore_keys=ignore,
            headers=headers,
            timeout_sec=args.timeout,
        )
        print(format_shadow_diff_markdown(s_report))
        return 1 if (args.strict and not s_report.ok) else 0

    if args.command == "trail":
        if args.trail_command == "append":
            cols = [c.strip() for c in args.columns.split(",") if c.strip()]
            fields = _parse_kv_pairs(args.field)
            append_tsv_rows(args.tsv_path, cols, [fields])
            print(f"Appended 1 row to {args.tsv_path}")
            return 0
        if args.trail_command == "show":
            records = read_tsv_tail(args.tsv_path, tail=args.tail)
            print(format_trail_markdown(records))
            return 0

    if args.command == "lint-contracts":
        contract_report = compare_contracts(args.contracts_file, args.source)
        if args.json:
            print(json.dumps(contract_report.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(format_contract_diff_markdown(contract_report))
        return 1 if (args.strict and not contract_report.passed) else 0

    if args.command == "check-html-parity":
        html_report = compare_html_bundles(args.baseline_html, args.candidate_html)
        if args.json:
            print(json.dumps(html_report.to_dict(), indent=2, ensure_ascii=False))
        else:
            print(format_html_parity_markdown(html_report))
        return 1 if (args.strict and not html_report.passed) else 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
