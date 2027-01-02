"""SL only. Episode state machine, full-tail recheck and failure accounting.

Reuse the repository wrist-geometry witness only for the measured exit cross-check.
No new dynamics. All event times in this table are task-relative milliseconds.
"""

import argparse
import csv
import math
from pathlib import Path

from .archives import cases, digest, load, pause_if_busy, require, save
from .onset import STATE

LIMIT = 21000


def settled(row):
    return bool(
        int(row[61]) & 4
        and row[59] == 0
        and math.hypot(row[49] - 0.425, row[50] - 1.120) <= 0.015
        and math.hypot(*row[56:59]) < 0.015
    )


def measure_sl(rows, grips):
    """One-pass scalar reconstruction. Final close resets all release evidence."""
    support = None
    lifted = contact_at_open = chain = False
    run = 0
    start = None
    attempts = []
    first_window = None
    floor = None
    unsafe = False
    n = 0
    for k, r in enumerate(rows):
        n += 1
        support = int(r[61])
        pad = int(r[59])
        if floor is None and support & 2:
            floor = 2 * k
        if (
            r[5] > 0
            or r[6] > 0
            or support & 2
            or (r[4] != 15 and not int(r[7]) & 8)
            or not 0.16 < r[10] < 0.5
            or r[62] > 28
            or r[63] > 100
        ):
            unsafe = True
        if k >= LIMIT:
            continue
        if k in grips:
            if grips[k] < 0.020 and (not attempts or attempts[-1]["open"] is not None):
                lifted = chain = contact_at_open = False
                start = k
                attempts.append(
                    dict(close=2 * k, b=bool(support & 4), lift=None, open=None, detach=None)
                )
            elif grips[k] >= 0.035 and attempts and attempts[-1]["open"] is None:
                attempts[-1]["open"] = 2 * k
                contact_at_open = bool(pad)
        if attempts:
            active = attempts[-1]
            if active["open"] is None:
                if pad == 3 and support == 0 and r[51] >= 0.58:
                    lifted = True
                    if active["lift"] is None:
                        active["lift"] = 2 * k
                if pad == 0:
                    lifted = False
            elif pad == 0 and contact_at_open and active["detach"] is None:
                active["detach"] = 2 * k
                chain = lifted
        run = run + 1 if chain and settled(r) else 0
        if run == 100 and first_window is None:
            first_window = (k + 1) * 2
    require(n >= LIMIT, "incomplete")
    last = attempts[-1] if attempts else {}
    b = [a for a in attempts[1:] if a["b"]]
    return dict(
        at42=int(run >= 100 and not unsafe),
        floor_ms=floor,
        first_ms=first_window,
        b_closes=len(b),
        b_lifts=sum(a["lift"] is not None for a in b),
        b_close_ms=b[0]["close"] if b else None,
        b_lift_ms=next((a["lift"] for a in b if a["lift"] is not None), None),
        last_open_ms=last.get("open"),
        detach_ms=last.get("detach"),
        suffix_ms=run * 2,
        last_chain=int(chain),
        last_close_ms=None if start is None else start * 2,
    )


def classify(a):
    if a["at42"]:
        if a["J"]:
            return "joint"
        return "exit_missing" if not a["exit42"] else "accept_missing"
    if a["floor_ms"] is not None:
        if a["b_close_ms"] is None or a["floor_ms"] < a["b_close_ms"]:
            return "floor_before_B_close"
        return "floor_after_B_close"
    if a["b_lift_ms"] is None:
        if a["b_close_ms"] is not None:
            return "B_close_no_relift"
        return "no_B_close"
    if a["last_open_ms"] is None:
        return "relift_no_last_open"
    if not a["last_chain"]:
        return "relift_chain_invalid"
    if a["detach_ms"] > 41800:
        return "relift_detach_too_late"
    if a["suffix_ms"]:
        return "relift_short_suffix"
    return "relift_not_settled"


def grade(folder, r, seal):
    from research.r37 import retreat

    require(digest(folder / "hashes.json") == seal, "seal")
    hashes = load(folder / "hashes.json")
    for f in ("markers.csv", "events.csv", "states.bin", "physical.json"):
        require(hashes[f] == digest(folder / f), "raw:" + f)
    origin = int(r["origin_step"])
    with (folder / "events.csv").open() as f:
        events = list(csv.DictReader(f))
    grips = {int(e["step"]) - origin: float(e["grip"]) for e in events if e["event"] == "grip"}
    with (folder / "states.bin").open("rb") as f:
        f.seek(origin * STATE.size)
        a = measure_sl(STATE.iter_unpack(f.read()), grips)
    witness = retreat.independent(
        folder, "SL", origin, int(r["exit_code"]), load(folder / "physical.json")
    )
    m = witness["facts"]
    w = witness["exit"]
    require(
        m["clean_end"] and not m["safety_stop"] and int(r["exit_code"]) == 0,
        "protection or truncation",
    )
    for left, right in (
        ("first_ms", "first_window_ms"),
        ("b_closes", "b_regrasp"),
        ("b_lifts", "b_relift"),
        ("at42", "at42"),
        ("last_chain", "last_chain"),
        ("floor_ms", "floor_ms"),
        ("last_open_ms", "last_open_ms"),
        ("detach_ms", "last_detach_ms"),
    ):
        require(a[left] == m[right], "witness:" + left)
    a.update(
        exit42=int(w["measured_exit42"]),
        exit_ms=w["exit_confirmed_ms"],
        tail_clear=None if w["tail_clear"] is None else int(w["tail_clear"]),
        carry=int(m["carry"]),
        carry_ms=m["carry_ms"],
        recontacts=m["recontacts"],
        bad_position=m["bad_position"],
        bad_speed=m["bad_speed"],
        bad_pad=m["bad_pad"],
        bad_support=m["bad_support"],
        accept=int(r["full_acceptance"]),
        phase_end=r["final_phase"],
        abort=r["abort_reason"],
        claim=r["credible_claim"],
    )
    a["J"] = int(a["at42"] and a["exit42"] and a["accept"])
    for left, right in (
        ("at42", "at42"),
        ("J", "J"),
        ("exit42", "measured_exit42"),
        ("first_ms", "first_settled_ms"),
        ("carry", "carry"),
        ("b_closes", "b_regrasp"),
        ("b_lifts", "b_relift"),
    ):
        require(("NA" if a[left] is None else str(a[left])) == r[right], "ledger:" + left)
    require(int(a["floor_ms"] is not None) == int(r["floor_drop"]), "floor")
    return dict(**a, stage_loss=classify(a))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("dynamics", nargs="+", type=Path)
    a = p.parse_args()
    seals = {}
    for path in a.dynamics:
        with path.open() as f:
            for z in csv.DictReader(f):
                key = z["cohort"], z["order"]
                require(key not in seals, "duplicate")
                seals[key] = z["seal"]
    rows = []
    for k, d, r, _ in cases(a.root, "all"):
        seal = seals.pop((k["cohort"], k["order"]))
        if k["outcome"] == "NA":
            rows.append(dict(**k, stage_loss="unknown"))
            continue
        pause_if_busy()
        result = grade(d, r, seal)
        rows.append(dict(**k, **result))
        print(k["cohort"], k["order"], result["stage_loss"], flush=True)
    require(not seals, "extra")
    save(a.output, rows)


if __name__ == "__main__":
    main()
