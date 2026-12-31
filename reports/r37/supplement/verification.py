"""S2 verification at real FSM gates, before joining a preceding physical window."""

from collections import Counter
from math import dist

import numpy as np

from research.r37.records import REPORT, check, rows

from .rules import Point, predict
from .sensing import target


def take(images, start, version, tick, selected, count=5):
    # Keep the first publication of each source during this verify interval.
    # Repeated last image on a dropped tick changes neither XY nor sample size.
    by_source = {}
    for i in range(start, tick + 1):
        f = images.get(i)
        if f is None or (selected and not f.selected) or f.source < version:
            continue
        check(f.tick == i and f.source <= i, "bad image clock")
        by_source.setdefault(f.source, (i, f.source, *f.pos[:2]))
    return tuple(list(by_source.values())[-count:])


def prior(s, k, goal, version):
    if not (k >= 100 and k - 100 >= 5 * version and k < len(s)):
        return dict(truth=None)
    a = s[k - 100 : k]
    xy = np.linalg.norm(a[:, 49:51] - goal, axis=1) * 1000
    speed = np.linalg.norm(a[:, 56:59], axis=1) * 1000
    support = np.count_nonzero((a[:, 61].astype(int) & 4) == 0)
    pads = np.count_nonzero(a[:, 59] != 0)
    return dict(
        truth=int(xy.max() <= 15 and speed.max() < 15 and support == 0 and pads == 0),
        peak_xy_mm=xy.max(),
        current_truth_mm=dist(s[k, 49:51], goal) * 1000,
        peak_speed_mm_s=speed.max(),
        missing_B_frames=int(support),
        pad_frames=int(pads),
    )


def classify(q, mode):
    z = predict(q)
    check(bool(z), "invalid input")
    p = q.images[0]
    n = q.images[-1]
    return dict(
        mode=mode,
        cohort="eligible" if q.tick < 4200 else "historical_late",
        version=q.version,
        goal=q.goal,
        entered=q.entered,
        tick=q.tick,
        speed_mm_s=q.speed,
        pads=q.pads,
        support=q.support,
        images=list(q.images),
        n=len(q.images),
        unique_xy=len({(x, y) for _, _, x, y in q.images}),
        age_ms=10 * (q.tick - n[1]),
        source_span_ms=10 * (n[1] - p[1]),
        collect_ms=10 * (n[0] - p[0]),
        oldest_to_decision_ms=10 * (q.tick - p[0]),
        wait_ms=10 * (q.tick - q.entered),
        extra_ms=0,
        **z,
    )


def decisions(tag, trace, actions, frames, s):
    table = {}
    if tag["group"] in ("D", "V"):
        table = {
            int(r["tick"]): r
            for r in rows(REPORT / tag["group"] / "verification.csv")
            if int(r["order"]) == tag["order"]
        }
    ordinal = 0
    missing = bool(trace and trace[-1][1] == "VERIFY_TERMINAL")
    records = []
    for (start, phase), (t, exit_) in zip(trace, trace[1:], strict=False):
        if phase != "VERIFY_TERMINAL" or exit_ == "SAFETY_STOP":
            continue
        check(t in frames and frames[t].selected and t - start >= 35, "ineligible exit")
        ordinal += 1
        frm = frames[t]
        version, goal = target(tag["template"], t)
        actions_now = [
            a
            for a in actions
            if a["tick"] == t and a["point"] in ("verify", "D3_recover_b", "refusal", "H2_selector")
        ]
        # Record the FSM decision. A non-pass can be a retry, not a terminal refusal.
        check(len(actions_now) == 1, ("ambiguous terminal", tag["name"], t, actions_now))
        a = actions_now[0]
        check((a["point"] == "verify") == (exit_ == "DONE"), "phase/decision mismatch")
        predicted = []
        for mode in ("published", "selected"):
            recent = take(frames, start, version, t, mode == "selected")
            q = Point(start, version, t, goal, frm.speed, frm.pads, frm.support, recent)
            pred = classify(q, mode)
            check(
                recent[-1][1] == frm.source
                and abs(pred["latest_mm"] - dist(frm.pos[:2], goal) * 1000) < 1e-8,
                "cross-target image",
            )
            predicted.append(pred)
        # Truth is attached only after all prediction methods read the common prefix.
        true = prior(s, 5 * t, goal, version)
        for z in predicted:
            if "xy_err_mm" in a:
                check(
                    abs(a["xy_err_mm"] - z["latest_mm"]) <= 0.005001,
                    ("archived XY mismatch", tag, t),
                )
            if table:
                old = table[t]
                check(
                    str(true["truth"]) == old["cutoff_pass"]
                    and z["S15"] == old["public_pass"]
                    and abs(float(old["visible_xy_mm"]) - z["latest_mm"]) < 1e-6,
                    "R37 original disagrees",
                )
            records.append(
                dict(
                    tag,
                    ordinal=ordinal,
                    point=a["point"],
                    exit=exit_,
                    reason=a.get("reason"),
                    actual=str(int(exit_ == "DONE")),
                    logged_xy_mm=a.get("xy_err_mm"),
                    samples20=take(frames, start, version, t, False, 20)
                    if z["mode"] == "published"
                    else None,
                    **z,
                    **true,
                )
            )
    return records, dict(
        verification_points=ordinal,
        pending_verify=missing,
        exited_before_4200=sum(v["tick"] < 4200 for v in records if v["mode"] == "published"),
        last_phase=trace[-1][1] if trace else None,
    )


def summary(records):
    print(
        "Verification",
        Counter((z["group"], z["cohort"]) for z in records if z["mode"] == "published"),
    )
    print(
        "original differences",
        [
            (z["name"], z["tick"], z["exit"])
            for z in records
            if z["actual"] != z["S15"] and z["mode"] == "published"
        ],
    )
