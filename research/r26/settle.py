"""Independent commitments. Predictions have no write authority. Units are mm and seconds."""

import numpy as np


def facts(times, tips, arms, forecast=None):
    t = np.asarray(times)
    x = np.asarray(tips)
    a = np.asarray(arms)
    if not (
        len(t) >= 2 and np.all(np.diff(t) > 0) and np.isfinite(x).all() and np.isfinite(a).all()
    ):
        return None

    def span(width):
        n = np.searchsorted(t, t[-1] - width, side="right") - 1
        if n < 0 or np.max(np.diff(t[n:])) > 0.040:
            return None
        return [
            float(np.max(np.linalg.norm(x[n:] - x[-1], axis=1))),
            float(np.max(abs(a[n:, :6] - a[-1, :6]))),
        ]

    short = span(0.0999)
    long = span(0.1999)
    if not short or not long:
        return None
    start = np.searchsorted(t, t[-1] - 0.0999, side="right") - 1
    speeds = np.linalg.norm(np.diff(x[start:], axis=0), axis=1) / np.diff(t[start:])
    peak = np.max(a[start:, 6:], axis=0)
    good_motion = bool(np.max(speeds) <= 3 and np.all(peak <= [0.005, 0.001, 0.005]))
    quiet = short[0] <= 0.15 and short[1] <= 0.0006 and good_motion
    # For the slow gravity mode use measured changes over 100 ms and 200 ms.
    # Ratio exp(-dt/tau)/(1-exp(-dt/tau)); tau=15/70 s, rounded upward.
    tail = max(short[0] / np.expm1(0.1 / 0.22), long[0] / np.expm1(0.2 / 0.22))
    return dict(
        peak_speed=float(max(speeds)),
        rates=peak.tolist(),
        short=short,
        long=long,
        quiet=bool(quiet),
        measured=bool(good_motion and long[0] <= 0.15 and long[1] <= 0.0006),
        trend=bool(quiet and tail <= 0.35),
        predicted=bool(quiet and tail <= 0.35 and forecast is not None and forecast <= 0.25),
        estimate=float(tail),
        model=forecast,
    )


def handoff(ack, retired, finished, refresh, eligible, warning):
    return dict(
        mode_confirmed=ack,
        old_intent_retired=retired,
        settled_observed=finished,
        needs_new_state=not refresh,
        risk_mm=warning,
        successor_eligible=eligible,
        may_submit=all(v is True for v in (ack, retired, finished, refresh, eligible)),
    )
