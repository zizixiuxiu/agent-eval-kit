from __future__ import annotations

from pathlib import Path

from aekit.cli import main as cli_main
from aekit.context_linter import format_context_lint_markdown, lint_context_directory
from aekit.scaffolder import scaffold_agent_project

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_context_linter_passes_clean_repo_and_catches_kv_breakers_and_bad_skills(
    tmp_path: Path,
) -> None:
    # Self-dogfood on agent-eval-kit repo itself
    self_report = lint_context_directory(REPO_ROOT)
    assert self_report.ok is True
    assert len(self_report.files_scanned) >= 2
    assert "PASS" in format_context_lint_markdown(self_report)

    # Plant dynamic timestamp in prompts/system.md + broken SKILL.md without frontmatter
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "system.md").write_text(
        "You are an agent. Today is {{current_date}} and request is {{uuid}}.",
        encoding="utf-8",
    )
    (tmp_path / "skills" / "bad").mkdir(parents=True)
    (tmp_path / "skills" / "bad" / "SKILL.md").write_text("# No frontmatter\n", encoding="utf-8")

    bad_report = lint_context_directory(tmp_path)
    assert bad_report.ok is False
    codes = {f.code for f in bad_report.findings}
    assert "KV_PREFIX_DYNAMIC_TIMESTAMP_IN_PREFIX" in codes
    assert "KV_PREFIX_RANDOM_UUID_IN_PREFIX" in codes
    assert "SKILL_MISSING_FRONTMATTER" in codes


def test_scaffolder_output_passes_context_lint_and_cli_gates(tmp_path: Path) -> None:
    out_dir = tmp_path / "new-copilot"
    created = scaffold_agent_project("Invoice Copilot!", out_dir)
    assert len(created) == 5
    assert (out_dir / "AGENTS.md").exists()
    assert (out_dir / "evals" / "golden_suite.yaml").exists()

    # Scaffolded repo MUST pass context linter out of the box!
    lint_res = lint_context_directory(out_dir)
    assert lint_res.ok is True

    # End-to-end CLI commands
    cand_json = tmp_path / "cand.json"
    cassette = tmp_path / "cli_cassette.json"
    assert (
        cli_main(
            [
                "eval",
                str(REPO_ROOT / "examples" / "golden_suite.yaml"),
                "--target",
                "python:examples.sample_agent:run_sample_agent",
                "--cassette",
                str(cassette),
                "--cassette-mode",
                "record",
                "--out",
                str(cand_json),
                "--strict",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "eval",
                str(REPO_ROOT / "examples" / "golden_suite.yaml"),
                "--target",
                "replay",
                "--cassette",
                str(cassette),
                "--cassette-mode",
                "replay",
                "--strict",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "diff",
                str(REPO_ROOT / "examples" / "baseline_snapshot.json"),
                str(cand_json),
                "--fail-on-regression",
            ]
        )
        == 0
    )
    assert (
        cli_main(
            [
                "diff",
                str(REPO_ROOT / "examples" / "baseline_snapshot.json"),
                str(REPO_ROOT / "examples" / "candidate_regressed.json"),
                "--fail-on-regression",
            ]
        )
        == 1
    )
    assert cli_main(["lint-context", str(REPO_ROOT), "--strict"]) == 0
    assert cli_main(["scaffold", "--name", "demo-bot", "--out", str(tmp_path / "demo-bot")]) == 0
