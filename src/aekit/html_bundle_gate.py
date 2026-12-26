from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

_EXPLICIT_PLACEHOLDERS: tuple[str, ...] = ("__INLINE_STYLE__", "__INLINE_SCRIPT__")
_MUSTACHE_RE = re.compile(r"\{\{[^{}]+\}\}")
_HANDLER_ATTR_RE = re.compile(r"^on[a-z]+$", re.IGNORECASE)
_API_URL_RE = re.compile(r"(?:\./|/)api/(?:\$\{[^}]+\}|\{[^}]+\}|[A-Za-z0-9_.\-/:])+")
_WS_RE = re.compile(r"\s+")
_PARAM_RE = re.compile(r"\$\{[^}]+\}|\{[^}]+\}")


@dataclass(frozen=True)
class HtmlParityReport:
    leftover_placeholders: list[str] = field(default_factory=list)
    missing_ids: list[str] = field(default_factory=list)
    extra_ids: list[str] = field(default_factory=list)
    missing_handlers: list[str] = field(default_factory=list)
    extra_handlers: list[str] = field(default_factory=list)
    missing_api_urls: list[str] = field(default_factory=list)
    extra_api_urls: list[str] = field(default_factory=list)
    passed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "leftover_placeholders": list(self.leftover_placeholders),
            "missing_ids": list(self.missing_ids),
            "extra_ids": list(self.extra_ids),
            "missing_handlers": list(self.missing_handlers),
            "extra_handlers": list(self.extra_handlers),
            "missing_api_urls": list(self.missing_api_urls),
            "extra_api_urls": list(self.extra_api_urls),
            "passed": self.passed,
        }


class _HtmlBundleParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.handlers: set[str] = set()
        self.mustache_placeholders: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "script":
            self._in_script = True
        for name, value in attrs:
            attr_lower = name.lower()
            if attr_lower == "id" and value:
                cleaned = value.strip()
                if cleaned:
                    self.ids.add(cleaned)
            if _HANDLER_ATTR_RE.match(attr_lower) and value is not None:
                norm_val = _WS_RE.sub(" ", value).strip()
                self.handlers.add(f'{attr_lower}="{norm_val}"')
            if value:
                for match in _MUSTACHE_RE.finditer(value):
                    self.mustache_placeholders.append(match.group(0))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() == "script":
            self._in_script = False

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            return
        for match in _MUSTACHE_RE.finditer(data):
            self.mustache_placeholders.append(match.group(0))


def _normalize_api_url(raw: str) -> str:
    url = raw.strip()
    if url.startswith("./"):
        url = url[1:]
    url = url.split("?", 1)[0].split("#", 1)[0]
    url = _PARAM_RE.sub("{param}", url)
    url = url.rstrip(".,;:)'\"`")
    if len(url) > 1:
        url = url.rstrip("/")
    return url


def extract_api_urls(html_text: str) -> set[str]:
    urls: set[str] = set()
    for match in _API_URL_RE.finditer(html_text):
        norm = _normalize_api_url(match.group(0))
        if norm.startswith("/api/"):
            urls.add(norm)
    return urls


def find_leftover_placeholders(html_text: str, parser: _HtmlBundleParser) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for marker in _EXPLICIT_PLACEHOLDERS:
        if marker in html_text and marker not in seen:
            seen.add(marker)
            found.append(marker)
    for token in parser.mustache_placeholders:
        if token not in seen:
            seen.add(token)
            found.append(token)
    return sorted(found)


def _parse_html(html_text: str) -> _HtmlBundleParser:
    parser = _HtmlBundleParser()
    parser.feed(html_text)
    parser.close()
    return parser


def compare_html_strings(baseline_html: str, candidate_html: str) -> HtmlParityReport:
    base_parser = _parse_html(baseline_html)
    cand_parser = _parse_html(candidate_html)

    leftover_placeholders = find_leftover_placeholders(candidate_html, cand_parser)

    missing_ids = sorted(base_parser.ids - cand_parser.ids)
    extra_ids = sorted(cand_parser.ids - base_parser.ids)

    missing_handlers = sorted(base_parser.handlers - cand_parser.handlers)
    extra_handlers = sorted(cand_parser.handlers - base_parser.handlers)

    base_apis = extract_api_urls(baseline_html)
    cand_apis = extract_api_urls(candidate_html)
    missing_api_urls = sorted(base_apis - cand_apis)
    extra_api_urls = sorted(cand_apis - base_apis)

    passed = not (
        leftover_placeholders
        or missing_ids
        or extra_ids
        or missing_handlers
        or extra_handlers
        or missing_api_urls
        or extra_api_urls
    )
    return HtmlParityReport(
        leftover_placeholders=leftover_placeholders,
        missing_ids=missing_ids,
        extra_ids=extra_ids,
        missing_handlers=missing_handlers,
        extra_handlers=extra_handlers,
        missing_api_urls=missing_api_urls,
        extra_api_urls=extra_api_urls,
        passed=passed,
    )


def compare_html_bundles(
    baseline_path: str | Path,
    candidate_path: str | Path,
) -> HtmlParityReport:
    base_text = Path(baseline_path).read_text(encoding="utf-8")
    cand_text = Path(candidate_path).read_text(encoding="utf-8")
    return compare_html_strings(base_text, cand_text)


def format_html_parity_markdown(report: HtmlParityReport) -> str:
    verdict = "PASS" if report.passed else "FAIL"
    lines = [f"## HTML Bundle Parity Gate — **{verdict}**"]
    sections = (
        ("Leftover Placeholders", report.leftover_placeholders),
        ("Missing DOM IDs", report.missing_ids),
        ("Extra DOM IDs", report.extra_ids),
        ("Missing Inline Handlers", report.missing_handlers),
        ("Extra Inline Handlers", report.extra_handlers),
        ("Missing API URLs", report.missing_api_urls),
        ("Extra API URLs", report.extra_api_urls),
    )
    for title, items in sections:
        if items:
            lines.extend(["", f"### {title}"])
            for item in items:
                lines.append(f"- `{item}`")
    if report.passed:
        lines.extend(["", "Baseline and candidate HTML bundles are structurally equivalent."])
    return "\n".join(lines)
