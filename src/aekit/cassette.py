from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

CassetteMode = Literal["replay", "record", "auto"]


class CassetteMissError(KeyError):
    """Raised in strict 'replay' mode when a request fingerprint is not recorded."""


def fingerprint_request(payload: dict[str, Any]) -> str:
    """Compute canonical SHA-256 fingerprint for a normalized LLM/Agent request."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


class LLMCassette:
    """VCR-style deterministic recorder/replayer eliminating flaky & costly live LLM calls in CI.

    Modes:
    - `record`: always call live fn and persist responses to JSON cassette file.
    - `replay`: never touch live network; fail fast with CassetteMissError if unrecorded.
    - `auto`: replay if recorded, otherwise call live fn once and save for future runs.
    """

    def __init__(self, cassette_path: Path | str, *, mode: CassetteMode = "auto") -> None:
        self.cassette_path = Path(cassette_path)
        self.mode = mode
        self._lock = threading.Lock()
        self._entries: dict[str, dict[str, Any]] = {}
        self.hits = 0
        self.misses = 0
        if self.cassette_path.exists():
            raw = json.loads(self.cassette_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._entries = {str(k): dict(v) for k, v in raw.items()}

    def _save(self) -> None:
        self.cassette_path.parent.mkdir(parents=True, exist_ok=True)
        self.cassette_path.write_text(
            json.dumps(self._entries, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def execute(
        self,
        request_payload: dict[str, Any],
        live_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Return (response_dict, replayed_from_cassette)."""
        key = fingerprint_request(request_payload)
        with self._lock:
            if self.mode in ("replay", "auto") and key in self._entries:
                self.hits += 1
                return dict(self._entries[key]), True

            self.misses += 1
            if self.mode == "replay":
                raise CassetteMissError(
                    f"No cassette entry found for digest={key} in {self.cassette_path}. "
                    "Re-run in 'record' or 'auto' mode to capture."
                )

        if live_fn is None:
            raise ValueError("live_fn is required when cassette misses in 'record'/'auto' mode")

        result = live_fn(request_payload)
        with self._lock:
            self._entries[key] = dict(result)
            self._save()
        return dict(result), False

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "recorded_entries": len(self._entries),
                "hits": self.hits,
                "misses": self.misses,
            }
