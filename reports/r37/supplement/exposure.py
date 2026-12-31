"""Recount trigger, paired physical and observability denominators separately."""

import argparse
import math
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from .audit_contact import ROOT, csvbytes, read, require
from .opportunities import ARMS, FLAGS, NA, opportunity_tables, public, unique


def boundaries(stage, cases, pairs):
    out = []
    for arm in ARMS[:3]:
        seq = [q for q in pairs if q["comparison"] == "C3-" + arm]
        for scope, sub in [
            ("assigned", seq),
            ("both_started", [k for k in seq if k["both"]]),
            ("same_local_difference", [k for k in seq if k["same_local_difference"]]),
        ]:
            num = len(sub)
            win = sum(x["trial"] == "1" and x["reference"] == "0" for x in sub)
            loss = sum(x["trial"] == "0" and x["reference"] == "1" for x in sub)
            n = win + loss
            known = sum(q["known"] for q in sub)

            def margin(what, rows_=sub, size=num):
                return 100 * sum(int(row[what]) for row in rows_) / size if size else None

            out.append(
                dict(
                    stage=stage,
                    comparison="C3-" + arm,
                    scope=scope,
                    n=num,
                    both=sum(x["both"] for x in sub),
                    both_B=sum(x["both_B"] for x in sub),
                    real_c3_changed=sum(x["c3_intervention"] for x in sub),
                    either_changed=sum(x["either"] for x in sub),
                    same_local_difference=sum(x["same_local_difference"] for x in sub),
                    equal_schedule_and_local=sum(x["same_local_and_schedule"] for x in sub),
                    known_and_local=sum(x["known_and_local"] for x in sub),
                    known=known,
                    wins=win,
                    same_pass=sum(x["reference"] == x["trial"] == "1" for x in sub),
                    same_fail=sum(x["reference"] == x["trial"] == "0" for x in sub),
                    losses=loss,
                    unknown=num - known,
                    disagreement_upper95_iid=1 - 0.025 ** (1 / known) if known and not n else None,
                    credit_pp=margin("credited_delta"),
                    truth_min_pp=margin("min_delta"),
                    truth_max_pp=margin("max_delta"),
                    p_exact=min(
                        1, 2 * sum(math.comb(n, j) for j in range(min(win, loss) + 1)) / 2**n
                    )
                    if n
                    else None,
                )
            )
    slots = []
    for arm in ARMS:
        seq = [x for x in cases if x["arm"] == arm]
        miss = sum(q["nonstarted"] for q in seq)
        pos = sum(q["at42"] == "1" for q in seq)
        fail = sum(q["at42"] == "0" for q in seq)
        n = len(seq)
        seen = sum(q["acted"] > 0 for q in seq)
        slots.append(
            dict(
                stage=stage,
                arm=arm,
                assigned=n,
                started=n - miss,
                missing=miss,
                with_placement=sum(q["observed"] for q in seq),
                acted_tasks=seen,
                acted_tasks_max=seen + miss,
                passes=pos,
                known_failures=fail,
                unknown_after_start=n - miss - pos - fail,
                known_credit=pos / n,
                physical_upper=(n - fail) / n,
            )
        )
    return out, slots


def diagnostic(points):
    split = []
    proxy = []
    for s in "DV":
        sel = [r for r in points if r["stage"] == s and r["down"]]
        for n in range(8):
            seq = [r for r in sel if int(r["iters"]) == n]
            split.append(
                dict(
                    stage=s,
                    prior_iterations=n,
                    proposals=len(seq),
                    **{
                        k: sum(r[k] for r in seq)
                        for k in (
                            "estimate",
                            "negative",
                            "risk",
                            "eligible",
                            "c3_actual",
                            "acted",
                            "bound",
                        )
                    },
                    real_B=sum(int(r["true_b"]) for r in seq),
                    B_proxy=sum(int(r["support_proxy"]) for r in seq),
                )
            )
        for source in ("all", "C0"):
            same = [d for d in sel if source == "all" or d["arm"] == source]
            estimated = [d for d in same if d["estimate"]]
            proxy.append(
                dict(
                    stage=s,
                    arm=source,
                    down=len(same),
                    pad_proxy=sum(q["dual_proxy"] == "1" for q in same),
                    real_dual=sum(q["true_pads"] == "3" for q in same),
                    support_positive=sum(r["support_proxy"] == "1" for r in same),
                    support_off=sum(q["true_b"] == "0" and q["support_proxy"] == "1" for q in same),
                    support_missed=sum(
                        q["true_b"] == "1" and q["support_proxy"] == "0" for q in same
                    ),
                    real_support=sum(q["true_b"] == "1" for q in same),
                    estimated=len(estimated),
                    min_static_mm=min(float(q["actual_static_margin_mm"]) for q in estimated),
                    min_lower_mm=min(float(q["lower"]) for q in estimated),
                    local_C3_negative=sum(
                        q["eligible"] and float(q["actual_static_margin_mm"]) < 0 for q in estimated
                    ),
                    local_C3_nonnegative=sum(
                        q["eligible"] and float(q["actual_static_margin_mm"]) >= 0
                        for q in estimated
                    ),
                    keep_negative=sum(
                        not q["eligible"] and float(q["actual_static_margin_mm"]) < 0
                        for q in estimated
                    ),
                    keep_nonnegative=sum(
                        not q["eligible"] and float(q["actual_static_margin_mm"]) >= 0
                        for q in estimated
                    ),
                )
            )
    return split, proxy


def composition(points):
    """Descriptive standardisation on attained states. Not causal, no held-out inference."""
    out = []
    for field in (
        "pooled",
        "template",
        "delay_ms",
        "phase",
        "template_delay",
        "iteration",
        "phase_template_delay",
    ):

        def key(z, field=field):
            return {
                "pooled": "all",
                "template": z["template"],
                "delay_ms": z["delay_ms"],
                "phase": z["phase"],
                "template_delay": z["template"] + "@" + z["delay_ms"],
                "iteration": z["iters"],
                "phase_template_delay": "@".join(z[k] for k in ["phase", "template", "delay_ms"]),
            }[field]

        by = defaultdict(list)
        for z in points:
            if z["estimate"]:
                by[key(z)].append(z)
        for label, seq in by.items():
            d = [q for q in seq if q["stage"] == "D"]
            v = [q for q in seq if q["stage"] == "V"]
            out.append(
                dict(
                    field=field,
                    stratum=label,
                    D_n=len(d),
                    V_n=len(v),
                    D_risk=sum(x["risk"] for x in d),
                    V_risk=sum(x["risk"] for x in v),
                    D_rate_at_V_mix_n=len(v) * sum(x["risk"] for x in d) / len(d) if d else None,
                    V_without_overlap=len(v) if not d else 0,
                )
            )
    return out


def stratify(cases, points):
    groups = defaultdict(list)
    stage = cases[0]["stage"]

    def include(k, label, c):
        groups[k, str(label)].append(c)

    for c in cases:
        include("all", "all", c)
        for field in ("block_id", "phase", "template", "delay_ms", "arm", "shift", "position"):
            include(field, c[field], c)
        include("template_delay", c["template"] + "_" + c["delay_ms"], c)
        include("phase_delay", c["phase"] + "_" + c["delay_ms"], c)
        if int(c["order"]) <= 16:
            include("first_four", "all", c)
            for k in ("template", "phase", "delay_ms"):
                include("first_four_" + k, c[k], c)
        if (c["template"], c["delay_ms"]) in (("F2", "0"), ("F3", "40"), ("F4", "0")):
            include("shared_template_delay", "F2@0 F3@40 F4@0", c)
            if int(c["order"]) <= 16:
                include("shared_first_four", "F2@0 F3@40 F4@0", c)
        if stage == "V":
            include(
                "stop",
                "completed"
                if int(c["order"]) <= 16
                else "partial"
                if c["block_id"] == "V05"
                else "later",
                c,
            )
    out = []
    for (label, class_), seq in groups.items():
        names = {x["name"] for x in seq if x["started"] == "1"}
        scope = [z for z in points if z["name"] in names]
        lo = [float(z["lower"]) for z in scope if z["estimate"]]
        st = dict(
            stage=stage,
            field=label,
            subset=class_,
            assigned=len(seq),
            launched=len(names),
            blocks=len({x["block_id"] for x in seq}),
            reached=sum(x["observed"] for x in seq),
            placements=sum(x["places"] for x in seq),
            choices=len(scope),
            native_releases=sum(x["native"] == "RELEASE" for x in scope),
            minimum_lower=min(lo, default=None),
            no_prior=sum(x["why"] == "no_previous_step" for x in scope),
            unconfirmed=sum(x["why"] == "unconfirmed" for x in scope),
            withdrawn=sum(x["state"] == "withdrawn" for x in scope),
            truth_known=sum(x["at42"] != NA for x in seq),
            delivered=sum(x["at42"] == "1" for x in seq),
        )
        st.update({f: sum(z[f] for z in scope) for f in FLAGS})
        st.update({f + "_tasks": sum(z[f] > 0 for z in seq) for f in FLAGS})
        out.append(st)
    return out


def counts(stage, points):
    out = []
    for gate in (
        "choices",
        "down",
        "estimate",
        "negative",
        "bottom_ok",
        "risk",
        "risk_usable",
        "risk_common",
        "eligible",
        "c3_first_reachable",
        "c3_common",
        "c3_actual",
        "usable",
        "held",
        "supported",
        "common",
        "acted",
        "bound",
    ):
        for arm in ("all", *ARMS):
            seq = [
                x
                for x in points
                if (gate == "choices" or x[gate]) and (arm == "all" or arm == x["arm"])
            ]
            out.append(
                dict(
                    stage=stage,
                    arm=arm,
                    gate=gate,
                    points=len(seq),
                    segments=len({(x["name"], x["placement"]) for x in seq}),
                    tasks=len({x["name"] for x in seq}),
                    blocks=len({x["block_id"] for x in seq}),
                    true_B=sum(x["true_b"] == "1" for x in seq),
                    true_both_pad=sum(x["true_pads"] == "3" for x in seq),
                    true_B_dual=sum(x["true_b"] == "1" and x["true_pads"] == "3" for x in seq),
                    actual_wait=sum(x["action"] == "WAIT" for x in seq),
                    actual_release=sum(x["action"] == "RELEASE" for x in seq),
                    local_c3_wait=sum(x["C3"] == "WAIT" for x in seq),
                    local_c3_release=sum(x["C3"] == "RELEASE" for x in seq),
                )
            )
    return out


def paired(root, stage, tasks):
    p = root.parent / stage
    arms = unique(tasks, "block_id", "arm")
    delta = unique(read(p / "first_differences.csv"), "block_id", "comparison")
    forks = unique(read(p / "forks.csv"), "block_id", "comparison")
    prev = unique(
        [
            r
            for r in read(root.parent / "diagnostics" / stage / "exposure.csv")
            if r["endpoint"] == "at42"
        ],
        "block_id",
        "comparison",
    )
    out = []
    for key, q in prev.items():
        block, pair = key
        a, b = (arms[block, c] for c in pair.split("-"))
        both = a["started"] == b["started"] == "1"
        d = delta[key]
        f = forks.get(key, {})
        point = min(
            [int(r["actual_first"]) * 10 for r in (a, b) if r["actual_first"] is not None],
            default=None,
        )
        known = a["at42"] != NA and b["at42"] != NA
        has = bool(both and point is not None)
        matched = bool(
            has
            and all(
                f.get(k) == "1"
                for k in (
                    "both_deciding",
                    "in_common",
                    "same_visible",
                    "same_features",
                    "same_history",
                )
            )
        )
        early = bool(
            has
            and (
                d["pre_origin_first_state_ms"] != NA
                or d["first_state_ms"] != NA
                and int(d["first_state_ms"]) < point
            )
        )
        chosen = bool(has and d["first_selected_ms"] != NA and int(d["first_selected_ms"]) < point)
        local = bool(
            matched
            and not early
            and f.get("left_action") != f.get("right_action")
            and f["left_candidate"] == f["right_candidate"]
        )
        status = (
            "unmeasured"
            if not both
            else "no_intervention"
            if not has
            else "outside_overlap"
            if f.get("in_common") != "1"
            else "earlier_physical_difference"
            if early
            else "unmatched_local_inputs"
            if not matched
            else "same_choice"
            if f["left_action"] == f["right_action"]
            else "matched_local_difference"
        )
        require(
            status == q["exposure"]
            and int(q["min_delta"]) == (a["at42"] == "1") - (b["at42"] != "0")
            and int(q["max_delta"]) == (a["at42"] != "0") - (b["at42"] == "1"),
            "paired original",
        )
        out.append(
            dict(
                stage=stage,
                block=block,
                comparison=pair,
                c3=a["order"],
                comparator=b["order"],
                both=int(both),
                both_B=int(a["observed"] and b["observed"]),
                c3_intervention=int(a["acted"] > 0),
                other_intervention=int(b["acted"] > 0),
                either=int(has),
                first_ms=point,
                earlier_selection=int(chosen) if has else None,
                first_selection_ms=d["first_selected_ms"],
                first_state_ms=d["first_state_ms"],
                exposure=status,
                same_local_difference=int(local),
                same_local_and_schedule=int(local and not chosen),
                trial=a["at42"],
                reference=b["at42"],
                known=int(known),
                known_and_local=int(known and local),
                truth_change=int(a["at42"] != b["at42"]) if known else None,
                credited_delta=q["credited_delta"],
                min_delta=q["min_delta"],
                max_delta=q["max_delta"],
            )
        )
    return out


def subset_sensitivity(cases):
    blocks = sorted({x["block_id"] for x in cases})
    require(len(blocks) == 8 and all(x["stage"] == "D" for x in cases), "D only")
    results = []
    for subset in combinations(blocks, 4):
        seq = [x for x in cases if x["block_id"] in subset]
        results.append(
            dict(
                blocks=" ".join(subset),
                slots=len(seq),
                **{
                    k: sum(i[k] for i in seq)
                    for k in ("risk", "eligible", "c3_common", "c3_actual", "acted")
                },
            )
        )
    return results


def audit(root=ROOT, dest=None):
    aggregate = defaultdict(list)
    all_points = []
    for stage in ("D", "V"):
        cases, points, events = opportunity_tables(stage, root)
        all_points.extend(points)
        pairlist = paired(root, stage, cases)
        b, s = boundaries(stage, cases, pairlist)
        for label, seq in dict(
            tasks=cases,
            funnel=counts(stage, points),
            steps=list(map(public, points)),
            changes=events,
            strata=stratify(cases, points),
            pairs=pairlist,
            paired_bounds=b,
            slots=s,
        ).items():
            aggregate[label].extend(seq)
        if stage == "D":
            aggregate["four_of_eight"] = subset_sensitivity(cases)
        print(
            stage, len(cases), "assigned", len(points), "points", Counter(x["why"] for x in points)
        )
    aggregate["depth"], aggregate["proxies"] = diagnostic(all_points)
    aggregate["composition"] = composition(all_points)
    if dest:
        dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    for label, table in aggregate.items():
        data = csvbytes(table)
        if dest:
            with (dest / (label + ".csv")).open("xb") as f:
                f.write(data)
        else:
            require(
                (root / "reach" / (label + ".csv")).read_bytes() == data, "exposure drift " + label
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", type=Path)
    audit(dest=parser.parse_args().write)
