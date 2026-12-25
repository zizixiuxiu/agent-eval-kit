from __future__ import annotations

import math


def compute_tolerance_match(actual: float, expected: float, tolerance: float = 0.0) -> bool:
    if not (math.isfinite(actual) and math.isfinite(expected) and math.isfinite(tolerance)):
        return False
    if tolerance < 0.0:
        return False
    return abs(actual - expected) <= tolerance
