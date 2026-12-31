"""Portable S2 calculations. Uses only the published small tables and stdlib."""

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from research.r37.records import REPORT, check, csvfile, rows

ROOT = REPORT / "supplement/sense"
METHODS = ("actual", "S15", "E15", "F15", "M15", "P15", "S17", "U")
HINTS = ["H26", "W30", "T3"]


def bucket(collection, keys):
    out = defaultdict(list)
    for item in collection:
        out[tuple(item[k] for k in keys)].append(item)
    return out


def independently(z, images):
    goal = json.loads(z["goal"])
    t = int(z["tick"])
    check(len(images) == 5 and t - int(z["entered"]) >= 35, "sample count")
    check(
        all(int(z["entered"]) <= d <= t and int(z["version"]) <= u <= d for d, u, *_ in images)
        and all(a[0] < b[0] and a[1] < b[1] for a, b in zip(images, images[1:], strict=False)),
        "available distinct sources",
    )

    def err(p):
        return math.hypot(p[0] - goal[0], p[1] - goal[1]) * 1000

    center = [sorted(x[j] for x in images)[2] for j in (2, 3)]
    v = err(images[-1][2:])
    xy = {
        "S15": v,
        "E15": v,
        "S17": v,
        "U": v,
        "F15": err(images[0][2:]),
        "M15": err(images[2][2:]),
        "P15": err(center),
    }
    ok = int(z["pads"]) == 0 and int(z["support"]) & 4 and float(z["speed_mm_s"]) < 15
    hint = {}
    for m, d in xy.items():
        if not ok:
            hint[m] = "0"
        elif m == "U" and 13 < d <= 17:
            hint[m] = "?"
        else:
            hint[m] = str(int(d <= (17 if m == "S17" else 15)))
    return xy, hint


def verify(z):
    frames = json.loads(z["images"])
    scores, methods = independently(z, frames)
    check(
        all(val == z[m] for m, val in methods.items()) and z["actual"] == z["S15"],
        "observed decision",
    )
    check(
        int(z["n"]) == 5
        and int(z["collect_ms"]) == 10 * (frames[-1][0] - frames[0][0])
        and int(z["age_ms"]) == 10 * (int(z["tick"]) - frames[-1][1])
        and z["extra_ms"] == "0",
        "timing",
    )
    check(
        all(
            abs(float(z[k]) - scores[m]) < 1e-7
            for k, m in (
                ("median_mm", "P15"),
                ("latest_mm", "S15"),
                ("oldest_mm", "F15"),
                ("middle_mm", "M15"),
            )
        ),
        "projection",
    )
    expected = not (
        int(z["missing_B_frames"])
        or int(z["pad_frames"])
        or float(z["peak_xy_mm"]) > 15
        or float(z["peak_speed_mm_s"]) >= 15
    )
    check(str(int(expected)) == z["truth"], "preceding window")
    check((int(z["tick"]) < 4200) == (z["cohort"] == "eligible"), "cutoff")
    if z["mode"] == "published":
        past = json.loads(z["samples20"])
        check(
            len(past) == 20
            and past[-5:] == frames
            and all(a[0] < b[0] and a[1] < b[1] for a, b in zip(past, past[1:], strict=False)),
            "past",
        )


def tabulate(sub, m):
    den = len(sub)
    fp = [z for z in sub if z[m] == "1" and z["truth"] == "0"]
    fn = [z for z in sub if z[m] == "0" and z["truth"] == "1"]
    abstain = sum(z[m] == "?" for z in sub)
    missing = sum(z[m] == "NA" for z in sub)
    n = den - abstain - missing
    return dict(
        n=den,
        tasks=len({z["name"] for z in sub}),
        positive=sum(z["truth"] == "1" for z in sub),
        alerts=sum(z[m] == "1" for z in sub),
        fp=len(fp),
        fn=len(fn),
        abstain=abstain,
        missing=missing,
        classified=n,
        coverage=n / den if den else None,
        conditional_error=(len(fp) + len(fn)) / n if n else None,
        errors_if_all_abstentions_wrong=len(fp) + len(fn) + missing + abstain,
    )


def safe_prefix(records, m):
    kept = []
    first = []
    for group in bucket(records, ["name"]).values():
        for z in sorted(group, key=lambda v: int(v["tick"])):
            kept.append(z)
            if any(z[k] != z["actual"] for k in (METHODS if m == "any" else [m])):
                first.append(z)
                break
    return kept, first


def main_readout(rec):
    stats = []
    diffs = []
    limits = []
    ages = []
    strata = []
    mechanisms = []
    for z in rec:
        verify(z)
    for (mode, q, cohort), group in bucket(rec, ["mode", "group", "cohort"]).items():
        hdr = dict(mode=mode, group=q, cohort=cohort)
        common, all_diff = safe_prefix(group, "any")
        for m in METHODS:
            prefix, first = safe_prefix(group, m)
            for k, sample in [
                ("all", group),
                ("self_prefix", prefix),
                ("common_prefix", common),
                ("self_first_difference", first),
                ("any_first_difference", all_diff),
            ]:
                stats.append(dict(hdr, scope=k, method=m, **tabulate(sample, m)))
            for z in first:
                diffs.append(
                    dict(
                        hdr,
                        method=m,
                        name=z["name"],
                        ordinal=z["ordinal"],
                        tick=z["tick"],
                        observed=z["actual"],
                        alternate=z[m],
                        truth=z["truth"],
                        future="NA",
                    )
                )
            for (template,), sub in bucket(group, ["template"]).items():
                strata.append(dict(hdr, template=template, method=m, **tabulate(sub, m)))
        for k in [
            "collect_ms",
            "age_ms",
            "oldest_to_decision_ms",
            "source_span_ms",
            "wait_ms",
            "extra_ms",
        ]:
            values = [int(z[k]) for z in group]
            ages.append(
                dict(
                    hdr,
                    clock=k,
                    n=len(group),
                    min_ms=min(values),
                    median_ms=median(values),
                    max_ms=max(values),
                    n_unique=len(set(values)),
                )
            )
        for removed in ["none", *sorted({z["template"] for z in group})]:
            for col in ["latest_mm", "median_mm", "peak_xy_mm", "current_truth_mm"]:
                xs = [z for z in group if z["template"] != removed]
                if not xs:
                    continue
                left = [z for z in xs if z["truth"] == "1"]
                right = [z for z in xs if z["truth"] == "0"]
                if not left or not right:
                    continue
                hi = max(left, key=lambda z: float(z[col]))
                lo = min(right, key=lambda z: float(z[col]))
                limits.append(
                    dict(
                        hdr,
                        omit=removed,
                        n=len(xs),
                        field=col,
                        max_pos=hi[col],
                        at_pos=hi["name"],
                        t_pos=hi["tick"],
                        min_neg=lo[col],
                        at_neg=lo["name"],
                        t_neg=lo["tick"],
                    )
                )
        for m, col, threshold in [
            ("S15", "latest_mm", 15),
            ("P15", "median_mm", 15),
            ("S17", "latest_mm", 17),
        ]:
            x = [z for z in group if (float(z[col]) <= threshold) != (z["truth"] == "1")]
            mechanisms.append(
                dict(
                    hdr,
                    method=m,
                    n=len(group),
                    xy_only_error=len(x),
                    other_blocked=sum(z["other"] == "0" for z in group),
                    xy_only_fp=sum(z["truth"] == "0" for z in x),
                    xy_only_fn=sum(z["truth"] == "1" for z in x),
                )
            )
    return dict(
        metrics=stats,
        first=diffs,
        edges=limits,
        ages=ages,
        templates=strata,
        position_only=mechanisms,
    )


def masking(rec):
    out = []
    flips = []
    eligible = [z for z in rec if z["mode"] == "published" and z["cohort"] == "eligible"]
    for (g,), group in bucket(eligible, ["group"]).items():
        for lag in range(16):
            examples = []
            for z in group:
                frames = json.loads(z["samples20"])[15 - lag : 20 - lag]
                xy, test = independently(z, frames)
                recoded = dict(z, **test, age=10 * (int(z["tick"]) - frames[-1][1]))
                examples.append(recoded)
                for m in ["S15", "P15", "S17", "U"]:
                    if test[m] not in (z["truth"], "?"):
                        flips.append(
                            dict(
                                group=g,
                                name=z["name"],
                                tick=z["tick"],
                                masked=lag,
                                method=m,
                                truth=z["truth"],
                                hint=test[m],
                                peak_mm=z["peak_xy_mm"],
                                xy_mm=xy[m],
                                newest=frames[-1][1],
                                age_ms=recoded["age"],
                            )
                        )
            for m in ("S15", "S17", "P15", "U"):
                out.append(
                    dict(
                        group=g,
                        masked=lag,
                        method=m,
                        age_min_ms=min(z["age"] for z in examples),
                        age_max_ms=max(z["age"] for z in examples),
                        **tabulate(examples, m),
                    )
                )
    return dict(masking=out, mask_errors=flips)


def independent_hints(rec):
    p = json.loads(rec["signals"])
    check(
        len(p) == 3
        and [s[0] for s in p] == list(range(int(rec["tick"]) - 2, int(rec["tick"]) + 1)),
        "coverage",
    )

    def simple(f, hi):
        return 9 <= f[1] <= hi and f[2] > 0.2

    signals = [
        simple(p[-1], 26),
        simple(p[-1], 30),
        all(simple(v, 30) and v[3] >= 545 and v[4] == 0 for v in p),
    ]
    check([str(int(v)) for v in signals] == [rec[k] for k in HINTS], "inconsistent proxy")
    check(int(rec["pads"]) != 0 or not any(signals), "force without pad")
    return signals


def hold_readout(root):
    ds, spans, segs, examples = [
        rows(root / (f + ".csv"))
        for f in ("hold_decisions", "hold_spans", "hold_segments", "loss_examples")
    ]
    sums = []
    bystate = []
    losses = []
    bycase = bucket(spans, ["name", "close_ms"])
    at_probe = bucket(examples, ["name", "close_ms"])
    check(len(ds) == 646 and len(segs) == len(bycase) == 272, "hold coverage")
    for r in ds:
        independent_hints(r)
        check(
            (r["held"] == "1") == (r["pads"] == "3" and r["support"] == "0")
            and (r["held_high"] == "1") == (r["held"] == "1" and float(r["z_mm"]) >= 580),
            "suspension",
        )
    for r in examples:
        independent_hints(r)
    active = [d for d in ds if d["point"] == "detector"]
    unique = bucket(active, ["name"])
    check(len(active) == 604 and len(unique) > 100, "detector population")
    for rec in segs:
        k = rec["name"], rec["close_ms"]
        series = bycase[k]
        check(
            int(series[0]["start_tick"]) * 10 == int(rec["first_up_ms"])
            and (int(series[-1]["until_tick"]) - 1) * 10
            < int(rec["until_ms"])
            <= int(series[-1]["until_tick"]) * 10
            and all(
                s["until_tick"] == u["start_tick"] for s, u in zip(series, series[1:], strict=False)
            )
            and sum(int(v["until_tick"]) - int(v["start_tick"]) for v in series)
            == int(rec["observed"]),
            "span evidence",
        )
        for z in series:
            z["group"] = rec["group"]
            z["n"] = int(z["until_tick"]) - int(z["start_tick"])
            check(z["n"] > 0 and int(z["published"]) >= int(z["selected"]), "duration")
            if z["state"] in ("supported", "strict", "unheld_air"):
                check(all(z[m] == "0" for m in HINTS), "unheld sensor ambiguity")
        if rec["first_loss_ms"] == "NA":
            continue
        check(
            int(rec["first_lift_ms"])
            < int(rec["detach_ms"])
            <= int(rec["first_loss_ms"])
            <= int(rec["confirmed_loss_ms"]),
            "not a loss after lift",
        )
        check(k in at_probe, "no loss witnesses")
        detectors = [
            r
            for r in unique[k[:1]]
            if r["branch_loss"] == "1"
            and int(rec["first_up_ms"]) <= int(r["tick"]) * 10 < int(rec["until_ms"])
        ]
        check(len(detectors) == 1, "wrong loss trigger")
        t = detectors[0]
        dst = dict(
            group=rec["group"],
            name=rec["name"],
            arm=rec["arm"],
            template=rec["template"],
            detached_ms=rec["detach_ms"],
            detection_ms=10 * int(t["tick"]),
            first_support_ms=rec["first_loss_ms"],
            support=rec["actual_loss_surface"],
            confirmed_ms=rec["confirmed_loss_ms"],
            where=t["phase"],
            pads_when_detected=t["pads"],
            support_when_detected=t["support"],
        )
        for m in HINTS:
            nohint = next(
                z
                for z in at_probe[k]
                if int(z["tick"]) * 10 >= int(rec["detach_ms"]) and z[m] == "0"
            )
            dst[m + "_no_hint_ms"] = 10 * int(nohint["tick"])
            dst[m + "_veto"] = t[m]
            check(
                dst[m + "_no_hint_ms"] - int(rec["detach_ms"])
                == int(rec[m + "_off_after_detach_ms"]),
                "delay",
            )
        losses.append(dst)
    for (group,), g in bucket(ds, ["group"]).items():
        for phase in ["all_detectors", "LIFT", "CHECK_ALIGN_B", "WALK_EXEC", "RECOVER_WAIT_DROP"]:
            trials = [
                z
                for z in g
                if z["phase"] == phase or (phase == "all_detectors" and z["point"] == "detector")
            ]
            subset = [x for x in trials if x["branch_loss"] == "1" or x["point"] == "settle"]
            for method in HINTS:
                hp = [x for x in subset if x[method] == "1"]
                sums.append(
                    dict(
                        group=group,
                        phase=phase,
                        method=method,
                        exits=len(trials),
                        loss_tests=len(subset),
                        actually_dual_air=sum(x["held"] == "1" for x in subset),
                        actually_580=sum(x["held_high"] == "1" for x in subset),
                        no_pad_supported=sum(x["unheld_supported"] == "1" for x in subset),
                        neither=sum(x["unheld_supported"] == x["held"] == "0" for x in subset),
                        hint=len(hp),
                        hint_dual_air=sum(x["held"] == "1" for x in hp),
                        hint_dual_high=sum(x["held_high"] == "1" for x in hp),
                        hint_supported_loss=sum(x["unheld_supported"] == "1" for x in hp),
                        hint_unknown=sum(x["unheld_supported"] == x["held"] == "0" for x in hp),
                    )
                )
    for (g, flag, label), series in bucket(spans, ["group", "after_suspended", "state"]).items():
        for mode in ["published", "selected"]:
            sub = [z for z in series if z[mode] == "1"]
            hints = {m: sum(z["n"] for z in sub if z[m] == "1") for m in HINTS}
            bystate.append(
                dict(
                    group=g,
                    after_suspended=flag,
                    state=label,
                    mode=mode,
                    ticks=sum(z["n"] for z in sub),
                    tasks=len({z["name"] for z in sub}),
                    **hints,
                )
            )
    check(
        len(losses) == 36 and sum(int(z["actual_loss_surface"] == "2") for z in segs) == 12,
        "physical examples",
    )
    check(sum(z["n"] for z in spans) == 265029, "frame count")
    return dict(detect=sums, physical_losses=losses, hold_coverage=bystate)


def audit(root=ROOT, dest=None):
    rec = rows(root / "verification.csv")
    pop = rows(root / "population.csv")
    check(
        len(pop) == 167
        and len(rec) == 438
        and sum(int(z["verification_points"]) for z in pop) == len(rec) // 2,
        "denominators",
    )
    check(
        all(
            len(g) == 2 and {v["mode"] for v in g} == {"published", "selected"}
            for g in bucket(rec, ["name", "tick"]).values()
        ),
        "pairing",
    )
    check(
        Counter(z["group"] for z in rec if z["cohort"] == "eligible" and z["mode"] == "published")
        == dict(D=50, V=25, J1=38, R34=102),
        "eligible calls",
    )
    expected = main_readout(rec) | masking(rec) | hold_readout(root)
    if dest is not None:
        dest.mkdir(exist_ok=False)
    for key, content in expected.items():
        if dest is not None:
            csvfile(dest / (key + ".csv"), content)
        else:
            actual = rows(root.parent / "score" / (key + ".csv"))
            ref = [{k: ("NA" if v is None else str(v)) for k, v in z.items()} for z in content]
            check(actual == ref, "result changed: " + key)
    for q in ("D", "V", "J1", "R34"):
        z = [
            x
            for x in expected["metrics"]
            if x["mode"] == "published"
            and x["group"] == q
            and x["cohort"] == "eligible"
            and x["scope"] == "all"
        ]
        print(
            q,
            z[0]["n"],
            "positive",
            z[0]["positive"],
            "FP/FN/?",
            [(x["method"], x["fp"], x["fn"], x["abstain"]) for x in z],
        )
    print(
        "S2",
        len(rec) // 2,
        "opportunities including late.",
        len(expected["physical_losses"]),
        "physical losses.",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", type=Path, default=None)
    audit(dest=cli.parse_args().write)
