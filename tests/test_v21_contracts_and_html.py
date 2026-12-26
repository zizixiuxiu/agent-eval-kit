from __future__ import annotations

import json
from pathlib import Path

import pytest

import aekit
from aekit.cli import main
from aekit.contract_gate import (
    compare_contracts,
    format_contract_diff_markdown,
    load_contracts_file,
    normalize_path,
    parse_markdown_contracts,
    parse_yaml_contracts,
    scan_js_endpoints,
    scan_python_endpoints,
)
from aekit.html_bundle_gate import (
    compare_html_bundles,
    compare_html_strings,
    format_html_parity_markdown,
)


def test_version_bumped_to_210() -> None:
    assert aekit.__version__ == "2.1.0"


def test_normalize_path_variants() -> None:
    assert normalize_path("/") == "/"
    assert normalize_path("/api/items/") == "/api/items"
    assert normalize_path("./api/items?limit=10#top") == "/api/items"
    assert normalize_path("/api/items/{id}") == "/api/items/{param}"
    assert normalize_path("/api/items/<int:item_id>") == "/api/items/{param}"
    assert normalize_path("/api/items/:item_id") == "/api/items/{param}"
    assert normalize_path("/api/items/${id}/meta") == "/api/items/{param}/meta"
    assert normalize_path("api//health/") == "/api/health"


def test_parse_markdown_contracts() -> None:
    md = """
# Endpoints

| Method | Path | Notes |
| --- | :---: | --- |
| GET | `/api/health` | ok |
| POST | /api/items/ | create |
| `DELETE /api/items/{id}` | delete |
| 1 | PUT | `/api/items/<id>` | update |
| Extra | `PATCH /api/items/:id` | patch |
"""
    eps = parse_markdown_contracts(md)
    assert eps == {
        ("GET", "/api/health"),
        ("POST", "/api/items"),
        ("DELETE", "/api/items/{param}"),
        ("PUT", "/api/items/{param}"),
        ("PATCH", "/api/items/{param}"),
    }


def test_parse_json_and_yaml_contracts(tmp_path: Path) -> None:
    j_list = tmp_path / "list.json"
    j_list.write_text(
        json.dumps(["GET /api/health", {"method": "post", "path": "/api/items/"}]),
        encoding="utf-8",
    )
    assert load_contracts_file(j_list) == {
        ("GET", "/api/health"),
        ("POST", "/api/items"),
    }

    j_obj = tmp_path / "obj.json"
    j_obj.write_text(
        json.dumps({"endpoints": [{"method": "DELETE", "path": "/api/items/:id"}]}),
        encoding="utf-8",
    )
    assert load_contracts_file(j_obj) == {("DELETE", "/api/items/{param}")}

    j_single = tmp_path / "single.json"
    j_single.write_text(json.dumps({"method": "GET", "path": "/api/one"}), encoding="utf-8")
    assert load_contracts_file(j_single) == {("GET", "/api/one")}

    j_bad = tmp_path / "bad.json"
    j_bad.write_text(json.dumps({"other": 1}), encoding="utf-8")
    assert load_contracts_file(j_bad) == set()

    yaml_text = """
# API endpoints
endpoints:
  - "GET /api/health" # inline comment
  - method: POST
    path: '/api/items/'
  - {method: DELETE, path: /api/items/{id}}
  - path: /api/status
    method: GET
"""
    assert parse_yaml_contracts(yaml_text) == {
        ("GET", "/api/health"),
        ("POST", "/api/items"),
        ("DELETE", "/api/items/{param}"),
        ("GET", "/api/status"),
    }

    yaml_inline = 'endpoints: ["GET /api/a", "POST /api/b"]\n'
    assert parse_yaml_contracts(yaml_inline) == {("GET", "/api/a"), ("POST", "/api/b")}

    y_file = tmp_path / "contracts.yaml"
    y_file.write_text('- GET /api/ping\n- method: PUT\n  path: "/api/pong"\n', encoding="utf-8")
    assert load_contracts_file(y_file) == {("GET", "/api/ping"), ("PUT", "/api/pong")}


def test_scan_python_endpoints_all_styles() -> None:
    py_src = """
@app.get("/api/health")
async def health():
    pass

@router.post(path="/api/items/")
def create_item():
    pass

@bp.route("/api/legacy", methods=["GET", "POST"])
def legacy():
    pass

@bp.route("/api/default-get")
def default_get():
    pass

@app.api_route("/api/dual", methods=("PUT", "DELETE"))
def dual():
    pass

class Handler:
    def do_GET(self):
        if self.path == "/api/stdlib/one":
            pass
        elif self.path in ("/api/stdlib/two", "/api/stdlib/three"):
            pass

    def do_POST(self):
        if route == "/api/stdlib/submit":
            pass

def dispatch(method, path):
    if method == "PATCH" and path == "/api/dispatch/item":
        pass
    if method == "DELETE":
        if path == "/api/dispatch/nested":
            pass
    if path == "/api/dispatch/fallback":
        pass
"""
    eps = scan_python_endpoints(py_src)
    assert eps == {
        ("GET", "/api/health"),
        ("POST", "/api/items"),
        ("GET", "/api/legacy"),
        ("POST", "/api/legacy"),
        ("GET", "/api/default-get"),
        ("PUT", "/api/dual"),
        ("DELETE", "/api/dual"),
        ("GET", "/api/stdlib/one"),
        ("GET", "/api/stdlib/two"),
        ("GET", "/api/stdlib/three"),
        ("POST", "/api/stdlib/submit"),
        ("PATCH", "/api/dispatch/item"),
        ("DELETE", "/api/dispatch/nested"),
        ("GET", "/api/dispatch/fallback"),
    }
    assert scan_python_endpoints("def broken(:\n") == set()


def test_scan_js_endpoints() -> None:
    js_src = """
// if (pathname === '/api/commented') {}
/* if (method === 'POST' && pathname === '/api/block-comment') {} */
const note = "http://example.com//not-comment";
if (req.method === 'GET' && url.pathname === '/api/health') {}
if (pathname === '/api/items' && method === 'POST') {}
if (method === 'DELETE' && pathname === '/api/items/') {}
if (pathname === '/api/only-path') {}
"""
    eps = scan_js_endpoints(js_src)
    assert eps == {
        ("GET", "/api/health"),
        ("POST", "/api/items"),
        ("DELETE", "/api/items"),
        ("GET", "/api/only-path"),
    }


def test_compare_contracts_pass_and_drift(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    report_ok = compare_contracts(
        repo_root / "examples" / "api_contracts.md",
        [repo_root / "examples" / "sample_api.py"],
    )
    assert report_ok.passed
    assert report_ok.documented_count == 4
    assert report_ok.implemented_count == 4
    assert report_ok.missing_from_docs == []
    assert report_ok.phantom_in_docs == []
    assert "PASS" in format_contract_diff_markdown(report_ok)

    doc = tmp_path / "contracts.md"
    doc.write_text("| GET | `/api/keep` |\n| POST | `/api/phantom` |\n", encoding="utf-8")
    src_dir = tmp_path / "svc"
    src_dir.mkdir()
    (src_dir / "app.py").write_text(
        '@app.get("/api/keep")\ndef k(): pass\n@app.put("/api/undoc")\ndef u(): pass\n',
        encoding="utf-8",
    )
    (src_dir / "web.mjs").write_text(
        "if (method === 'GET' && pathname === '/api/js-route') {}\n",
        encoding="utf-8",
    )
    ignored = src_dir / "node_modules"
    ignored.mkdir()
    (ignored / "skip.js").write_text("if (pathname === '/api/ignored') {}\n", encoding="utf-8")

    drift = compare_contracts(doc, [src_dir])
    assert not drift.passed
    assert drift.documented_count == 2
    assert drift.implemented_count == 3
    assert drift.missing_from_docs == ["GET /api/js-route", "PUT /api/undoc"]
    assert drift.phantom_in_docs == ["POST /api/phantom"]
    d = drift.to_dict()
    assert d["passed"] is False
    assert d["phantom_in_docs"] == ["POST /api/phantom"]
    md = format_contract_diff_markdown(drift)
    assert "FAIL" in md and "GET /api/js-route" in md and "POST /api/phantom" in md


def test_html_bundle_parity_pass_and_fail(tmp_path: Path) -> None:
    baseline = """<!doctype html>
<html>
<head><style>body { color: #111; }</style></head>
<body>
  <div id="app">
    <button id="btn-save" onclick="saveItem(  )">Save</button>
  </div>
  <script>
    const tpl = '<div id="fake-script-id">{{not_a_placeholder}}</div>';
    fetch('./api/health');
    fetch('/api/items/' + id);
    fetch(`/api/orders/${orderId}/status?full=1`);
  </script>
</body>
</html>
"""
    candidate_ok = """<!doctype html>
<html>
<head><style>body { color: #222; }</style></head>
<body>
  <div id="app">
    <button id="btn-save" onclick="saveItem( )">Save</button>
  </div>
  <script>
    const vueLike = "{{keep_in_script}}";
    fetch('/api/health');
    fetch('/api/items/' + itemId);
    fetch(`/api/orders/${oid}/status`);
  </script>
</body>
</html>
"""
    ok_report = compare_html_strings(baseline, candidate_ok)
    assert ok_report.passed
    assert ok_report.to_dict()["passed"] is True
    assert "PASS" in format_html_parity_markdown(ok_report)

    candidate_bad = """<!doctype html>
<html>
<head><style>__INLINE_STYLE__ {{theme_css}}</style></head>
<body>
  <div id="app">
    <button id="btn-new" onclick="submitItem()">Save</button>
    <p>{{MISSING_LABEL}}</p>
  </div>
  <script>
    __INLINE_SCRIPT__
    fetch('/api/health');
    fetch('/api/new-route');
  </script>
</body>
</html>
"""
    bad_report = compare_html_strings(baseline, candidate_bad)
    assert not bad_report.passed
    assert bad_report.leftover_placeholders == [
        "__INLINE_SCRIPT__",
        "__INLINE_STYLE__",
        "{{MISSING_LABEL}}",
        "{{theme_css}}",
    ]
    assert bad_report.missing_ids == ["btn-save"]
    assert bad_report.extra_ids == ["btn-new"]
    assert bad_report.missing_handlers == ['onclick="saveItem( )"']
    assert bad_report.extra_handlers == ['onclick="submitItem()"']
    assert "/api/orders/{param}/status" in bad_report.missing_api_urls
    assert bad_report.extra_api_urls == ["/api/new-route"]
    md = format_html_parity_markdown(bad_report)
    assert "FAIL" in md and "btn-save" in md and "__INLINE_STYLE__" in md

    b_file = tmp_path / "base.html"
    c_file = tmp_path / "cand.html"
    b_file.write_text(baseline, encoding="utf-8")
    c_file.write_text(candidate_ok, encoding="utf-8")
    assert compare_html_bundles(b_file, c_file).passed


def test_cli_v21_subcommands_json_and_strict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    rc_ok = main(
        [
            "lint-contracts",
            str(repo_root / "examples" / "api_contracts.md"),
            "--source",
            str(repo_root / "examples" / "sample_api.py"),
            "--strict",
            "--json",
        ]
    )
    assert rc_ok == 0
    payload_ok = json.loads(capsys.readouterr().out)
    assert payload_ok["passed"] is True
    assert payload_ok["documented_count"] == 4

    drift_doc = tmp_path / "drift.md"
    drift_doc.write_text("| GET | `/api/ghost` |\n", encoding="utf-8")
    rc_drift_non_strict = main(
        [
            "lint-contracts",
            str(drift_doc),
            "--source",
            str(repo_root / "examples" / "sample_api.py"),
        ]
    )
    assert rc_drift_non_strict == 0
    assert "FAIL" in capsys.readouterr().out

    rc_drift_strict = main(
        [
            "lint-contracts",
            str(drift_doc),
            "--source",
            str(repo_root / "examples" / "sample_api.py"),
            "--strict",
            "--json",
        ]
    )
    assert rc_drift_strict == 1
    payload_drift = json.loads(capsys.readouterr().out)
    assert payload_drift["passed"] is False
    assert payload_drift["phantom_in_docs"] == ["GET /api/ghost"]

    base_html = tmp_path / "base.html"
    good_html = tmp_path / "good.html"
    bad_html = tmp_path / "bad.html"
    base_html.write_text(
        '<div id="x" onclick="go()"></div><script>fetch("/api/a")</script>', "utf-8"
    )
    good_html.write_text(
        '<div id="x" onclick="go()"></div><script>fetch("./api/a")</script>', "utf-8"
    )
    bad_html.write_text('<div id="y">__INLINE_SCRIPT__</div>', "utf-8")

    assert main(["check-html-parity", str(base_html), str(good_html), "--strict", "--json"]) == 0
    html_ok = json.loads(capsys.readouterr().out)
    assert html_ok["passed"] is True

    assert main(["check-html-parity", str(base_html), str(bad_html)]) == 0
    assert "FAIL" in capsys.readouterr().out

    assert main(["check-html-parity", str(base_html), str(bad_html), "--strict", "--json"]) == 1
    html_bad = json.loads(capsys.readouterr().out)
    assert html_bad["passed"] is False
    assert html_bad["leftover_placeholders"] == ["__INLINE_SCRIPT__"]
