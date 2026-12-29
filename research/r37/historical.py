"""Noisy R34 G1 decision pairs under the unchanged R37 endpoints (offline only).

Never a substitute for a randomized C3 trial. The workflow reads the whole
finite cohort, first from physical signals without decision labels, then from
the policies' *recorded* declarations and the older labeled readout. No
candidate policy or simulator is run.
"""

import argparse
import os
import tempfile
from pathlib import Path

import numpy as np

from research.r34.evaluator34 import evaluate_r34_episode
from research.r36_j1_results import measure
from research.r36b.g1.grade import freeze_physical

from . import approach, clearance, contact, outgoing, pickup, retreat
from .records import REPORT, ROOT, check, csvfile, data, digest, rows, save, sha
from .trace import splines

LEDGER = ROOT / "research/r34/results/confirm34_deployable_ledger.csv"
FILES = (
    "states.bin",
    "markers.csv",
    "events.csv",
    "targets.csv",
    "ticks.bin",
    "scenario.json",
    "agent_report.json",
)


def physical(p, scenario, rc):
    """Two methods. Neither receives the task label, arm, claim or completion time."""
    orig = [int(x["step"]) for x in rows(p / "markers.csv") if x["event"] == "origin"]
    if not orig:
        stop = rows(p / "markers.csv")[-2]
        check(
            stop["event"] == "SAFETY_STOP:overdue_solve"
            and rc == 2
            and not rows(p / "events.csv")
            and int(stop["step"]) * 512 == (p / "states.bin").stat().st_size,
            "missing origin",
        )
        return (
            dict(
                origin=None,
                at42=False,
                measured_exit42=False,
                delivered_exit42=False,
                safety_stop=True,
                pre_origin_failure=True,
                violation=True,
                observed=0,
                clean_end=False,
                full_window=False,
            ),
            None,
            None,
        )
    (origin,) = orig
    schedule = [(0, tuple(scenario["slot_b_xy"]))]
    if "slot_shift_tick" in scenario:
        schedule.append((scenario["slot_shift_tick"] * 5, tuple(scenario["slot_shift_xy"])))
    post, events, _, ended, stops = measure.extract(p, origin)
    facts, attempts, windows = measure.endpoint(post, events, schedule, stops, ended, rc)
    result = retreat.evaluate(post, events, facts)
    with tempfile.TemporaryDirectory(prefix="physical-") as tmp:
        verdict = freeze_physical(
            p, Path(tmp) / "score.json", [(t // 5, xy) for t, xy in schedule], origin, exit_code=rc
        )
    check("error" not in verdict, str(verdict.get("error")))
    measure.compare(facts, attempts, windows, verdict, origin)
    result.update(origin=origin, **facts, pre_origin_failure=False)
    # A check on the common last 200 ms relative to the legacy stop.
    tail = post[-100:]
    xy = schedule[-1][1]
    result.update(
        actual_record_ms=2 * len(post),
        file_tail_ok=bool(
            len(tail) == 100
            and ((tail[:, 61].astype(int) & 4) != 0).all()
            and not tail[:, 59].any()
            and np.linalg.norm(tail[:, 49:51] - xy, axis=1).max() <= 0.015
            and np.linalg.norm(tail[:, 56:59], axis=1).max() < 0.015
        ),
        post_limit_events=[(int(z["tick"]), z["event"]) for z in events if int(z["tick"]) >= 4200],
        end_in_band=bool(windows[-1]),
        verification_runs=measure.intervals(windows),
        physical_sha256=digest(verdict),
    )
    return result, windows, post


def raw_prefix(folder, origin, stop):
    """Receiver and represented plant prefix, excluding machine-specific clocks."""
    s = measure.states(folder)[origin : origin + stop]
    ev = rows(folder / "events.csv")
    parts = [
        (int(r["tick"]), r["event"], *(float(r[k]) for k in ("dx", "dy", "dz", "dur", "grip")))
        for r in ev
        if int(r["step"]) < origin + stop and not r["event"].startswith("safety")
    ]
    return s, parts


def compare(a, b, rows_by_arm):
    # Same exogenous assignment is checked before comparing any trajectories.
    L, R = rows_by_arm
    if L["origin"] is None or R["origin"] is None:
        return dict(overlap_steps=0)
    limit = min(L["observed"], R["observed"])
    x, p = raw_prefix(a, L["origin"], limit)
    y, q = raw_prefix(b, R["origin"], limit)
    check(x.shape == y.shape == (limit, 64), "misaligned")
    exact = measure.first((x[:, 4:63] != y[:, 4:63]).any(axis=1))
    tcp = measure.first(np.linalg.norm(x[:, 15:18] - y[:, 15:18], axis=1) >= 0.001)
    obj = measure.first(np.linalg.norm(x[:, 49:52] - y[:, 49:52], axis=1) >= 0.001)
    i = next((j for j in range(min(len(p), len(q))) if p[j] != q[j]), min(len(p), len(q)))
    cmd = min([t[i][0] * 5 for t in (p, q) if i < len(t)], default=None)
    stop = min(limit, 1 + min(L["end_first"], R["end_first"]) // 2)
    same_commands = cmd is None or cmd >= stop
    same_states = exact is None or exact >= stop
    return dict(
        overlap_steps=limit,
        first_comparable_steps=stop,
        through_end_same_state=exact is None,
        first_command_ms=measure.ms(cmd),
        first_state_ms=measure.ms(exact),
        first_tcp_1mm_ms=measure.ms(tcp),
        first_cube_1mm_ms=measure.ms(obj),
        same_A_state=same_states,
        same_A_command=same_commands,
        same_A_end=L["end_first"] == R["end_first"],
        same_A=same_states and same_commands and L["end_first"] == R["end_first"],
    )


def first_retract(g, h, p, origin, hist):
    """Each uninterrupted entry into release and retraction, never the next active grip."""
    phase = [(origin + 5 * i, label) for i, label in hist["trace"]]
    s, bound = splines(p)
    ev = rows(p / "events.csv")
    group = []
    for j, i in enumerate([k for k, x in enumerate(phase) if x[1] == "DESCEND_PLACE"], 1):
        if [v for t, v in phase[i + 1 : i + 3]] != ["RELEASE", "RETRACT"]:
            continue
        first = phase[i + 2][0]
        stop = phase[i + 3][0] if len(phase) > i + 3 else len(s)
        entries = [cid for cid, v in bound.items() if first <= v[0] < stop]
        if not entries:
            continue
        cid = entries[0]
        m = sum(phase[i][0] <= t < phase[i + 1][0] for t, _, _ in bound.values())
        k = bound[cid][0]
        end = clearance.after(ev, k, len(s))
        gap = pickup.gap(g, s[k:end], "b").min()
        group.append((j, cid, m, float(gap)))
    if not group:
        return []
    info = {"name": p.name, "cohort": "R34_" + hist["arm"]}
    return outgoing.derive(g, h, info, p, group)[0]


def sample_deadline(g, h, p, facts):
    """Keep the 100 deadline samples for the late-credit and label conflicts."""
    s = measure.states(p)
    n = facts["origin"]
    k = np.arange(n + 20900, n + 21000)
    w = retreat.wrist(s[k])
    summary, dist, _ = contact.inspect(g, s, k, h)
    check(not summary["pad_aligned"] and not summary["support_aligned"], "timing masks")
    speed = 1000 * np.linalg.norm(s[k, 56:59], axis=1)
    xy = 1000 * np.linalg.norm(s[k, 49:51] - (0.425, facts["goal_y_m"]), axis=1)
    reach = 1000 * np.linalg.norm(s[k, 15:18] - s[k, 49:52], axis=1)
    rise = 1000 * (s[k, 17] - s[n + facts["up_first_ms"] // 2, 17])
    check(
        abs(facts["max_xy_mm"] - xy.max()) < 1e-7
        and abs(facts["tail_min_rise_mm"] - rise.min()) < 1e-7,
        "different window",
    )
    return [
        dict(
            name=p.name,
            ms=2 * int(j - n),
            xy_mm=xy[i],
            speed_mm_s=speed[i],
            pad=int(s[j, 59]),
            support=int(s[j, 61]),
            wrist_mm=w[i],
            distance_mm=reach[i],
            rise_mm=rise[i],
            gap_mm=dist[i],
        )
        for i, j in enumerate(k)
    ]


def run(dest, base):
    dest.mkdir(parents=True, exist_ok=False)
    root = Path(os.environ["R34"]) / "confirm34_deployable"
    check(
        sha(LEDGER) == "946b3bc33468b1b60ff31315e3581ddffdce219f9a2e4a74180cd72e5f9c71a5"
        and LEDGER.read_text() == (root / "ledger.csv").read_text(),
        "R34 input",
    )
    inputs = {"ledger.csv": sha(root / "ledger.csv")}
    g, h = contact.setup()
    primary = {}
    subjects = {}
    pairs = {}
    for r in rows(LEDGER):
        name = r["id"]
        p = root / name
        v = data(p / "scenario.json")
        check(
            v["id"] == name
            and r["arm"] == v["arm"]
            and r["skill"] == "G1"
            and v["obs_mode"] == "deployable"
            and r["layout"] == "two_station_parallel"
            and v["duration_ticks"] == 4200
            and name not in subjects,
            "cohort assignment",
        )
        # Full scenario equality, aside from the two fields identifying each treatment.
        k = r["scenario_key"]
        key = digest({a: b for a, b in v.items() if a not in ("id", "arm")})
        check(key == pairs.setdefault(k, key), "unpaired scenario")
        subjects[name] = r
        for f in FILES:
            inputs[name + "/" + f] = sha(p / f)
        obs, windows, _ = physical(p, v["public_task"], int(r["rc"]))
        primary[name] = obs, windows
    check(len(subjects) == 96 and len(pairs) == 48, "incomplete")
    check(
        all(inputs[k] == v for k, v in data(base / "retrospective/r34_inputs.json").items()),
        "H1 origins",
    )
    check(all(sha(root / k) == v for k, v in inputs.items()), "changed input")
    save(dest / "inputs.json", inputs)
    print("R34 both physical implementations complete")
    prior = {v["name"]: v for v in rows(base / "retrospective/r34.csv")}
    pick_old = {v["name"]: v for v in rows(base / "pickup/first_pick.csv") if v["cohort"] == "R34"}
    tab = {}
    motion = []
    warning = []
    deadline = []
    for name, r in subjects.items():
        p = root / name
        facts, windows = primary[name]
        truth = facts["at42"]
        h1 = r["arm"] == "H1"
        hist = data(p / "agent_report.json")
        check(
            str(hist["claimed_success"]) == r["claimed_success"]
            and hist["skill"] == "G1"
            and hist["arm"] == r["arm"],
            "bad linkage",
        )
        if h1:
            for k, z in (
                ("at42", truth),
                ("exit42", facts["measured_exit42"]),
                ("both", facts["delivered_exit42"]),
            ):
                check(prior[name][k] == ("NA" if z is None else str(int(z))), "historical H1 score")
        claim = hist["done_tick"] if hist["claimed_success"] else None
        if claim is not None:
            check(claim > 0 and hist["trace"][-1] == [claim, "DONE"], "claim clock")
        timely = claim is not None and claim <= 4200
        valid_claim = False
        if timely:
            valid_claim = measure.at_claim(facts, windows, claim, r["family"][:2])[1]
        rec = dict(
            name=name,
            pair=r["scenario_key"],
            family=r["family"][:2],
            seed=r["seed_idx"],
            arm=r["arm"],
            legacy_refusal=r["expect_refusal"] == "True",
            legacy_success=r["physical_success"] == "True",
            legacy_completion_s=r["completion_s"],
            late_row=float(r["completion_s"]) > 42,
            completed_tick=hist["done_tick"],
            claim_tick=claim,
            on_time=timely,
            timely_prior_window=valid_claim,
            delivered_and_timed=bool(valid_claim and truth),
            prior_label_agrees=(r["physical_success"] == "True") == (truth is True),
            status=r["final_phase"],
            **facts,
        )
        tab[name] = rec
        if facts["origin"] is None:
            check(r["physical_success"] == "False", "originless credit")
            continue
        old = evaluate_r34_episode(p)
        check(
            all(
                str(old[k]) == r[k]
                for k in (
                    "physical_success",
                    "safety_stop",
                    "claimed_success",
                    "expect_refusal",
                    "n_post_steps",
                )
            ),
            "legacy grade conflict",
        )
        origin = facts["origin"]
        if (rec["late_row"] and rec["legacy_success"]) or not rec["prior_label_agrees"]:
            deadline += sample_deadline(g, h, p, facts)
        rec["refusal_evidence"] = [
            {
                key: x[key]
                for key in ("tick", "t_rem_s", "t_need", "xy_err_mm", "reason")
                if key in x
            }
            for x in hist["decisions"]
            if x["point"] == "refusal"
        ]
        if h1:
            ck = pick_old[name]
            rec.update(end_first=int(ck["last_ms"]), stop_first=ck["stop"] == "1")
        else:
            label = dict(
                name=name,
                arm="B1",
                cohort="R34_B1",
                template=r["family"][:2],
                block_id=r["scenario_key"],
            )
            first = pickup.dissect(g, label, p, None, hist["trace"])[0]
            check(first["entered"], "no approach")
            rec.update(end_first=first["last_ms"], stop_first=first["stop"])
            first = {k: (str(int(u)) if type(u) is bool else u) for k, u in first.items()}
            warning.extend(approach.cases(label, p, None, first, truth))
            motion.extend(first_retract(g, h, p, origin, hist))
    comp = []
    for k, assignment in sorted(pairs.items()):
        b = k + "_B1"
        a = k + "_H1"
        timing = compare(root / b, root / a, [tab[b], tab[a]])
        comp.append(dict(pair=k, scenario_sha256=assignment, **timing))
    check(all(sha(root / k) == v for k, v in inputs.items()), "changed input")
    csvfile(dest / "deadline.csv", deadline)
    csvfile(dest / "ledger.csv", list(tab.values()))
    csvfile(dest / "alignment.csv", comp)
    csvfile(dest / "approach_b1.csv", warning)
    csvfile(dest / "departures_b1.csv", motion)
    print("R34 matched", len(comp), len(warning), len(motion))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reports", type=Path, default=REPORT)
    args = parser.parse_args()
    run(args.dest, args.reports)
