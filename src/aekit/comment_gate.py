from __future__ import annotations

import ast
import io
import tokenize
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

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

_REGEX_PREV_KEYWORDS: frozenset[str] = frozenset(
    {
        "return",
        "case",
        "throw",
        "in",
        "of",
        "typeof",
        "void",
        "delete",
        "yield",
        "await",
        "new",
        "else",
        "do",
    }
)

_REGEX_PREV_PUNCT: frozenset[str] = frozenset("([{,;:?!=&|^~+-*%<>")

ViolationKind = Literal["comment", "docstring", "syntax_error", "token_error"]


@dataclass(frozen=True)
class CommentViolation:
    file: str
    line: int
    kind: ViolationKind
    detail: str = ""


@dataclass(frozen=True)
class CommentGateReport:
    files_checked: int
    ok: bool
    violations: list[CommentViolation] = field(default_factory=list)


def check_python_source(
    source: str,
    path: str = "<string>",
    *,
    allow_shebang: bool = True,
    allow_docstrings: bool = False,
) -> list[CommentViolation]:
    violations: list[CommentViolation] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except tokenize.TokenError as exc:
        return [CommentViolation(file=path, line=0, kind="token_error", detail=str(exc))]

    for tok in tokens:
        if tok.type == tokenize.COMMENT:
            if allow_shebang and tok.start[0] == 1 and tok.string.startswith("#!"):
                continue
            violations.append(CommentViolation(file=path, line=tok.start[0], kind="comment"))

    if allow_docstrings:
        return violations

    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        violations.append(
            CommentViolation(
                file=path,
                line=exc.lineno or 0,
                kind="syntax_error",
                detail=exc.msg or "",
            )
        )
        return violations

    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and (
            ast.get_docstring(node, clean=False) is not None
        ):
            lineno = getattr(node, "lineno", 1)
            if node.body and isinstance(node.body[0], ast.Expr):
                lineno = node.body[0].lineno
            violations.append(
                CommentViolation(
                    file=path,
                    line=lineno,
                    kind="docstring",
                    detail=type(node).__name__,
                )
            )
    return violations


def _is_ident_start(ch: str) -> bool:
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch in {"_", "$"}


def _is_ident_part(ch: str) -> bool:
    return _is_ident_start(ch) or ("0" <= ch <= "9")


def _is_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


def _can_start_regex(prev_kind: str, prev_val: str) -> bool:
    if prev_kind == "start":
        return True
    if prev_kind == "punct":
        return prev_val in _REGEX_PREV_PUNCT
    if prev_kind == "ident":
        return prev_val in _REGEX_PREV_KEYWORDS
    return False


def check_js_source(
    source: str,
    path: str = "<string>",
    *,
    allow_shebang: bool = True,
) -> list[CommentViolation]:
    violations: list[CommentViolation] = []
    n = len(source)
    i = 0
    line = 1
    prev_kind = "start"
    prev_val = ""
    template_brace_stack: list[int] = []

    if source.startswith("#!"):
        if not allow_shebang:
            violations.append(CommentViolation(file=path, line=1, kind="comment", detail="shebang"))
        while i < n and source[i] != "\n":
            i += 1
        if i < n and source[i] == "\n":
            line += 1
            i += 1

    def scan_template_text() -> None:
        nonlocal i, line, prev_kind, prev_val
        while i < n:
            ch = source[i]
            if ch == "\\":
                i += 1
                if i < n:
                    if source[i] == "\n":
                        line += 1
                    i += 1
                continue
            if ch == "`":
                i += 1
                prev_kind = "literal"
                prev_val = "template"
                return
            if ch == "$" and i + 1 < n and source[i + 1] == "{":
                i += 2
                template_brace_stack.append(1)
                prev_kind = "punct"
                prev_val = "{"
                return
            if ch == "\n":
                line += 1
            i += 1

    while i < n:
        ch = source[i]

        if ch in {" ", "\t", "\r", "\f", "\v"}:
            i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            violations.append(CommentViolation(file=path, line=line, kind="comment"))
            i += 2
            while i < n and source[i] != "\n":
                i += 1
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            violations.append(CommentViolation(file=path, line=line, kind="comment"))
            i += 2
            while i < n:
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    i += 2
                    break
                if source[i] == "\n":
                    line += 1
                i += 1
            continue

        if ch in {"'", '"'}:
            quote = ch
            i += 1
            while i < n:
                c = source[i]
                if c == "\\":
                    i += 1
                    if i < n:
                        if source[i] == "\n":
                            line += 1
                        i += 1
                    continue
                if c == "\n":
                    line += 1
                i += 1
                if c == quote:
                    break
            prev_kind = "literal"
            prev_val = "string"
            continue

        if ch == "`":
            i += 1
            scan_template_text()
            continue

        if ch == "{":
            if template_brace_stack:
                template_brace_stack[-1] += 1
            i += 1
            prev_kind = "punct"
            prev_val = "{"
            continue

        if ch == "}":
            i += 1
            if template_brace_stack:
                template_brace_stack[-1] -= 1
                if template_brace_stack[-1] == 0:
                    template_brace_stack.pop()
                    scan_template_text()
                    continue
            prev_kind = "punct"
            prev_val = "}"
            continue

        if ch == "/" and _can_start_regex(prev_kind, prev_val):
            i += 1
            in_class = False
            while i < n:
                c = source[i]
                if c == "\\":
                    i += 1
                    if i < n:
                        if source[i] == "\n":
                            line += 1
                        i += 1
                    continue
                if c == "\n":
                    line += 1
                    i += 1
                    break
                if c == "[":
                    in_class = True
                    i += 1
                    continue
                if c == "]":
                    in_class = False
                    i += 1
                    continue
                if c == "/" and not in_class:
                    i += 1
                    while i < n and _is_ident_part(source[i]):
                        i += 1
                    break
                i += 1
            prev_kind = "literal"
            prev_val = "regex"
            continue

        if _is_ident_start(ch):
            start = i
            i += 1
            while i < n and _is_ident_part(source[i]):
                i += 1
            prev_kind = "ident"
            prev_val = source[start:i]
            continue

        if _is_digit(ch):
            i += 1
            while i < n and (_is_ident_part(source[i]) or source[i] == "."):
                i += 1
            prev_kind = "literal"
            prev_val = "number"
            continue

        if ch == "+" and i + 1 < n and source[i + 1] == "+":
            i += 2
            prev_kind = "postfix"
            prev_val = "++"
            continue

        if ch == "-" and i + 1 < n and source[i + 1] == "-":
            i += 2
            prev_kind = "postfix"
            prev_val = "--"
            continue

        i += 1
        prev_kind = "punct"
        prev_val = ch

    return violations


def collect_comment_files(
    targets: Sequence[Path | str],
    *,
    extensions: tuple[str, ...] = (".py", ".js", ".mjs"),
) -> list[Path]:
    ext_set = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions}
    seen: dict[Path, None] = {}
    for raw in targets:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            if p.suffix.lower() in ext_set:
                seen[p] = None
            continue
        for child in sorted(p.rglob("*")):
            if any(part in SKIP_DIRS for part in child.parts):
                continue
            if child.is_file() and child.suffix.lower() in ext_set:
                seen[child] = None
    return sorted(seen.keys())


def lint_comments(
    targets: Sequence[Path | str],
    *,
    extensions: tuple[str, ...] = (".py", ".js", ".mjs"),
    allow_shebang: bool = True,
    allow_docstrings: bool = False,
) -> CommentGateReport:
    files = collect_comment_files(targets or ["."], extensions=extensions)
    violations: list[CommentViolation] = []
    for fp in files:
        source = fp.read_text(encoding="utf-8")
        if fp.suffix.lower() == ".py":
            violations.extend(
                check_python_source(
                    source,
                    str(fp),
                    allow_shebang=allow_shebang,
                    allow_docstrings=allow_docstrings,
                )
            )
        else:
            violations.extend(check_js_source(source, str(fp), allow_shebang=allow_shebang))
    return CommentGateReport(
        files_checked=len(files),
        ok=not violations,
        violations=violations,
    )


def format_comment_gate_markdown(report: CommentGateReport) -> str:
    verdict = "PASS" if report.ok else "FAIL"
    lines = [
        f"## Zero-Comment Gate — **{verdict}** (`{report.files_checked}` files checked)",
        "",
    ]
    if not report.violations:
        lines.append("Zero comment/docstring violations detected.")
        return "\n".join(lines)
    lines.extend(["| File | Line | Kind | Detail |", "| --- | :---: | --- | --- |"])
    for v in report.violations:
        lines.append(f"| `{v.file}` | `{v.line}` | `{v.kind}` | {v.detail} |")
    lines.append("")
    lines.append(
        f"Total violations: `{len(report.violations)}` across `{report.files_checked}` files."
    )
    return "\n".join(lines)
