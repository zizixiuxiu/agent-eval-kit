from __future__ import annotations

import ast
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
    }
)

HTTP_METHODS: frozenset[str] = frozenset(
    {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}
)

_PATH_VAR_NAMES: frozenset[str] = frozenset(
    {"path", "route", "url_path", "clean_path", "req_path", "pathname"}
)
_METHOD_VAR_NAMES: frozenset[str] = frozenset({"method", "command", "http_method"})

_MD_SEP_RE = re.compile(r"^[\s|:\-]+$")
_MD_METHOD_PATH_RE = re.compile(
    r"^\s*`?\s*(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s+([^\s`]+)\s*`?\s*$",
    re.IGNORECASE,
)
_MD_METHOD_ONLY_RE = re.compile(
    r"^\s*`?\s*(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD)\s*`?\s*$",
    re.IGNORECASE,
)
_MD_PATH_RE = re.compile(r"^\s*`?\s*(\.?/[^\s`]*)\s*`?\s*$")

_PARAM_BRACE_RE = re.compile(r"\$\{[^}]+\}|\{[^}]+\}|<[^>]+>")
_PARAM_COLON_RE = re.compile(r"(?<=/)[:][A-Za-z_][A-Za-z0-9_]*")

_JS_METHOD_AND_PATH_RE = re.compile(
    r"""(?:[A-Za-z_]\w*\.)?method\s*===?\s*['"]([A-Z]+)['"]\s*&&\s*(?:[A-Za-z_]\w*\.)?(?:pathname|path|route)\s*===?\s*['"`]([^'"`]+)['"`]""",
    re.IGNORECASE,
)
_JS_PATH_AND_METHOD_RE = re.compile(
    r"""(?:[A-Za-z_]\w*\.)?(?:pathname|path|route)\s*===?\s*['"`]([^'"`]+)['"`]\s*&&\s*(?:[A-Za-z_]\w*\.)?method\s*===?\s*['"]([A-Z]+)['"]""",
    re.IGNORECASE,
)
_JS_PATH_ONLY_RE = re.compile(
    r"""(?:[A-Za-z_]\w*\.)?(?:pathname|path|route)\s*===?\s*['"`]([^'"`]+)['"`]""",
    re.IGNORECASE,
)
_JS_METHOD_ONLY_RE = re.compile(
    r"""(?:[A-Za-z_]\w*\.)?method\s*===?\s*['"]([A-Z]+)['"]""",
    re.IGNORECASE,
)

Endpoint = tuple[str, str]


@dataclass(frozen=True)
class ContractDiffReport:
    documented_count: int
    implemented_count: int
    missing_from_docs: list[str] = field(default_factory=list)
    phantom_in_docs: list[str] = field(default_factory=list)
    passed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "documented_count": self.documented_count,
            "implemented_count": self.implemented_count,
            "missing_from_docs": list(self.missing_from_docs),
            "phantom_in_docs": list(self.phantom_in_docs),
            "passed": self.passed,
        }


def normalize_path(raw_path: str) -> str:
    cleaned = raw_path.strip()
    if cleaned.startswith("./"):
        cleaned = cleaned[1:]
    cleaned = cleaned.split("?", 1)[0].split("#", 1)[0]
    cleaned = _PARAM_BRACE_RE.sub("{param}", cleaned)
    cleaned = _PARAM_COLON_RE.sub("{param}", cleaned)
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    cleaned = re.sub(r"/{2,}", "/", cleaned)
    if len(cleaned) > 1:
        cleaned = cleaned.rstrip("/")
    return cleaned


def _format_endpoint(endpoint: Endpoint) -> str:
    return f"{endpoint[0]} {endpoint[1]}"


def _parse_endpoint_string(text: str) -> Endpoint | None:
    match = _MD_METHOD_PATH_RE.match(text)
    if not match:
        return None
    method = match.group(1).upper()
    path = normalize_path(match.group(2))
    return (method, path)


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and (in_single or in_double):
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _unquote(value: str) -> str:
    s = value.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1].strip()
    return s


def _extract_from_structured_data(data: Any) -> set[Endpoint]:
    if isinstance(data, dict):
        if "endpoints" in data and isinstance(data["endpoints"], list):
            return _extract_from_structured_data(data["endpoints"])
        method = data.get("method")
        path = data.get("path")
        if isinstance(method, str) and isinstance(path, str):
            m = method.strip().upper()
            if m in HTTP_METHODS:
                return {(m, normalize_path(path))}
        return set()
    if isinstance(data, list):
        found: set[Endpoint] = set()
        for item in data:
            if isinstance(item, str):
                ep = _parse_endpoint_string(item)
                if ep is not None:
                    found.add(ep)
            elif isinstance(item, dict):
                method = item.get("method")
                path = item.get("path")
                if isinstance(method, str) and isinstance(path, str):
                    m = method.strip().upper()
                    if m in HTTP_METHODS:
                        found.add((m, normalize_path(path)))
        return found
    return set()


def parse_yaml_contracts(text: str) -> set[Endpoint]:
    endpoints: set[Endpoint] = set()
    pending_method: str | None = None
    pending_path: str | None = None

    def flush_pending() -> None:
        nonlocal pending_method, pending_path
        if pending_method and pending_path:
            endpoints.add((pending_method, normalize_path(pending_path)))
        pending_method = None
        pending_path = None

    for raw_line in text.splitlines():
        line = _strip_yaml_comment(raw_line).rstrip()
        stripped = line.strip()
        if not stripped or stripped in ("---", "..."):
            continue
        if stripped.startswith("-"):
            flush_pending()
            item = stripped[1:].strip()
            if not item:
                continue
            if item.startswith("{") and item.endswith("}"):
                inner = item[1:-1]
                kv: dict[str, str] = {}
                for part in inner.split(","):
                    if ":" in part:
                        k, v = part.split(":", 1)
                        kv[k.strip().lower()] = _unquote(v)
                if kv.get("method", "").upper() in HTTP_METHODS and kv.get("path"):
                    endpoints.add((kv["method"].upper(), normalize_path(kv["path"])))
                continue
            ep = _parse_endpoint_string(_unquote(item))
            if ep is not None:
                endpoints.add(ep)
                continue
            if ":" in item:
                k, v = item.split(":", 1)
                key = k.strip().lower()
                val = _unquote(v)
                if key == "method" and val.upper() in HTTP_METHODS:
                    pending_method = val.upper()
                elif key == "path" and val:
                    pending_path = val
            continue
        if ":" in stripped:
            k, v = stripped.split(":", 1)
            key = k.strip().lower()
            val = v.strip()
            if key == "endpoints":
                flush_pending()
                if val.startswith("[") and val.endswith("]"):
                    inner = val[1:-1]
                    for part in inner.split(","):
                        ep = _parse_endpoint_string(_unquote(part))
                        if ep is not None:
                            endpoints.add(ep)
                continue
            unquoted = _unquote(val)
            if key == "method" and unquoted.upper() in HTTP_METHODS:
                pending_method = unquoted.upper()
            elif key == "path" and unquoted:
                pending_path = unquoted

    flush_pending()
    return endpoints


def parse_markdown_contracts(text: str) -> set[Endpoint]:
    endpoints: set[Endpoint] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if "|" not in line:
            continue
        if _MD_SEP_RE.match(line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not cells:
            continue
        joined_match = _parse_endpoint_string(cells[0])
        if joined_match is not None:
            endpoints.add(joined_match)
            continue
        if len(cells) >= 2:
            m_match = _MD_METHOD_ONLY_RE.match(cells[0])
            p_match = _MD_PATH_RE.match(cells[1])
            if m_match and p_match:
                endpoints.add((m_match.group(1).upper(), normalize_path(p_match.group(1))))
                continue
        for idx in range(len(cells) - 1):
            m_match = _MD_METHOD_ONLY_RE.match(cells[idx])
            p_match = _MD_PATH_RE.match(cells[idx + 1])
            if m_match and p_match:
                endpoints.add((m_match.group(1).upper(), normalize_path(p_match.group(1))))
                break
        else:
            for cell in cells:
                ep = _parse_endpoint_string(cell)
                if ep is not None:
                    endpoints.add(ep)
                    break
    return endpoints


def parse_contracts_text(text: str, suffix: str) -> set[Endpoint]:
    ext = suffix.lower()
    if ext == ".json":
        data = json.loads(text)
        return _extract_from_structured_data(data)
    if ext in (".yaml", ".yml"):
        return parse_yaml_contracts(text)
    return parse_markdown_contracts(text)


def load_contracts_file(path: str | Path) -> set[Endpoint]:
    file_path = Path(path)
    text = file_path.read_text(encoding="utf-8")
    return parse_contracts_text(text, file_path.suffix)


def _var_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id.lower()
    if isinstance(node, ast.Attribute):
        return node.attr.lower()
    return None


def _string_literal(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _extract_string_sequence(node: ast.AST) -> list[str]:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        values: list[str] = []
        for elt in node.elts:
            s = _string_literal(elt)
            if s is not None:
                values.append(s)
        return values
    return []


def _extract_decorator_endpoints(decorator: ast.AST) -> list[Endpoint]:
    if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
        return []
    attr = decorator.func.attr.lower()
    if attr.upper() not in HTTP_METHODS and attr not in ("route", "api_route"):
        return []
    raw_path: str | None = None
    if decorator.args:
        raw_path = _string_literal(decorator.args[0])
    if raw_path is None:
        for kw in decorator.keywords:
            if kw.arg == "path":
                raw_path = _string_literal(kw.value)
                break
    if raw_path is None or not raw_path.startswith(("/", "./")):
        return []
    norm_path = normalize_path(raw_path)
    if attr.upper() in HTTP_METHODS:
        return [(attr.upper(), norm_path)]
    methods: list[str] = []
    for kw in decorator.keywords:
        if kw.arg == "methods":
            for m in _extract_string_sequence(kw.value):
                mu = m.upper()
                if mu in HTTP_METHODS:
                    methods.append(mu)
    if not methods:
        methods = ["GET"]
    return [(m, norm_path) for m in methods]


def _extract_test_methods_and_paths(test: ast.AST) -> tuple[list[str], list[str]]:
    methods: list[str] = []
    paths: list[str] = []
    nodes: list[ast.AST] = []
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        nodes.extend(test.values)
    else:
        nodes.append(test)
    for node in nodes:
        if not isinstance(node, ast.Compare) or len(node.ops) != 1 or len(node.comparators) != 1:
            continue
        op = node.ops[0]
        left_name = _var_name(node.left)
        right = node.comparators[0]
        if left_name in _METHOD_VAR_NAMES and isinstance(op, ast.Eq):
            s = _string_literal(right)
            if s is not None and s.upper() in HTTP_METHODS:
                methods.append(s.upper())
        elif left_name in _PATH_VAR_NAMES:
            if isinstance(op, ast.Eq):
                s = _string_literal(right)
                if s is not None and s.startswith(("/", "./")):
                    paths.append(normalize_path(s))
            elif isinstance(op, ast.In):
                for s in _extract_string_sequence(right):
                    if s.startswith(("/", "./")):
                        paths.append(normalize_path(s))
    return methods, paths


class _PythonEndpointVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.endpoints: set[Endpoint] = set()
        self._method_stack: list[str | None] = []

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            for ep in _extract_decorator_endpoints(dec):
                self.endpoints.add(ep)
        inferred: str | None = None
        if node.name.startswith("do_"):
            candidate = node.name[3:].upper()
            if candidate in HTTP_METHODS:
                inferred = candidate
        self._method_stack.append(inferred)
        self.generic_visit(node)
        self._method_stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_func(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_func(node)

    def visit_If(self, node: ast.If) -> None:
        methods, paths = _extract_test_methods_and_paths(node.test)
        current_method = next((m for m in reversed(self._method_stack) if m is not None), None)
        effective_methods = methods if methods else ([current_method] if current_method else [])
        if paths:
            chosen = effective_methods if effective_methods else ["GET"]
            for m in chosen:
                for p in paths:
                    self.endpoints.add((m, p))
        pushed = False
        if methods and not paths:
            self._method_stack.append(methods[0])
            pushed = True
        for stmt in node.body:
            self.visit(stmt)
        if pushed:
            self._method_stack.pop()
        for stmt in node.orelse:
            self.visit(stmt)


def scan_python_endpoints(source: str) -> set[Endpoint]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    visitor = _PythonEndpointVisitor()
    visitor.visit(tree)
    return visitor.endpoints


def _strip_js_comments(source: str) -> str:
    out: list[str] = []
    i = 0
    n = len(source)
    in_str: str | None = None
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if in_str is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            while i < n and source[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                if source[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def scan_js_endpoints(source: str) -> set[Endpoint]:
    cleaned = _strip_js_comments(source)
    endpoints: set[Endpoint] = set()
    consumed_spans: list[tuple[int, int]] = []

    for match in _JS_METHOD_AND_PATH_RE.finditer(cleaned):
        method = match.group(1).upper()
        path = match.group(2)
        if method in HTTP_METHODS and path.startswith(("/", "./")):
            endpoints.add((method, normalize_path(path)))
            consumed_spans.append(match.span())

    for match in _JS_PATH_AND_METHOD_RE.finditer(cleaned):
        path = match.group(1)
        method = match.group(2).upper()
        if method in HTTP_METHODS and path.startswith(("/", "./")):
            endpoints.add((method, normalize_path(path)))
            consumed_spans.append(match.span())

    for match in _JS_PATH_ONLY_RE.finditer(cleaned):
        start, end = match.span()
        if any(cs <= start and end <= ce for cs, ce in consumed_spans):
            continue
        path = match.group(1)
        if not path.startswith(("/", "./")):
            continue
        line_start = cleaned.rfind("\n", 0, start) + 1
        line_prefix = cleaned[line_start:start]
        method_match = _JS_METHOD_ONLY_RE.search(line_prefix)
        method = method_match.group(1).upper() if method_match else "GET"
        if method not in HTTP_METHODS:
            method = "GET"
        endpoints.add((method, normalize_path(path)))

    return endpoints


def _iter_source_files(sources: Sequence[str | Path]) -> list[Path]:
    files: list[Path] = []
    seen: set[Path] = set()
    for src in sources:
        p = Path(src)
        if p.is_file():
            rp = p.resolve()
            if rp not in seen and p.suffix.lower() in (".py", ".js", ".mjs"):
                seen.add(rp)
                files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if any(part in SKIP_DIRS for part in child.parts):
                    continue
                if child.is_file() and child.suffix.lower() in (".py", ".js", ".mjs"):
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        files.append(child)
    return files


def scan_source_endpoints(sources: Sequence[str | Path]) -> set[Endpoint]:
    endpoints: set[Endpoint] = set()
    for file_path in _iter_source_files(sources):
        text = file_path.read_text(encoding="utf-8")
        if file_path.suffix.lower() == ".py":
            endpoints.update(scan_python_endpoints(text))
        else:
            endpoints.update(scan_js_endpoints(text))
    return endpoints


def compare_contracts(
    contracts_file: str | Path,
    sources: Sequence[str | Path],
) -> ContractDiffReport:
    documented = load_contracts_file(contracts_file)
    implemented = scan_source_endpoints(sources)
    missing_from_docs = sorted(_format_endpoint(ep) for ep in (implemented - documented))
    phantom_in_docs = sorted(_format_endpoint(ep) for ep in (documented - implemented))
    return ContractDiffReport(
        documented_count=len(documented),
        implemented_count=len(implemented),
        missing_from_docs=missing_from_docs,
        phantom_in_docs=phantom_in_docs,
        passed=(not missing_from_docs and not phantom_in_docs),
    )


def format_contract_diff_markdown(report: ContractDiffReport) -> str:
    verdict = "PASS" if report.passed else "FAIL"
    lines = [
        f"## API Contract Drift Gate — **{verdict}** "
        f"(`{report.documented_count}` documented, `{report.implemented_count}` implemented)",
    ]
    if report.missing_from_docs:
        lines.extend(["", "### Missing From Docs (Implemented Only)"])
        for item in report.missing_from_docs:
            lines.append(f"- `{item}`")
    if report.phantom_in_docs:
        lines.extend(["", "### Phantom In Docs (Documented Only)"])
        for item in report.phantom_in_docs:
            lines.append(f"- `{item}`")
    if report.passed:
        lines.extend(["", "All documented and implemented HTTP contracts match."])
    return "\n".join(lines)
