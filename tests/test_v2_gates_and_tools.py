from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from aekit.cli import main
from aekit.comment_gate import check_js_source, check_python_source, lint_comments
from aekit.gate_runner import (
    GatesManifest,
    GateSpec,
    RepoGateSpec,
    load_gates_manifest,
    run_gates_manifest,
    run_single_gate,
)
from aekit.graders import grade_observation
from aekit.models import EvalCase, EvalExpectation, NumericTarget, TargetObservation
from aekit.shadow_diff import compare_http_routes, diff_json_values, strip_ignored_keys
from aekit.trail import append_tsv_rows, read_tsv_tail, sanitize_tsv_cell, save_json_atomic


def test_numeric_close_grader_cases() -> None:
    case = EvalCase(
        id="num-1",
        query="compute metric",
        expect=EvalExpectation(
            numeric_close={"score": NumericTarget(expected=1.5, tolerance=0.05)}
        ),
    )

    assert all(
        c.passed
        for c in grade_observation(
            case, TargetObservation(answer="{}", structured_output={"score": 1.5})
        )
    )
    assert all(
        c.passed
        for c in grade_observation(
            case, TargetObservation(answer="{}", structured_output={"score": 1.54})
        )
    )

    out_of_tol = grade_observation(
        case, TargetObservation(answer="{}", structured_output={"score": 1.7})
    )
    assert not out_of_tol[0].passed

    for bad_val in (float("nan"), float("inf"), float("-inf"), True, False, "1.5", None):
        checks = grade_observation(
            case, TargetObservation(answer="{}", structured_output={"score": bad_val})
        )
        assert not checks[0].passed, f"expected failure for {bad_val!r}"

    missing_payload = grade_observation(case, TargetObservation(answer="plain text"))
    assert not missing_payload[0].passed

    missing_key = grade_observation(
        case, TargetObservation(answer="{}", structured_output={"other": 1.5})
    )
    assert not missing_key[0].passed


def test_python_comment_gate() -> None:
    clean = "#!/usr/bin/env python3\ndef add(a: int, b: int) -> int:\n    return a + b\n"
    assert check_python_source(clean, "a.py", allow_shebang=True) == []
    shebang_viol = check_python_source(clean, "a.py", allow_shebang=False)
    assert len(shebang_viol) == 1 and shebang_viol[0].kind == "comment"

    dirty = (
        '"""mod doc"""\n'
        "class Foo:\n"
        '    """cls doc"""\n'
        "    async def bar(self) -> int:\n"
        '        """fn doc"""\n'
        "        return 1  # inline\n"
    )
    viols = check_python_source(dirty, "dirty.py")
    kinds = sorted(v.kind for v in viols)
    assert kinds == ["comment", "docstring", "docstring", "docstring"]

    only_comments = check_python_source(dirty, "dirty.py", allow_docstrings=True)
    assert [v.kind for v in only_comments] == ["comment"]

    syn_err = check_python_source("def broken():\n  return 1\n    x = 2\n", "bad.py")
    assert any(v.kind == "syntax_error" for v in syn_err)

    tok_err = check_python_source("def broken(:\n", "tok.py")
    assert any(v.kind == "token_error" for v in tok_err)


def test_js_comment_gate_edge_cases() -> None:
    clean_js = (
        "#!/usr/bin/env node\n"
        'const url = "https://example.com//not-comment";\n'
        "const quoted = 'escaped \\' /* not comment */';\n"
        "const tmpl = `hello // not comment ${value} /* also text */`;\n"
        "const re = /a\\/b[/*]/gi;\n"
        "function div(a, b, c) { return a / b / c; }\n"
        "function ret() { return /abc/i; }\n"
    )
    assert check_js_source(clean_js, "clean.mjs") == []

    nested_tmpl_comment = "const s = `outer ${ /* bad */ inner } tail`;\n"
    v_tmpl = check_js_source(nested_tmpl_comment, "t.js")
    assert len(v_tmpl) == 1 and v_tmpl[0].line == 1 and v_tmpl[0].kind == "comment"

    block_and_line = "const x = 1;\n/* multi\nline */\nconst y = 2; // end\n"
    v_both = check_js_source(block_and_line, "b.js")
    assert [(v.line, v.kind) for v in v_both] == [(2, "comment"), (4, "comment")]

    assert (
        len(check_js_source("#!/usr/bin/env node\nconst x = 1;\n", "s.js", allow_shebang=False))
        >= 1
    )


def test_lint_comments_directory(tmp_path: Path) -> None:
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "ok.js").write_text("const x = 1;\n", encoding="utf-8")
    node_mod = tmp_path / "node_modules"
    node_mod.mkdir()
    (node_mod / "ignored.js").write_text("// ignored\n", encoding="utf-8")
    report_ok = lint_comments([tmp_path])
    assert report_ok.ok and report_ok.files_checked == 2

    (tmp_path / "bad.js").write_text("// nope\n", encoding="utf-8")
    report_bad = lint_comments([tmp_path])
    assert not report_bad.ok and len(report_bad.violations) == 1


def test_gate_runner_timeout_kills_process_group(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    cmd = f"{sys.executable} -c \"import subprocess, time, pathlib; p = subprocess.Popen(['sleep', '30']); pathlib.Path('{pid_file}').write_text(str(p.pid)); time.sleep(30)\""
    result = run_single_gate(
        str(tmp_path),
        GateSpec(id="hang", kind="test", cmd=cmd, timeout_sec=1),
        "demo",
    )
    assert not result.passed
    assert result.timed_out is True
    assert result.returncode == -1

    time.sleep(0.2)
    assert pid_file.exists()
    child_pid = int(pid_file.read_text(encoding="utf-8").strip())
    with pytest.raises(ProcessLookupError):
        os.kill(child_pid, 0)


def test_gate_runner_exclusive_order_fast_and_relative_cwd(tmp_path: Path) -> None:
    order_log = tmp_path / "order.txt"
    sub = tmp_path / "repo"
    sub.mkdir()
    manifest_file = tmp_path / "gates.yaml"
    manifest_file.write_text(
        f"""
version: "1.0"
repos:
  - name: par-a
    cwd: "repo"
    exclusive: false
    gates:
      - id: g1
        cmd: "python3 -c \\"open('{order_log}', 'a').write('par-a\\\\n')\\""
      - id: slow-g
        slow: true
        cmd: "python3 -c \\"open('{order_log}', 'a').write('slow\\\\n')\\""
  - name: excl-b
    cwd: "repo"
    exclusive: true
    gates:
      - id: g2
        cmd: "python3 -c \\"open('{order_log}', 'a').write('excl-b\\\\n')\\""
""",
        encoding="utf-8",
    )
    manifest = load_gates_manifest(manifest_file)
    assert Path(manifest.repos[0].cwd) == sub.resolve()

    report = run_gates_manifest(manifest, workers=2, fast=True)
    assert report.all_passed
    assert [r.name for r in report.repos] == ["par-a", "excl-b"]
    lines = order_log.read_text(encoding="utf-8").splitlines()
    assert lines == ["par-a", "excl-b"]

    only_report = run_gates_manifest(manifest, only={"excl-b"}, fast=False)
    assert [r.name for r in only_report.repos] == ["excl-b"]

    missing_cwd_report = run_gates_manifest(
        GatesManifest(
            repos=[
                RepoGateSpec(
                    name="bad",
                    cwd=str(tmp_path / "does-not-exist"),
                    gates=[GateSpec(id="x", cmd="echo hi")],
                )
            ]
        )
    )
    assert not missing_cwd_report.all_passed


def test_shadow_diff_json_and_bytes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        is_shadow = request.url.host == "shadow"
        path = request.url.path
        if path == "/health":
            return httpx.Response(
                200,
                json={"ok": True, "timestamp": "s" if is_shadow else "p", "items": [1, 2]},
            )
        if path == "/mismatch":
            return httpx.Response(
                200,
                json={"ok": True, "val": 2 if is_shadow else 1, "extra": 1}
                if is_shadow
                else {"ok": True, "val": 1},
            )
        if path == "/status":
            return httpx.Response(404 if is_shadow else 200, text="x")
        if path == "/raw":
            return httpx.Response(200, content=b"same", headers={"content-type": "text/plain"})
        return httpx.Response(
            200, content=b"bb" if is_shadow else b"a", headers={"content-type": "text/plain"}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        ok_report = compare_http_routes(
            "http://prod",
            "http://shadow",
            ["/health", "/raw"],
            client=client,
        )
        assert ok_report.ok and ok_report.matched_count == 2

        bad_report = compare_http_routes(
            "http://prod",
            "http://shadow",
            ["/mismatch", "/status", "/raw-diff"],
            client=client,
        )
        assert not bad_report.ok
        assert bad_report.matched_count == 0
        assert any("extra_in_shadow" in i for i in bad_report.routes[0].issues)
        assert any("status 200 != 404" in i for i in bad_report.routes[1].issues)
        assert any("body_bytes" in i for i in bad_report.routes[2].issues)

    assert strip_ignored_keys({"a": 1, "timestamp": 2}, {"timestamp"}) == {"a": 1}
    assert diff_json_values({"a": [1]}, {"a": [1, 2]}, "/x") == ["/x.a: len 1 != 2"]
    assert diff_json_values(1, "1", "/y") == ["/y: type int != str"]


def test_trail_and_atomic_json(tmp_path: Path) -> None:
    assert sanitize_tsv_cell("=SUM(A1)") == "'=SUM(A1)"
    assert sanitize_tsv_cell("+1\t2\n3") == "'+1 2 3"
    assert sanitize_tsv_cell("-cmd") == "'-cmd"
    assert sanitize_tsv_cell("@mention") == "'@mention"
    assert sanitize_tsv_cell(None) == ""

    tsv = tmp_path / "audit.tsv"
    append_tsv_rows(
        tsv,
        ["ts", "note"],
        [{"ts": "t1", "note": "=bad\tval"}, {"ts": "t2", "note": "clean"}],
    )
    rows = read_tsv_tail(tsv, tail=10)
    assert len(rows) == 2
    assert rows[0]["note"] == "'=bad val"
    assert rows[1]["note"] == "clean"

    jpath = tmp_path / "nested" / "report.json"
    save_json_atomic(jpath, {"ok": True, "count": 3})
    assert json.loads(jpath.read_text(encoding="utf-8")) == {"ok": True, "count": 3}


def test_cli_v2_subcommands(tmp_path: Path) -> None:
    clean_py = tmp_path / "clean.py"
    clean_py.write_text("def f() -> int:\n    return 1\n", encoding="utf-8")
    dirty_py = tmp_path / "dirty.py"
    dirty_py.write_text("# bad\ndef f() -> int:\n    return 1\n", encoding="utf-8")
    assert main(["lint-comments", str(clean_py), "--strict"]) == 0
    assert main(["lint-comments", str(dirty_py), "--strict"]) == 1

    tsv = tmp_path / "trail.tsv"
    manifest = tmp_path / "m.json"
    manifest.write_text(
        json.dumps(
            {
                "version": "1.0",
                "repos": [
                    {
                        "name": "cli-repo",
                        "cwd": str(tmp_path),
                        "gates": [{"id": "ok", "cmd": "python3 -c \"print('ok')\""}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    out_json = tmp_path / "gates_out.json"
    assert (
        main(
            [
                "gates",
                str(manifest),
                "--out",
                str(out_json),
                "--record-tsv",
                str(tsv),
                "--strict",
            ]
        )
        == 0
    )
    assert out_json.exists()
    assert (
        main(
            [
                "trail",
                "append",
                str(tsv),
                "--columns",
                "ts,run_id,mode,target,git_sha,passed,failed,pass_rate,duration_sec,status",
                "--field",
                "target=manual",
                "--field",
                "status=PASS",
            ]
        )
        == 0
    )
    assert main(["trail", "show", str(tsv), "--tail", "5"]) == 0

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            payload: dict[str, Any] = {"ok": True, "timestamp": str(time.time())}
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        assert (
            main(
                ["shadow-diff", "--prod", base, "--shadow", base, "--paths", "/health", "--strict"]
            )
            == 0
        )
    finally:
        server.shutdown()
        server.server_close()
