"""Read archived asynchronous XR episodes. Summaries describe historical exposures only."""

import os
import sys
from pathlib import Path

import numpy as np

from research.r36_j1_results import measure
from research.r37 import approach, island, pickup, retreat, seal
from research.r37.records import ROOT, check, csvfile, data, rows, sha
from research.r38 import design as r38

from . import design
from .evidence import G, check_archive

STUDIES = ("J1", "D", "V", "38A1", "38A2", "38R1", G)
RAW = (
    "states.bin",
    "ticks.bin",
    "feed.bin",
    "events.csv",
    "record.json",
    "markers.csv",
    "targets.csv",
)


def population():
    proof = check_archive()
    for g in STUDIES:
        if g == "J1":
            root = Path(os.environ.get("RAW", Path.home() / "rua-experiments/r36-j1-pilot32-v1"))
            expected = "50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182"
            n = 22
        else:
            if g in ("D", "V"):
                root = island.target(g)
                expected = data(ROOT / "reports/r37" / g / "stage.json")["batch"]
            elif g == G:
                root = design.target(g)
                expected = proof["batch"]
            else:
                root = r38.target(g)
                expected = data(r38.REPORT / "groups" / g / "stage.json")["seal"]
            n = len(seal.verify_batch(g, require_full=False))
        check(sha(root / "batch-seal.json") == expected, "unknown cohort")
        files = data(root / "batch-seal.json")
        if g != "J1":
            files = files["files"]
        check(files["assigned.json"] == sha(root / "assigned.json"), "input matrix")
        for c in data(root / "assigned.json")[:n]:
            i = c["order"]
            f = root / c["run_id"]
            index = root / f"checked-{i:03}.json"
            check(sha(index) == files[index.name], "unknown row")
            src = data(index)
            check(
                src["run_id"] == c["run_id"] and all(sha(f / k) == src["files"][k] for k in RAW),
                "unsealed history",
            )
            r = data(f / "record.json")
            check(
                c["run_id"] == r["binding"]["task_id"]
                and c["async_rt"]
                and c["transport"] == "xr"
                and c["skills"] == "G1",
                "task join",
            )
            key = dict(
                group=g,
                order=i,
                block=c["block_id"],
                arm=c["arm"],
                policy=c["policy"],
                scheduler=c["scheduler"],
                template=c["template"],
                delay_ms=c["delay_ms"],
                seal=files[index.name],
                run_id=c["run_id"],
            )
            yield key, f, c, r, src["files"]


def pickups(key, f, c, r, geo):
    trace = r["policy"]["trace"]
    if not any(name == "DESCEND_GRASP" for _, name in trace):
        check(key["group"] == "38R1" and key["order"] == 6, "unexpected missing arrival")
        return dict(key, entered=False), []
    summary, commands, _, _ = pickup.dissect(geo, {}, f, (c, r), trace)
    cut = summary.get("close_transition_ms")
    last = (summary["last_ms"] if cut is None else cut) // 10
    views = pickup.through(f, (c, r), last)
    packets = [
        (q["tick"], int(q["packet"][1]), 1000 * q["packet"][5])
        for q in r["proposals"]
        if q["phase"] == "DESCEND_GRASP" and q["tick"] <= last and q["packet"][0] == 1
    ]
    seq = list(approach.stream(views, packets))
    accepted = {x["cid"]: x for x in commands}
    check(seq and set(accepted) <= set(q["cid"] for q in seq), "missing proposal")
    ev = rows(f / "events.csv")
    raw = measure.states(f)
    ori = c["origin_step"]
    first = approach.first_lift(raw, ev, ori)

    def hit(k):
        return next((10 * q["tick"] for q in seq if q[k]), None)

    stats = dict(
        **key,
        entered=True,
        proposals=len(seq),
        accepted=len(commands),
        stop=summary["stop"],
        down_mm=summary["net_command_down_mm"],
        end_ref_mm=summary["ref_end_mm"],
        min_wrist=summary["min_wrist_mm"],
        last_descent_z=summary["last_bind_tcp_mm"],
        grasp_target_mm=summary["target_z_mm"],
        close_ms=summary["close_rx_ms"],
        alarm_ms=summary["stop_ms"],
        first_lift_ms=first,
        low1_ms=hit("one"),
        low2_ms=hit("two"),
        low3_ms=hit("three"),
        fifth_ms=hit("fifth"),
    )
    return stats, [dict(**key, **q, accepted=q["cid"] in accepted) for q in seq]


def recovery(key, f, c, r, files):
    # Only shared H1 + R1. Count all actual D3 grants and distinguish the
    # initial route from a subsequent second reposition after lifting.
    d = r["policy"]["decisions"]
    grants = [u for u in d if u["point"] == "D3_recover_b"]
    if c["policy"] != "H1" or c["scheduler"] != "R1" or not grants:
        return []
    ori = c["origin_step"]
    for k in ["physical.json", "termination.json"]:
        check(sha(f / k) == files[k], "grade binding")
    goals = measure.goals(c["template"])
    z, events, _, ended, stops = measure.extract(f, ori)
    facts, attempts, windows = measure.endpoint(
        z, events, goals, stops, ended, data(f / "termination.json")["exit_code"]
    )
    measure.compare(facts, attempts, windows, data(f / "physical.json"), ori)
    ex = retreat.evaluate(z, events, facts)
    out = []
    for j, gr in enumerate(grants):
        t = gr["tick"]
        begin = t * 10
        until = min([u["tick"] * 10 for u in grants[j + 1 :]] + [42000, facts["observed"] * 2])
        a = next((a for a in attempts if begin <= a["close_ms"] < until), {})
        route = next(u["choice"] for u in d if u["point"] == "D1_recover_b" and u["tick"] == t)
        realign = next(
            (
                u["tick"] * 10
                for u in d
                if u["point"] == "D1_station_b"
                and u["choice"] == "base_reposition"
                and begin < u["tick"] * 10 < until
            ),
            None,
        )
        motions = [
            (int(x["tick"]) * 10, x["event"])
            for x in events
            if begin <= int(x["tick"]) * 10 < until and x["event"] in ("walk", "submit")
        ]

        def elapsed(ms, begin=begin, until=until):
            return ms - begin if ms is not None and begin <= ms <= until else None

        movement = elapsed(motions[0][0]) if motions else None
        close, dual, lift, opening, detach = (
            elapsed(a.get(k + "_ms")) for k in ("close", "dual", "lift", "open", "detach")
        )
        stable = None
        if detach is not None:
            settled = measure.first(windows, (begin + detach) // 2 + 100, until // 2 + 1)
            stable = elapsed(measure.ms(settled))
        exit_time = elapsed(ex["exit_confirmed_ms"])
        if detach is None or exit_time is not None and exit_time < detach:
            exit_time = None
        # Measured suffix only, fixed to the original release. Do not predict an earlier trajectory.
        transition = next(
            (
                10 * k
                for k, jump in r["policy"]["trace"]
                if begin <= 10 * k < until and jump == "RELEASE"
            ),
            None,
        )
        free = None
        if transition is not None:
            feed = np.fromfile(f / "feed.bin", dtype="<f8").reshape(-1, 53)
            horizon = transition // 10
            check(
                np.array_equal(feed[: horizon + 1, 0], np.arange(horizon + 1))
                and not feed[horizon, 7],
                "release time",
            )
            busy = np.flatnonzero(feed[t:horizon, 7])
            if len(busy):
                free = 10 * (t + 1 + int(busy[-1]))
        claim = r["online"]["claim_tick"]
        outcome = measure.at_claim(facts, windows, claim, c["template"])[1]
        check(gr["t_need"] in (10.8, 15.5), "time contract")
        out.append(
            dict(
                key,
                number=j + 1,
                start_ms=begin,
                opportunity_ms=until - begin,
                t_need_ms=round(1000 * gr["t_need"]),
                initial=route,
                extra_walk_ms=elapsed(realign),
                motion_rx_ms=movement,
                walk_rx_ms=elapsed(next((k for k, op in motions if op == "walk"), None)),
                close_ms=close,
                dual_ms=dual,
                lift_ms=lift,
                last_free_ms=elapsed(free),
                release_phase_ms=elapsed(transition),
                free_to_open_ms=begin + opening - free
                if opening is not None and free is not None
                else None,
                free_to_stable_ms=begin + stable - free
                if stable is not None and free is not None
                else None,
                free_to_exit_ms=begin + exit_time - free
                if exit_time is not None and free is not None
                else None,
                open_ms=opening,
                detach_ms=detach,
                stable_ms=stable,
                exit_ms=exit_time,
                claim_ms=elapsed(claim * 10) if claim is not None and outcome else None,
                complete_200_and_exit_ms=max(stable, exit_time)
                if stable is not None and exit_time is not None
                else None,
                pad_42=int(z[20999, 59]) if len(z) >= 21000 else None,
                at42=facts["at42"],
                known_exit=ex["delivered_exit42"],
                recovery_last=j + 1 == len(grants),
                rec_exception=42000 - begin < round(1000 * gr["t_need"]),
            )
        )
    return out


def main(dest):
    check(sha(pickup.SCENE) == pickup.SCENE_DIGEST, "scene")
    geom = pickup.Geometry(pickup.SCENE)
    dest = Path(dest)
    q, a, paths = [], [], []
    for key, f, c, r, files in population():
        try:
            stats, proposals = pickups(key, f, c, r, geom)
            if "physical.json" in files:
                check(sha(f / "physical.json") == files["physical.json"], "old outcome")
            stats["old_endpoint"] = (
                data(f / "physical.json")["at42"] if "physical.json" in files else None
            )
            q.append(stats)
            a.extend(proposals)
            paths.extend(recovery(key, f, c, r, files))
        except Exception as exc:
            raise RuntimeError((key["group"], key["order"])) from exc
        if len(q) % 15 == 0:
            print("verified", len(q), flush=True)
    check(len(q) == 98 and len({m["run_id"] for m in q}) == 98, "cohorts")
    dest.mkdir(parents=True, exist_ok=False)
    for name, items in dict(pickup=q, proposals=a, recovery_time=paths).items():
        csvfile(dest / (name + ".csv"), items)
    print(len(q), len(a), len(paths))


if __name__ == "__main__":
    main(sys.argv[1])
