"""Multi-frame noise-resilient terminal verification guard (MV).

Prevents a single noisy camera spike (> 15 mm) or dropped/held camera frame on
an already-settled cube from triggering an irreversible time refusal
(unrecoverable_time_infeasible_b). Never relaxes placed_ok or claims success;
only delays refusal by up to 15 ticks (150 ms) until the current frame is fresh
and >= 2 distinct fresh unique-source frames confirm error > 15 mm (median > 15).
"""

from __future__ import annotations

from statistics import median

MAX_VERIFY_HOLDS = 15
VERIFY_HOLD_DEADLINE_TICK = 4170
VERIFY_WINDOW_TICKS = 20
ERROR_TOL_MM = 15.0


def should_hold_time_refusal(
    recent_views: tuple[tuple[int, int, float], ...],
    tick: int,
    hold_count: int,
    *,
    current_fresh: bool,
) -> tuple[bool, dict[str, object]]:
    """Decide whether to hold an irreversible Table B time refusal for 1 tick."""
    if tick >= VERIFY_HOLD_DEADLINE_TICK or hold_count >= MAX_VERIFY_HOLDS:
        return False, dict(reason="budget_or_deadline", hold_count=hold_count, n_views=0)

    if not current_fresh:
        return True, dict(
            reason="current_frame_not_fresh",
            hold_count=hold_count,
            n_views=len(recent_views),
        )

    by_source: dict[int, tuple[int, float]] = {}
    for k, src, err_mm in recent_views:
        if tick - VERIFY_WINDOW_TICKS < k <= tick:
            by_source[src] = (k, err_mm)
    ordered = [v for _, v in sorted(by_source.items())][-5:]
    errors = [err for _, err in ordered]
    over_count = sum(err > ERROR_TOL_MM for err in errors)
    med_err = median(errors) if errors else None

    if over_count < 2:
        return True, dict(
            reason="need_two_fresh_over_15mm",
            hold_count=hold_count,
            n_views=len(errors),
            over_count=over_count,
            median_mm=med_err,
            errors_mm=errors,
        )
    if med_err is not None and med_err <= ERROR_TOL_MM:
        return True, dict(
            reason="median_within_15mm",
            hold_count=hold_count,
            n_views=len(errors),
            over_count=over_count,
            median_mm=med_err,
            errors_mm=errors,
        )
    return False, dict(
        reason="confirmed_outside_15mm",
        hold_count=hold_count,
        n_views=len(errors),
        over_count=over_count,
        median_mm=med_err,
        errors_mm=errors,
    )
