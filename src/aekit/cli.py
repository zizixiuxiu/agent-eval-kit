from __future__ import annotations

import argparse
import sys
from pathlib import Path

from aekit.cassette import CassetteMode
from aekit.context_linter import format_context_lint_markdown, lint_context_directory
from aekit.diff_engine import diff_reports, format_diff_markdown, load_eval_report
from aekit.runner import (
    CassetteWrappedTarget,
    EvalTarget,
    format_eval_markdown,
    load_eval_suite,
    resolve_target,
    run_eval_suite,
)
from aekit.scaffolder import scaffold_agent_project


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aekit",
        description="Zero-Rework AI R&D Collaboration, Cassette Replay, Context Linting & Regression Eval Kit",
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

    return 1


if __name__ == "__main__":
    sys.exit(main())
