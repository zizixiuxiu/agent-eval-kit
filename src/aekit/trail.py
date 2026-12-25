from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_WS_CTRL_RE = re.compile(r"[\t\r\n]+")
_FORMULA_PREFIXES = ("=", "+", "-", "@")


def sanitize_tsv_cell(val: Any) -> str:
    if val is None:
        return ""
    text = _WS_CTRL_RE.sub(" ", str(val)).strip()
    if text and text[0] in _FORMULA_PREFIXES:
        return "'" + text
    return text


def append_tsv_rows(
    path: Path | str,
    columns: Sequence[str],
    rows: Sequence[Mapping[str, Any]],
) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not target.exists() or target.stat().st_size == 0
    with target.open("a", encoding="utf-8", newline="") as handle:
        if needs_header:
            handle.write("\t".join(columns) + "\n")
        for row in rows:
            cells = [sanitize_tsv_cell(row.get(col, "")) for col in columns]
            handle.write("\t".join(cells) + "\n")


def read_tsv_tail(path: Path | str, *, tail: int = 20) -> list[dict[str, str]]:
    target = Path(path)
    if not target.exists() or tail <= 0:
        return []
    lines = target.read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    header = lines[0].split("\t")
    selected = lines[1:][-tail:]
    records: list[dict[str, str]] = []
    for line in selected:
        if not line:
            continue
        parts = line.split("\t")
        records.append(
            {col: parts[idx] if idx < len(parts) else "" for idx, col in enumerate(header)}
        )
    return records


def save_json_atomic(path: Path | str, payload: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def format_trail_markdown(rows: Sequence[Mapping[str, str]]) -> str:
    if not rows:
        return "No trail records found."
    columns = list(rows[0].keys())
    lines = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row.get(c, "") for c in columns) + " |")
    return "\n".join(lines)
