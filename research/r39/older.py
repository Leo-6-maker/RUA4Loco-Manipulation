"""Look for violations of the R39 descent note in R35-B and the R37-indexed R34 subset.

This module has no command writer. R34 lacks proposal tapes. Commands that reached
the receiver are used for a separately labelled, deliberately weaker check.
"""

import os
import struct
import sys
from pathlib import Path

import numpy as np

from research.r36_j1_results.measure import states
from research.r36_j1_results.review.geometry import rot, seg
from research.r37 import approach, clearance, contact, pickup
from research.r37.records import ROOT, check, csvfile, data, rows, sha

from .pick_geometry import analyze

OLD = (
    (
        "B3",
        "b3-ce7f2a28-run",
        24,
        "e4ad9d8377bc24e6de0845c5321f9d1c7b0208d80e466e9e4a17acae696e21fe",
    ),
    (
        "G3",
        "g3-ce7f2a28-run",
        12,
        "a3f9a0d02a20566ed458a1a1aaf2d9c5bb6754f841f43ad747f3b390323b11e0",
    ),
    ("B4.3", "run-b43-*", 12, "7443d0247e5c87acd1a2ab917e45d29f61f3445f46a0a4399f616a31f9718a3f"),
)


def cases():
    base = Path.home() / "rua-experiments/r35b"
    for phase, glob, n, seal in OLD:
        (root,) = [
            p
            for p in base.glob(glob)
            if (p / "matrix_seal.json").exists() and sha(p / "matrix_seal.json") == seal
        ]
        files = data(root / "matrix_seal.json")
        check(len([k for k in files if k.startswith("checked-")]) == n, "incomplete R35")
        for i in range(n):
            record = f"checked-{i:02}.json"
            check(sha(root / record) == files[record], "index")
            meta = data(root / record)
            p = root / meta["run_id"]
            digest = sha(p / "hashes.json")
            check(digest == (meta.get("seal") or meta["seal_sha256"]), "episode")
            h = data(p / "hashes.json")
            for name in (
                "events.csv",
                "markers.csv",
                "states.bin",
                "feed.bin",
                "decisions.csv",
                "policy.bin",
                "inputs.json",
                "result.json",
            ):
                check(sha(p / name) == h[name], "unsealed " + name)
            spec = data(p / "inputs.json")
            result = data(p / "result.json")
            ag = result["agent"]
            check(result["run_id"] == p.name == spec["run_id"], "task link")
            yield (
                dict(
                    batch="R35-" + phase,
                    sequence=i + 1,
                    name=p.name,
                    seal=digest,
                    family=spec["family"],
                    route=spec["transport"],
                    scheduler=spec["scheduler"],
                    asynchronous=spec["async_rt"],
                ),
                p,
                ag,
                True,
            )
    r = ROOT / "reports/r37/retrospective"
    source = data(r / "r34_inputs.json")
    root = Path(os.environ["R34"]) / "confirm34_deployable"
    check(sha(root / "ledger.csv") == source["ledger.csv"], "R34 roster")
    for i, x in enumerate(rows(r / "r34.csv"), 1):
        p = root / x["name"]
        for file in (
            "states.bin",
            "agent_report.json",
            "markers.csv",
            "events.csv",
            "scenario.json",
        ):
            check(sha(p / file) == source[p.name + "/" + file], "R34 tape")
        ag = data(p / "agent_report.json")
        check(ag["arm"] == "H1" and ag["skill"] == "G1", "R34 method")
        yield (
            dict(
                batch="R34-H1",
                sequence=i,
                name=p.name,
                seal=source[p.name + "/states.bin"],
                family=x["family"],
                route=None,
                scheduler=None,
                asynchronous=None,
            ),
            p,
            ag,
            False,
        )


def fifth_public(g, folder, first, cut):
    pub = list(struct.iter_unpack("<52dQ", (folder / "feed.bin").read_bytes()))
    ticks = rows(folder / "decisions.csv")
    commands = struct.iter_unpack("<12d", (folder / "policy.bin").read_bytes())
    seq = []
    for x, p in zip(ticks, commands, strict=True):
        t = int(x["tick"])
        if first <= t <= cut and x["phase"] == "DESCEND_GRASP" and p[0] == 1:
            check(int(pub[t][0]) == t and int(x["arrival_ns"]) == pub[t][-1], "input provenance")
            seq.append((t, int(p[1]), float(p[5]) * 1000))
    check(seq, "no original command")
    # Exact previously published definition. Ignore superseded, unconfirmed CIDs.
    hit = next((q for q in approach.stream(pub, seq) if q["fifth"]), None)
    if hit is None:
        return dict(eligible=False)
    t = hit["tick"]
    y = pub[t]
    T, U = np.array(y[8:11]), rot(np.array([y[14], *y[11:14]]))
    a, b, radius = g.capsules[6]
    wrist = 1000 * (seg(T + U @ (a - g.site), T + U @ (b - g.site), g.tables["a"])[0] - radius)
    candidates = []
    mn, mx = g.tables["a"]
    for j, (v, axis, h) in enumerate(g.pads):
        mid = T + U @ (v + axis * y[24 + j])
        vertex = mid - U @ (np.sign(U[2]) * h)
        check(np.all((vertex[:2] >= mn[:2]) & (vertex[:2] <= mx[:2])), "pad projection")
        candidates.append(1000 * (vertex[2] - mx[2]))
    cid = hit["cid"]
    disposition = next(
        (q["event"] for q in rows(folder / "events.csv") if int(q["id"]) == cid), None
    )
    status = (
        "received"
        if disposition
        else "withdrawn"
        if str(cid) in data(folder / "result.json")["withdrawn"]
        else "unknown"
    )
    return dict(
        eligible=True,
        t=t,
        cid=cid,
        disposition=status,
        event=disposition,
        prior=hit["n_prior"],
        pad_mm=min(candidates),
        wrist_mm=wrist,
        difference_mm=min(candidates) - wrist,
        positive=bool(min(candidates) > wrist),
    )


def inspect(g, key, p, ag, public):
    ev = rows(p / "events.csv")
    s = states(p)
    pick = next((t for t, n in ag["trace"] if n == "DESCEND_GRASP"), None)
    info = dict(
        key, skill=ag["skill"], policy=ag["arm"], entered=pick is not None, has_proposal_tape=public
    )
    if pick is None:
        return info
    (ori,) = [int(x["step"]) for x in rows(p / "markers.csv") if x["event"] == "origin"]
    close = next(
        (int(x["step"]) for x in ev if x["event"] == "grip" and float(x["grip"]) < 0.02), None
    )
    bound = next((t for t, n in ag["trace"] if n == "CLOSE_GRIP"), (len(s) - ori) // 5)
    movements = [
        x
        for x in ev
        if x["event"] == "submit" and int(x["tick"]) >= pick and int(x["step"]) < (close or len(s))
    ]
    check(movements, "missing first descent")
    info.update(
        n_accepted=len(movements),
        fifth_dz_mm=1000 * float(movements[4]["dz"]) if len(movements) >= 5 else None,
        sixth_dz_mm=1000 * float(movements[5]["dz"]) if len(movements) >= 6 else None,
        sixth_rx_ms=2 * (int(movements[5]["step"]) - ori) if len(movements) >= 6 else None,
    )
    if public:
        info.update(fifth_public(g, p, pick, bound))
    proxy = len(movements) >= 5 and float(movements[4]["dz"]) < 0
    info["rx_eligible"] = proxy
    if proxy:
        fifth = movements[4]
        k = int(fifth["step"])
        a = pickup.inspect_frame(g, s, k)
        check(a["pad1_over_A"] and a["pad2_over_A"], "projection")
        check(all(float(q["dz"]) < 0 for q in movements[:5]), "direction")
        delta = min(a["pad1_z_mm"], a["pad2_z_mm"]) - a["link6_mm"]
        info.update(
            rx_tick=int(fifth["tick"]),
            rx_cid=int(fifth["id"]),
            rx_difference_mm=delta,
            rx_positive=bool(delta > 0),
            rx_pad_mm=min(a["pad1_z_mm"], a["pad2_z_mm"]),
            rx_wrist_mm=a["link6_mm"],
        )
    # Only now join the observed outcomes of the first pickup.
    after = next(
        (int(x["step"]) for x in ev if close and int(x["step"]) > close and x["event"] == "submit"),
        len(s),
    )
    alarm = any(e["event"] == "safety_stop:table_collision" and int(e["step"]) <= after for e in ev)
    first = approach.first_lift(s, ev, ori)
    info.update(
        close_ms=None if not close else (close - ori) * 2, pick_alarm=alarm, first_lift_ms=first
    )
    if not public and proxy:
        # Descriptive post hoc examination of the observed suffix, after the frozen sign tally.
        _, half = contact.setup()
        base, edges, _ = analyze(
            g,
            half,
            {},
            p,
            dict(origin_step=ori),
            dict(policy=ag),
            dict(
                accepted=len(movements),
                stop=alarm,
                fifth_ms="NA",
                old_endpoint=None,
                first_lift_ms=first,
            ),
        )
        info.update(
            min_wrist_mm=base["min_wrist_mm"],
            min_wrist_ms=base["min_wrist_at_ms"],
            pad_table_sat_mm=base["min_pad_table_sat_mm"],
            wrist_cube_first_ms=base["wrist_cube_first_ms"],
            separations=len(edges),
            wrist_cube_exit_ms=edges[0]["separated_ms"] if edges else None,
            arm_alarm_ms=base["end_exclusive_ms"] if alarm else None,
        )
    return info


def main(dest):
    check(sha(pickup.SCENE) == pickup.SCENE_DIGEST, "scene")
    geom = pickup.Geometry(pickup.SCENE)
    tab = []
    for key, f, report, observed in cases():
        try:
            tab.append(inspect(geom, key, f, report, observed))
        except Exception as exc:
            raise RuntimeError(key["batch"], key["sequence"]) from exc
    check(len(tab) == 96 and len({x["name"] for x in tab}) == 96, "population")
    idx, _, _, original = clearance.historical(geom)
    check(idx == data(ROOT / "reports/r37/retrospective/r34_inputs.json"), "R34 batch binding")
    for run, record in zip(tab[48:], original, strict=True):
        check(run["name"] == record["name"], "archive alignment")
        run.update(
            historical_at42=record["at42"],
            historical_exit42=record["exit42"],
            earlier_stop=record.get("pre_origin_stop"),
        )
    csvfile(Path(dest), tab)


if __name__ == "__main__":
    main(sys.argv[1])
