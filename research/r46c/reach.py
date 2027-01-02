"""S1 exploratory vote in the fixed parallel layout. No action channel."""

from math import isfinite
from statistics import median

NOMINAL_REACH_M = 0.435


def reach(rows):
    """Caller must supply the six S0-validated visible frames, not plant rows."""
    if len(rows) != 6 or any(
        len(r) != 52 or not isfinite(r[8]) or not isfinite(r[15]) for r in rows
    ):
        return None, None
    arm = median(r[8] - r[15] for r in rows)
    return arm, ("soft_start" if arm >= NOMINAL_REACH_M else "unchanged")
