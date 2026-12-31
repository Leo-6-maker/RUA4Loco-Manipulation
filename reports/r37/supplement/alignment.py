"""Read-only timing sensitivity. Keep every observation, command, pose and old verdict fixed.

Incoming contact in record k belongs to the completed step. Alternate labels below
attribute mask k+1 to the interval starting at k. This is never a policy input.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from research.r37.records import J1, REPORT, check, csvfile, rows

from .sources import BASE, observed, output, stamp, state


def by_name(file, mode=None):
    result = defaultdict(list)
    for r in rows(BASE / file):
        if mode is None or r["mode"] == mode:
            result[r["name"]].append(r)
    return result


def series(s, shift):
    # Do not invent an outgoing step for the last state.
    p = s[shift:, 59].astype(int)
    b = s[shift:, 61].astype(int)
    z = s[: len(p), 51]
    dual = (p == 3) & (b == 0)
    high = dual & (z >= 0.58)
    down = (p == 0) & (b != 0)
    prefix = np.r_[0, np.cumsum(down)]
    strict = np.zeros(len(p), dtype=bool)
    strict[24:] = prefix[25:] - prefix[:-25] == 25
    cls = np.select([high, dual, strict, down, b != 0, p != 0], [0, 1, 2, 3, 4, 5], default=6)
    return dict(p=p, b=b, dual=dual, high=high, down=down, strict=strict, cls=cls)


CLASSES = ("high", "dual", "strict", "supported", "loaded_pad", "single_air", "unheld_air")


def first_ms(mask, i, end):
    if i is None:
        return None
    at = np.flatnonzero(mask[i:end])
    return 2 * (i + int(at[0])) if len(at) else None


def segment(a, lo, hi):
    start = first_ms(a["dual"], lo, hi)
    mark = start // 2 if start is not None else None
    loss = first_ms(a["down"], mark, hi)
    gap = None
    if loss is not None:
        gap = 2 * (mark + 1 + int(np.flatnonzero(a["p"][mark : loss // 2])[-1]))
    return dict(
        first_dual_air_ms=start,
        first_lift_ms=first_ms(a["high"], lo, hi),
        first_loss_ms=loss,
        confirmed_loss_ms=first_ms(a["strict"], mark, hi),
        detach_ms=gap,
    )


def placement(a, s, start, end, goal):
    check(start >= 0 and end - start == 100, "nonstandard window")
    if end > len(a["p"]):
        return dict(pads=None, no_B=None, local=None)
    k = slice(start, end)
    pad = int(np.count_nonzero(a["p"][k]))
    no_b = int(np.count_nonzero((a["b"][k] & 4) == 0))
    xy = np.linalg.norm(s[k, 49:51] - goal, axis=1).max()
    speed = np.linalg.norm(s[k, 56:59], axis=1).max()
    return dict(
        pads=pad, no_B=no_b, local=int(not pad and not no_b and xy <= 0.015 and speed < 0.015)
    )


def tail(a, s, grips, gy):
    """Reconstruct the last-window chain independently, including close-after-release."""
    n = 21000
    if len(a["p"]) < n:
        return {k: None for k in ("pads", "no_B", "local", "chain", "window", "valid_releases")}
    attempts = []
    for step, width in grips:
        if not 0 <= step < n:
            continue
        if width < 0.020 and (not attempts or attempts[-1][1] is not None):
            attempts.append([step, None])
        if width >= 0.035 and attempts and attempts[-1][1] is None:
            attempts[-1][1] = step
    credit = np.zeros(n, dtype=bool)
    valid = 0
    contact = a["p"] != 0
    for j, (lo, op) in enumerate(attempts):
        end = attempts[j + 1][0] if j + 1 < len(attempts) else n
        if op is None or not contact[op]:
            continue
        ups = np.flatnonzero(a["high"][lo:op])
        free = np.flatnonzero(~contact[op + 1 : end])
        if len(ups) and len(free) and contact[lo + int(ups[-1]) : op].all():
            valid += 1
            credit[op + 1 + int(free[0]) : end] = True
    w = placement(a, s, 20900, n, (0.425, gy))
    ok = int(credit[20900:].all())
    return dict(w, chain=ok, window=ok * w["local"], valid_releases=valid)


def pair(rec, before, after):
    return {
        **rec,
        **{"row_" + k: v for k, v in before.items()},
        **{"step_" + k: v for k, v in after.items()},
    }


def fmt(value):
    return "NA" if value is None else str(value)


def audit(out):
    tables = defaultdict(list)
    verify = by_name("sense/verification.csv", "published")
    hold = by_name("sense/hold_decisions.csv")
    segments = by_name("sense/hold_segments.csv")
    spans = by_name("sense/hold_spans.csv")
    steps = by_name("reach/steps.csv")
    ledger = {
        f"{stage}-{int(r['order']):02d}": r
        for stage, root in [("D", REPORT / "D"), ("V", REPORT / "V"), ("J1", J1)]
        for r in rows(root / "ledger.csv")
    }
    ticks = 0
    for tag, p, _, _, _ in observed():
        name = tag["name"]
        origin = stamp(p)
        if origin is None:
            check(
                tag["group"] == "R34"
                and all(not t[name] for t in (hold, segments, spans, verify, steps)),
                "unanchored",
            )
            continue
        s = state(p)[origin:]
        a, b = (series(s, h) for h in (0, 1))
        base = dict(name=name, group=tag["group"])
        for r in verify[name]:
            k = 5 * int(r["tick"])
            g = json.loads(r["goal"])
            row, alt = (placement(m, s, k - 100, k, g) for m in (a, b))
            for key, col in (
                ("pads", "pad_frames"),
                ("no_B", "missing_B_frames"),
                ("local", "truth"),
            ):
                check(fmt(row[key]) == r[col], "prior mismatch")
            tables["preceding"].append(
                pair(dict(base, tick=r["tick"], cohort=r["cohort"]), row, alt)
            )
        for r in hold[name] + steps[name]:
            k = 5 * int(r["tick"])
            det = "point" in r
            if det:
                check(
                    (a["p"][k], a["b"][k]) == (int(r["pads"]), int(r["support"])), "detector masks"
                )

            def read(m, k=k):
                if k >= len(m["p"]):
                    return dict(pad=None, surface=None, label=None)
                return dict(pad=m["p"][k], surface=m["b"][k], label=CLASSES[m["cls"][k]])

            info = dict(
                base,
                tick=r["tick"],
                context=r["point"] if det else "placement",
                branch_loss=r.get("branch_loss"),
                choice=r.get("action"),
            )
            tables["points"].append(pair(info, read(a), read(b)))
        for r in segments[name]:
            i, j = int(r["first_up_ms"]) // 2, int(r["until_ms"]) // 2
            row, alt = (segment(m, i, j) for m in (a, b))
            check(all(fmt(v) == r[k] for k, v in row.items()), "loss segment")
            tables["segments"].append(
                pair(
                    dict(
                        base,
                        close_ms=r["close_ms"],
                        until_ms=r["until_ms"],
                        unobserved_final_steps=max(0, j - len(b["p"])),
                    ),
                    row,
                    alt,
                )
            )
        for r in spans[name]:
            t, u = int(r["start_tick"]), int(r["until_tick"])
            if r["published"] != "1":
                continue
            ticks += u - t
            steps_at = 5 * np.arange(t, u)
            old = CLASSES.index(r["state"])
            check((a["cls"][steps_at] == old).all(), "misaligned span")
            for k in steps_at:
                if k < len(b["p"]) and b["cls"][k] == old:
                    continue
                tables["changed_ticks"].append(
                    dict(
                        base,
                        close_ms=r["close_ms"],
                        tick=k // 5,
                        selected=r["selected"],
                        after_suspended=r["after_suspended"],
                        row_label=r["state"],
                        step_label=CLASSES[b["cls"][k]] if k < len(b["p"]) else None,
                        H26=r["H26"],
                        W30=r["W30"],
                        T3=r["T3"],
                    )
                )
        if tag["group"] != "R34":
            r = ledger[name]
            grip = [
                (int(x["step"]) - origin, float(x["grip"]))
                for x in rows(p / "events.csv")
                if x["event"] == "grip"
            ]
            gy = 0.74 if tag["template"] == "F4" else 1.12 if tag["template"] == "SL" else 0.9
            row, alt = (tail(m, s, grip, gy) for m in (a, b))
            check(fmt(row["window"]) == r["physical_window_42"], "terminal mismatch " + name)
            if row["window"] is not None:
                check(
                    float(r["goal_y_m"]) == gy and int(r["releases"]) == row["valid_releases"],
                    "terminal schedule " + name,
                )
            tables["terminal"].append(
                pair(
                    dict(
                        base,
                        goal_y_m=gy,
                        available_rows=len(s),
                        original_safe=r["safe"],
                        original_at42=r["at42"],
                    ),
                    row,
                    alt,
                )
            )
    check(
        ticks == 265029
        and all(
            len(tables[n]) == count
            for n, count in dict(preceding=219, points=975, segments=272, terminal=71).items()
        ),
        "population",
    )
    for table, records in tables.items():
        csvfile(out / (table + ".csv"), records)
        print(table, len(records))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("destination", type=Path)
    audit(output(ap.parse_args().destination))
