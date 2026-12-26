"""Assess only evidence, independent of native execution and stop signaling."""

import collections
import json
import os
from pathlib import Path

import numpy as np
from branches import digest, lab, load, o, obj, original, spec
from clearance import domain, missing
from study import readcsv


def compare(old):
    a, b = load(original(old))
    idx = int(old[1:])
    root = lab / f"P0-{(0 if idx < 64 else idx // 32 * 32):04d}" / str(idx)
    h = (1268 + idx) * 5 // 2
    v = np.fromfile(root / "states.bin").reshape(-1, 76)
    assert a[h, 2] == 3 and np.array_equal(a[:h], load(original("P0"))[0][:h])
    n = min(len(v), len(a) - h)
    assert n == len(v) == len(a) - h or old == "T18"
    assert np.array_equal(v[:n, 53:73], a[h : h + n, 59:79])
    assert np.array_equal(v[:n, 73:], a[h : h + n, 91:94])
    if n > 1:
        assert np.array_equal(v[: n - 1, :53], a[h + 1 : h + n, 6:59])
    return dict(
        key=old,
        ticks=n,
        h=h,
        j2_demand=a[h, 72],
        j2_applied=a[h, 119],
        rows_R29=len(a) - h,
        source=digest(original(old) / "states.bin"),
    )


def collect():
    review = obj(o / "results.json")
    pairs = obj(o / "proof.json")["pairs"]
    anchors = {}
    for key in spec["primary"] + spec["check"]:
        a, b = load(original(key))
        s = obj(next(lab.glob(key + "-*/scenario.json")))
        j = 1300 + s["shift"]
        q = a[j * 5 // 2 : (j + 1002) * 5 // 2 + 1]
        anchors[key] = domain(q[:, 6:33], q[:, 36:39])
    archives = {}
    for f in (o / "timing").glob("*/audit.json"):
        j = obj(f)
        meta = obj(f.parent / "meta.json")
        event = readcsv(f.parent / "events.csv")
        archives[f.parent.name] = dict(
            start=meta["start"],
            hold=meta["hold"],
            last=meta["last"],
            max_gap=len(j["hist"]) - 1,
            hist=j["hist"],
            min_clearance=j["min_clearance_mm"],
            n=j["branches"],
            status=j["status"],
            within=j["within"],
            min_delay=j["first"]["steps"],
            issues=j["trajectory"]["outside"],
            first_contact=min(
                int(t["steps"]) for t in event if t["status"] == "1" and int(t["observed"]) > 0
            ),
            at_or_below_100ms=j["by_steps"]["50"],
            checks=j["checkpoints"],
        )
    trials = {}
    for f in sorted((o / "intervals").glob("*.csv")):
        u = np.genfromtxt(f, delimiter=",", names=True)
        x = u["limit"].reshape(-1, 18)
        assert np.all(u["limit"][u["interval"] == u["nominal"]] == 0)
        trials[f.stem] = dict(
            n=len(x),
            predicted_clips=x.sum(0).astype(int).tolist(),
            max_ratio=u["ratio"].reshape(-1, 18).max(0).tolist(),
        )
        assert len(x) == review["runs"][f.stem]["n"] - review["runs"][f.stem]["counts"].get(
            "limit", 0
        )
    assert len(trials) == 9
    records = [compare("T" + str(k)) for k in [15, 18, 25, 35, 55, 90, 160, 300, 600, 900]]
    old = obj(Path(os.environ["E"]) / "clear_result.json")
    a = o / "A1/score.json"
    stand = obj(a) if a.exists() else {}
    verdict = dict(
        conditional_geometry=min(r["lower"] for r in pairs) > 0,
        every_interruption_observed=review["overall"]["counts"]["complete"]
        == review["overall"]["n"],
        nominal_in_domain=not review["overall"]["exceptions"]
        and not any(r["outside"] for r in anchors.values()),
        bounded_persistent_output=None,
        guaranteed_stop_enclosure=None,
        active_owner_and_write_permit=old["I"] is True,
    )
    blocked = missing(pairs, verdict)
    assert blocked
    inputs = [
        Path(os.environ["C"]) / p
        for p in ["src/rl_sim_mujoco.cpp", "library/thirdparty/mujoco_simulate/mujoco_utils.hpp"]
    ] + [Path(os.environ["W"]) / "src/ctrl/rl_sar/policy/go2_x5/base.yaml"]
    answer = dict(
        terms=verdict,
        missing=blocked,
        active="BLOCKED",
        pair="NOT_RUN",
        replicate="NOT_RUN",
        upstream=old["status"],
        archives=archives,
        switch_intervals=trials,
        parents=anchors,
        prior=records,
        natural=stand,
        starts=int((o / "A1/admission.json").exists()),
        writes=stand.get("task_writes", 0),
        proof=dict(
            pairs=len(pairs),
            positive=sum(x["lower"] > 0 for x in pairs),
            leaves=sum(len(r["leaves"]) for r in pairs),
            worst_mm=min(r["lower"] for r in pairs) * 1e3,
        ),
        sources={str(p): digest(p) for p in inputs},
        islands=collections.Counter(
            str(json.loads(x)["completed"])
            for x in (lab / "islands.jsonl").read_text().splitlines()
        ),
    )
    (o / "gate.json").write_text(json.dumps(answer, indent=2, allow_nan=False))


if __name__ == "__main__":
    collect()
