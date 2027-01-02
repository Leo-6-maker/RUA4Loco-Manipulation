"""Public tables only. Recount all denominators and the key cross-table checks."""

import json
import math
from collections import Counter
from statistics import median

from research.r46c.archives import require

from .guard import LIMIT, THRESHOLD
from .mechanism import scale
from .recount import OUT, link, migration, rows
from .sources import PUB, choose


def counts(g):
    return dict(
        n=len(g),
        at42=sum(int(r["at42"]) for r in g),
        joint_exit=sum(int(r["at42"]) * int(r["exit42"]) for r in g),
        J=sum(int(r["J"]) for r in g),
    )


def verify():
    m = migration()
    joined = link(rows(OUT / "prefix_check.csv"), rows(OUT / "v_clock.csv"))
    selection = choose(rows(PUB / "votes.csv"))
    require([r["source"] for r in selection] == [r["block"] for r in joined], "order")
    ids = {r["block"] for r in joined}
    geo = rows(OUT / "panel_v.csv")
    tail = rows(OUT / "panel_tail.csv")
    require(len(geo) == len(tail) == 16, "panel")
    for a, b, c in zip(joined, geo, tail, strict=True):
        require(
            a["block"] == b["block"] == c["block"]
            and a["accepted_ms"] == a["sl_ms"] == c["sl_relative_ms"]
            and int(a["old_knots"]) == 51
            and a["bind_ms"] == "10",
            "panel clocks",
        )
        require(
            b["at42"] == c["at42"]
            and b["J"] == c["historical_J"]
            and b["tap_mx"] == c["tap_mx"]
            and b["off_vx"] == c["off_vx"],
            "outcomes",
        )
        require(
            abs(float(b["integrated_error"])) < 1.0e-7
            and abs(
                float(b["tap_mx"])
                - float(b["off_mx"])
                - float(b["transport"])
                - float(b["residual"])
            )
            < 1.0e-6,
            "kinematics",
        )
    guard = rows(OUT / "guard.csv")
    require(len(guard) == len({v["run_id"] for v in guard}) == 847, "origin coverage")
    for g in guard:
        require(math.isclose(float(g["nose_lower_mm"]), LIMIT - float(g["x_mm"])), "geometry")
        wanted = int(float(g["nose_lower_mm"]) < THRESHOLD)
        require(
            wanted
            == int(g["below"])
            == int(g["first_phase"] == "WALK_EXEC")
            == int(g["cancels"])
            == int(int(g["early_walks"]) > 0),
            "observed branch",
        )
        if g["reason"]:
            require(wanted == int(g["reason"] == "R42B_NOSE_BACKOFF_OPEN_A"), "reason")
    exposure = rows(OUT / "history.csv")
    require(len(exposure) == len({v["run_id"] for v in exposure}) == 848, "population")
    db = {r["run_id"]: r for r in guard}
    active = [v for v in exposure if v["walk_k"]]
    for r in active:
        g = db[r["run_id"]]
        require(
            int(r["epoch"]) == 1 + int(g["cancels"])
            and int(r["prior_cancel"]) == int(g["cancels"])
            and int(r["prior_walk"]) == int(g["early_walks"]),
            "prior chain",
        )
        require(
            int(r["delay_sl"]) == 2 * (int(r["sl_k"]) - int(r["walk_k"]))
            and int(r["walk_pad"]) == (3 if r["status"] == "aligned" else 2),
            "anchor",
        )
    cal = [
        r
        for r in active
        if r["cohort"] == "r44G2"
        and r["arm"] == "V"
        and r["block"] not in ids
        and r["status"] == "aligned"
    ]
    for u, b in zip(scale(cal), rows(OUT / "resolution.csv"), strict=True):
        require(u["metric"] == b["metric"] and u["pair_limit"] == float(b["pair_limit"]), "scale")
    group = rows(OUT / "lift_v.csv")
    estimates = [r for r in rows(OUT / "carry_estimate.csv") if r["block"].startswith("R45_M")]
    truth = {r["block"]: r for r in m if r["entered"]}
    require(len(estimates) == len(truth) == 94 and len(group) == 234, "prediction")
    for r in estimates:
        require(abs(float(r["clip"]) - float(truth[r["block"]]["clip_x"])) < 0.000006, "target")
    mae = {
        k: sum(abs(float(r[k]) - float(r["clip"])) for r in estimates) / len(estimates)
        for k in ("simple", "level_cal", "reach_cal", "no_transport", "corrected", "carried")
    }
    return dict(
        coverage=len(exposure),
        anchor_by_cancel={
            a + "_" + v: dict(n=len(g), early_floor=sum(bool(r["floor_2s_ms"]) for r in g))
            for a in ("aligned", "different_anchor")
            for v in ("0", "1")
            if (g := [r for r in active if r["status"] == a and r["prior_cancel"] == v])
        },
        sealed=len(guard),
        guard_below=sum(int(g["below"]) for g in guard),
        parity_exceptions=sum(int(r["relative"]) % 2 == int(r["below"]) for r in guard),
        first_frame_exceptions=sum(
            int(float(g["feed0_margin"]) < THRESHOLD) != int(g["below"]) for g in guard
        ),
        entered=len(active),
        late=[r["block"] + "." + r["arm"] for r in active if r["status"] != "aligned"],
        m=counts(m),
        soft=counts([r for r in m if r["s1"] == "soft_start"]),
        soft_misses=[r["block"] for r in m if r["near"] and r["s1"] != "soft_start"],
        panel=counts(geo),
        nominal_mm=median(float(r["nominal_mm"]) for r in joined),
        events=sum(int(r["events"]) for r in joined),
        withdrawals=sum(int(r["withdrawn"]) for r in joined),
        first_excess=Counter(r["first_excess"] for r in group),
        mae=mae,
    )


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2, sort_keys=True))
