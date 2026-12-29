"""Post-hoc R34 timing audit on all noisy G1 pairs. No plant or policy entry.

Split first receiver actions using original segment clocks. Reconstruct the
synchronous camera values, check the old D2 branch tests and read the physical
consequences on each *actual* branch. Not an H1+XR estimate of other actions.
"""

import argparse
import hashlib
import math
import os
from collections import Counter
from pathlib import Path

import numpy as np

from research.r34.common34 import DeployableObsFilter
from research.r36_j1_results import measure

from . import contact, pickup
from .records import REPORT, check, csvfile, data, rows, save, sha
from .trace import splines


def common_image(s, key, tick):
    seed = int(hashlib.sha256(("obs_" + key).encode()).hexdigest()[:8], 16)
    f = DeployableObsFilter(seed)
    image = None
    for frame in s[: 5 * tick + 1 : 5]:
        r = [0.0] * 52
        r[30:33] = frame[49:52]
        r[33:36] = frame[56:59]
        r[48:52] = frame[52:56]
        image = f.apply(tuple(r))
    return np.array(image[30:33])


def selection(p, t):
    report = data(p / "agent_report.json")
    event = rows(p / "events.csv")
    trace = report["trace"]
    phase = next(label for tick, label in reversed(trace) if tick <= t)
    branch = next((z for z in report["decisions"] if z["tick"] == t), {})
    receiver = [e for e in event if int(e["tick"]) == t and not e["event"].startswith("safety")]
    check(len(receiver) <= 1, "ambiguous receiver")
    return phase, branch, receiver[0] if receiver else {}


def read_turn(g, half, p, record, t, phase, decision, rx):
    o = int(record["origin"])
    ev = rows(p / "events.csv")
    s, bind = splines(p)
    j = o + 5 * t
    trace = data(p / "agent_report.json")["trace"]
    start = next(a for a, label in reversed(trace) if label == "DESCEND_PLACE" and a <= t)
    check(all(int(e["tick"]) != -1 for e in ev), "tick")
    prior = [e for e in ev if start <= int(e["tick"]) < t and e["event"] == "submit"]
    at = s[j]
    slot = (0.425, float(record["goal_y_m"]))
    obj = common_image(s[o:], record["pair"], t)
    xy = 1000 * np.linalg.norm(obj[:2] - slot)
    y = 1000 * np.linalg.norm(at[49:51] - slot)
    ee = (at[17] - 0.53) * 1000
    norm = math.hypot(xy, ee)
    now = len(prior)
    b1 = norm <= 7 or now >= 5
    h1 = (xy <= 9 and abs(ee) <= 6.5) or now >= 8
    released = phase == "RELEASE"
    check(b1 != h1 and released == (b1 if record["arm"] == "B1" else h1), "D2 conditions")
    if released:
        check(
            decision["point"] == "D2_pre_release"
            and not rx
            and round(xy, 2) == decision["obj_err_mm"],
            "release",
        )
    else:
        check(rx["event"] == "submit", "expected further descent")
        check(abs(1000 * float(rx["dz"]) + 1.45 * ee) < 1e-7, "different G1 gain")
    check(prior, "no common descent")
    k, a, b = bind[int(prior[-1]["id"])]
    same = any(t0 == t and name == "RELEASE" for t0, name in trace)
    check(released == same, "transition clock")
    openings = [
        e for e in ev if int(e["tick"]) > t and e["event"] == "grip" and float(e["grip"]) >= 0.035
    ]
    open_k = int(openings[0]["step"]) if openings else None
    if released:
        check(open_k == j + 5, "first jaw")
    stop = next(
        (
            int(e["step"])
            for e in ev
            if e["event"] == "grip" and float(e["grip"]) < 0.02 and int(e["step"]) > j
        ),
        None,
    )
    end = min(stop or len(s), o + 21000)
    i = np.arange(j, end)
    pad = s[i, 59] > 0
    supported = (s[i, 61].astype(int) & 4) != 0
    wrench = (s[i, 7].astype(int) & 1) != 0
    on_object = wrench & (i >= open_k if open_k is not None else False)
    when = measure.first(on_object)
    move = None
    impulse = None
    if when is not None:
        ix = i[on_object]
        check(ix[-1] + 1 < end and np.max(np.diff(ix)) == 1, "partial pulse")
        move = 1000 * (s[ix[-1] + 1, 50] - s[ix[0], 50])
        impulse = float(np.sum(s[ix, 60]) * 0.002)
    w = pickup.gap(g, s[i], "b")
    masks, dist, _ = contact.inspect(g, s, i, half)
    check(not masks["pad_aligned"] and not masks["support_aligned"], "misaligned contacts")

    def clock(k):
        return None if k is None else 2 * (int(k) - o)

    def when_true(mask):
        m = measure.first(mask)
        return None if m is None else clock(i[m])

    return dict(
        name=p.name,
        tick=t,
        arm=record["arm"],
        sample_start_ms=10 * start,
        seen_xy_mm=xy,
        actual_xy_mm=y,
        ee_minus_target_mm=ee,
        residual_mm=norm,
        prior_binds=now,
        previous_dz_mm=b - a,
        progress_mm=1000 * (s[k, 17] - at[17]),
        prior_endpoint_mm=b,
        prior_minus_ee_mm=b - 1000 * at[17],
        initial_wrist_mm=w[0],
        initial_gap_mm=dist[0],
        dual=bool(at[59] == 3),
        supported=bool(supported[0]),
        expected_B1=bool(b1),
        expected_H1=bool(h1),
        action="enter_release" if released else "submit",
        delta_z_mm=None if released else 1000 * float(rx["dz"]),
        interval_end_ms=clock(end),
        next_close_ms=clock(stop),
        open_ms=clock(open_k),
        actual_detach_ms=when_true(~pad & (i > open_k)) if open_k else None,
        min_wrist_mm=w.min(),
        min_wrist_ms=clock(i[int(np.argmin(w))]),
        wrench_ms=when_true(on_object),
        wrench_duration_ms=int(2 * sum(on_object)),
        wrench_pad_ms=int(2 * sum(on_object & pad)),
        normal_impulse_Ns=impulse,
        cube_delta_y_mm=move,
        first_observed_floor_ms=when_true((s[i, 61].astype(int) & 2) != 0),
        at42=record["at42"],
        exit42=record["measured_exit42"],
    )


def samples(root, ledger, actions):
    """The two place forks with known unequal physical outcomes. No other selection."""
    split = 0
    for z in actions:
        n = z["name"]
        if {ledger[n[:-2] + i]["at42"] for i in ("H1", "B1")} != {"1", "0"}:
            continue
        p = root / n
        r = ledger[n]
        o = int(r["origin"])
        s, b = splines(p)
        reference = {k: q for k, _, q in b.values()}
        check(r["family"] in ("F3", "F6"), "unexpected discordant")
        late = r["family"] == "F6"
        # F3 at the decision difference, F6 at release-triggered impulse onset
        start = z["wrench_ms"] if late else 10 * z["tick"]
        if late:
            check(
                start == z["open_ms"] + 920 and z["wrench_duration_ms"] == 120, "bad pulse timing"
            )
        k0 = o + start // 2
        end = min(k0 + (351 if late else 427), len(s))
        check(k0 < end, "empty window")
        split += 1
        q = None
        for k in range(k0, end):
            q = reference.get(k, q)
            yield dict(
                name=n,
                case=r["family"],
                arm=r["arm"],
                ms=2 * (k - o),
                elapsed_ms=2 * (k - k0),
                end_z_mm=q,
                tcp_z_mm=1000 * s[k, 17],
                feet=int(s[k, 4]),
                pad=int(s[k, 59]),
                pad_force_N=s[k, 60],
                support=int(s[k, 61]),
                dy_mm=1000 * (s[k, 50] - s[k0, 50]),
                z_mm=1000 * s[k, 51],
                pulse=bool(int(s[k, 7]) & 1),
            )
    check(split == 4, "coverage of distinct outcomes")


def run(src, dest):
    root = Path(os.environ["R34"]) / "confirm34_deployable"
    check(all(sha(root / k) == v for k, v in data(src / "inputs.json").items()), "changed R34 raw")
    g, half = contact.setup()
    ledger = {r["name"]: r for r in rows(src / "ledger.csv")}
    cases = []
    actions = []
    for pair in rows(src / "alignment.csv"):
        key = pair["pair"]
        b = ledger[key + "_B1"]
        h = ledger[key + "_H1"]
        out = dict(pair, B1=b["at42"], H1=h["at42"])
        if pair["overlap_steps"] == "0":
            out["kind"] = "missing_origin"
        elif pair["first_command_ms"] == "NA":
            out["kind"] = "no_different_reception"
        else:
            t = int(pair["first_command_ms"]) // 10
            a1, a2 = (selection(root / r["name"], t) for r in (b, h))
            for label, (phase, decision, rx) in zip(("B1", "H1"), (a1, a2), strict=True):
                out[label + "_phase"] = phase
                out[label + "_event"] = rx.get("event", "none")
                out[label + "_choice"] = decision.get("choice", "none")
            if {a1[0], a2[0]} == {"DESCEND_PLACE", "RELEASE"}:
                out["kind"] = "place_" + ("B1_first" if a1[0] == "RELEASE" else "H1_first")
                d1, d2 = (
                    read_turn(g, half, root / r["name"], r, t, *x) for r, x in ((b, a1), (h, a2))
                )
                for j in (
                    "seen_xy_mm",
                    "actual_xy_mm",
                    "ee_minus_target_mm",
                    "prior_binds",
                    "progress_mm",
                    "initial_gap_mm",
                    "initial_wrist_mm",
                    "prior_endpoint_mm",
                ):
                    check(d1[j] == d2[j], "different decision inputs " + j)
                check(int(pair["first_state_ms"]) >= 10 * t, "earlier measured state difference")
                actions.extend((d1, d2))
            else:
                out["kind"] = a2[1].get("point", a1[1].get("point", "other"))
        cases.append(out)
    check(len(cases) == 48 and len(actions) > 0, "missing pairs")
    dest.mkdir(parents=True, exist_ok=False)
    csvfile(dest / "comparisons.csv", cases)
    csvfile(dest / "turns.csv", actions)
    csvfile(dest / "samples.csv", list(samples(root, ledger, actions)))
    count = Counter(r["kind"] for r in cases)
    save(dest / "forks.json", dict(count))
    print(count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--src", type=Path, default=REPORT / "historical")
    args = parser.parse_args()
    run(args.src, args.dest)
