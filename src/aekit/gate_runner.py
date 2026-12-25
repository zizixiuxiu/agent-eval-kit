from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

DEFAULT_TAIL_LIMIT = 1500


class GateSpec(BaseModel):
    id: str = Field(..., min_length=1)
    kind: str = "test"
    cmd: str = Field(..., min_length=1)
    timeout_sec: int = Field(default=120, ge=1)
    env: dict[str, str] = Field(default_factory=dict)
    slow: bool = False


class RepoGateSpec(BaseModel):
    name: str = Field(..., min_length=1)
    cwd: str = Field(..., min_length=1)
    group: str = "default"
    exclusive: bool = False
    gates: list[GateSpec] = Field(default_factory=list)


class GatesManifest(BaseModel):
    version: str = "1.0"
    repos: list[RepoGateSpec] = Field(default_factory=list)


class GateRunResult(BaseModel):
    repo: str
    gate_id: str
    kind: str
    passed: bool
    returncode: int
    timed_out: bool
    duration_sec: float
    stdout_tail: str = ""
    stderr_tail: str = ""
    cmd: str = ""


class RepoGateResult(BaseModel):
    name: str
    group: str
    cwd: str
    git_sha: str
    passed: bool
    duration_sec: float
    gates: list[GateRunResult] = Field(default_factory=list)


class GatesReport(BaseModel):
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    repos_total: int
    repos_passed: int
    gates_total: int
    gates_passed: int
    pass_rate: float
    duration_sec: float
    all_passed: bool
    failed_gates: list[str] = Field(default_factory=list)
    repos: list[RepoGateResult] = Field(default_factory=list)


def _tail(value: str | bytes | None, limit: int = DEFAULT_TAIL_LIMIT) -> str:
    if value is None:
        return ""
    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value
    if len(text) <= limit:
        return text
    return text[-limit:]


def _get_git_sha(cwd: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "NO_GIT"
    sha = (proc.stdout or "").strip()
    if proc.returncode == 0 and sha:
        return sha
    return "NO_GIT"


def load_gates_manifest(path: Path | str) -> GatesManifest:
    manifest_path = Path(path).resolve()
    raw_text = manifest_path.read_text(encoding="utf-8")
    data: Any
    if manifest_path.suffix.lower() == ".json":
        data = json.loads(raw_text)
    else:
        data = yaml.safe_load(raw_text)
    manifest = GatesManifest.model_validate(data)
    base_dir = manifest_path.parent
    resolved_repos: list[RepoGateSpec] = []
    for repo in manifest.repos:
        repo_path = Path(repo.cwd)
        resolved_cwd = (
            str(repo_path) if repo_path.is_absolute() else str((base_dir / repo_path).resolve())
        )
        resolved_repos.append(repo.model_copy(update={"cwd": resolved_cwd}))
    return manifest.model_copy(update={"repos": resolved_repos})


def run_single_gate(
    cwd: str,
    gate: GateSpec,
    repo_name: str,
    *,
    tail_limit: int = DEFAULT_TAIL_LIMIT,
) -> GateRunResult:
    env = os.environ.copy()
    for key, val in gate.env.items():
        env[str(key)] = str(val)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            gate.cmd,
            cwd=cwd,
            shell=True,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=gate.timeout_sec)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
            duration = round(time.monotonic() - started, 4)
            return GateRunResult(
                repo=repo_name,
                gate_id=gate.id,
                kind=gate.kind,
                passed=False,
                returncode=-1,
                timed_out=True,
                duration_sec=duration,
                stdout_tail=_tail(stdout, tail_limit),
                stderr_tail=_tail(stderr, tail_limit),
                cmd=gate.cmd,
            )
        duration = round(time.monotonic() - started, 4)
        return GateRunResult(
            repo=repo_name,
            gate_id=gate.id,
            kind=gate.kind,
            passed=proc.returncode == 0,
            returncode=proc.returncode,
            timed_out=False,
            duration_sec=duration,
            stdout_tail=_tail(stdout, tail_limit),
            stderr_tail=_tail(stderr, tail_limit),
            cmd=gate.cmd,
        )
    except OSError as exc:
        duration = round(time.monotonic() - started, 4)
        return GateRunResult(
            repo=repo_name,
            gate_id=gate.id,
            kind=gate.kind,
            passed=False,
            returncode=-1,
            timed_out=False,
            duration_sec=duration,
            stdout_tail="",
            stderr_tail=_tail(str(exc), tail_limit),
            cmd=gate.cmd,
        )


def _run_repo(repo: RepoGateSpec) -> RepoGateResult:
    started = time.monotonic()
    git_sha = _get_git_sha(repo.cwd)
    gate_results = [run_single_gate(repo.cwd, gate, repo.name) for gate in repo.gates]
    passed = all(result.passed for result in gate_results)
    duration = round(time.monotonic() - started, 4)
    return RepoGateResult(
        name=repo.name,
        group=repo.group,
        cwd=repo.cwd,
        git_sha=git_sha,
        passed=passed,
        duration_sec=duration,
        gates=gate_results,
    )


def run_gates_manifest(
    manifest: GatesManifest,
    *,
    workers: int = 4,
    only: set[str] | None = None,
    fast: bool = False,
) -> GatesReport:
    selected: list[RepoGateSpec] = []
    for repo in manifest.repos:
        if only and repo.name not in only:
            continue
        gates = [g for g in repo.gates if not (fast and g.slow)]
        if not gates:
            continue
        selected.append(repo.model_copy(update={"gates": gates}))

    parallel_repos = [repo for repo in selected if not repo.exclusive]
    exclusive_repos = [repo for repo in selected if repo.exclusive]
    by_name: dict[str, RepoGateResult] = {}

    effective_workers = max(1, workers)
    if effective_workers == 1 or len(parallel_repos) <= 1:
        for repo in parallel_repos:
            result = _run_repo(repo)
            by_name[repo.name] = result
    else:
        with ThreadPoolExecutor(max_workers=effective_workers) as pool:
            futures = {pool.submit(_run_repo, repo): repo.name for repo in parallel_repos}
            for future in as_completed(futures):
                result = future.result()
                by_name[result.name] = result

    for repo in exclusive_repos:
        result = _run_repo(repo)
        by_name[repo.name] = result

    ordered = [by_name[repo.name] for repo in selected]
    all_gates = [g for r in ordered for g in r.gates]
    repos_total = len(ordered)
    repos_passed = sum(1 for r in ordered if r.passed)
    gates_total = len(all_gates)
    gates_passed = sum(1 for g in all_gates if g.passed)
    pass_rate = round(gates_passed / gates_total, 4) if gates_total > 0 else 1.0
    duration_sec = round(sum(r.duration_sec for r in ordered), 4)
    failed_gates = [f"{g.repo}:{g.gate_id}" for g in all_gates if not g.passed]

    return GatesReport(
        repos_total=repos_total,
        repos_passed=repos_passed,
        gates_total=gates_total,
        gates_passed=gates_passed,
        pass_rate=pass_rate,
        duration_sec=duration_sec,
        all_passed=(repos_passed == repos_total and gates_passed == gates_total),
        failed_gates=failed_gates,
        repos=ordered,
    )


def format_gates_markdown(report: GatesReport) -> str:
    verdict = "PASS" if report.all_passed else "FAIL"
    lines = [
        f"## Multi-Repo Gate Runner — **{verdict}**",
        "",
        f"- Repos Passed: `{report.repos_passed}/{report.repos_total}`",
        f"- Gates Passed: `{report.gates_passed}/{report.gates_total}` (`{report.pass_rate * 100:.1f}%`)",
        f"- Cumulative Gate Time: `{report.duration_sec:.2f}s`",
        "",
        "| Repo | Gate | Kind | Status | Duration | SHA |",
        "| --- | --- | --- | :---: | :---: | --- |",
    ]
    for repo in report.repos:
        for gate in repo.gates:
            status = "PASS" if gate.passed else ("TIMEOUT" if gate.timed_out else "FAIL")
            lines.append(
                f"| `{repo.name}` | `{gate.gate_id}` | `{gate.kind}` | **{status}** "
                f"| `{gate.duration_sec:.2f}s` | `{repo.git_sha}` |"
            )
    if report.failed_gates:
        lines.extend(["", "### Failed Gates"])
        for fg in report.failed_gates:
            lines.append(f"- `{fg}`")
    return "\n".join(lines)
