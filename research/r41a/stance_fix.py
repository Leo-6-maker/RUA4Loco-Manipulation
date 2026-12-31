"""Bounded non-initial stance wait & locked refusal for R41-A (spec §0.4).

First PRE_GRASP continues to use original R39 S30 unchanged.
For any subsequent arm/grip/release proposal blocked by stance gate:
  - Starts a single physical-tick clock at the first blocked tick t0.
  - Up to and including t0 + 30 (exact boundary allowed), if stance recovers cleanly
    recomputes ONCE from fresh current feedback (never resending stale packets).
  - If still not clear at t0 + 30, OR if the clock skips past t0 + 30 (e.g. t0 + 31,
    even if stance is now clear), permanently locks refusal (ABORTED).
  - Never resets t0 on repeated/flickering blocks within the same phase sub-step.
  - Defers to stricter native protection, revocation, or 4200-tick deadline handling;
    final OP_RELEASE is emitted only when eligible and standing.
"""

from __future__ import annotations

from research.r39.stance import eligible
from rua.harness.mobile import standing

STANCE_CAP_TICKS = 30


def stance_clear(row) -> bool:
    """Exact mobile.py pre-write stance clearance check (deployable FEED only)."""
    return bool(standing(row) and row[28] == 15 and not row[38])


def stance_hold_action(start: int, cap: int, epoch_ok: bool, row) -> str:
    """Evaluate bounded non-initial stance hold on one physical feedback tick.

    Returns one of:
      - 'protection' | 'revoked' | 'deadline'  (defer to stricter original handling)
      - 'recompute'                            (recovered at t <= start + cap)
      - 'wait'                                 (still blocked and t < start + cap)
      - 'reject'                               (t >= start + cap while blocked, or t > start + cap)
    """
    t = int(row[0])
    if row[29]:
        return "protection"
    if row[4] != 2 or not epoch_ok:
        return "revoked"
    if t >= 4200:
        return "deadline"
    elapsed = t - start
    if elapsed > cap:
        # Jumped past boundary (e.g. tick 31 or skipped 30): expired even if clear now!
        return "reject"
    if elapsed <= cap and eligible(row) and stance_clear(row):
        return "recompute"
    if elapsed < cap:
        return "wait"
    return "reject"
