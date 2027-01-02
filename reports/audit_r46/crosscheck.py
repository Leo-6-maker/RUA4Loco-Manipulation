"""Cross-check the public R46 projections and select non-executable diagnostic sources."""

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median


def rows(base, name):
    with (base / (name + ".csv")).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def check(ok, why):
    if not ok:
        raise ValueError(why)


def group_by_block(seq):
    keyed = {r.get("block_id", r.get("block")): r for r in seq}
    check(len(seq) == len(keyed) and None not in keyed, "duplicate/missing block")
    return keyed


def shortlist(votes):
    # Neither outcomes, contact labels, accepted times nor later motion enter selection.
    cells = defaultdict(list)
    for v in votes:
        if v["s1"] == "outside":
            continue
        check(v["s1"] in ("soft_start", "unchanged"), "unexpected vote")
        key = (int(v["delay"]), int(v["relative"]), v["s1"])
        priority = hashlib.sha256(("R46C6-v1|" + v["block"]).encode()).hexdigest()
        cells[key].append((priority, v["block"]))
    selected = []
    for delay in (0, 40):
        for phase in range(4):
            for vote, n in (("soft_start", 2 if phase % 2 == 0 else 0), ("unchanged", 1)):
                ranked = sorted(cells[delay, phase, vote])
                for _, block in ranked[:n]:
                    selected.append(dict(source=block, xr_ms=delay, relative=phase, s1=vote))
    return selected


def audit(a, c):
    host = rows(a, "host_checks")
    scores = rows(a, "score_only")
    sources = rows(a, "sources")
    check(len(scores) == len(sources) == 260, "A sources")
    check(len(host) == len({r["run_id"] for r in host}) == 412, "A host")
    src = group_by_block(sources)
    score = group_by_block(scores)
    for k, r in score.items():
        check(src[k]["run_id"] == r["run_id"], k)
        for m in ("at42", "J"):
            check(src[k][m] == r["v_" + m], k)
    exposure = {}
    for rule in ("h", "p"):
        arm = [r for r in scores if r[rule + "_has_divergence"] == "1"]
        exposure[rule] = dict(
            votes=len(arm),
            prior_success=sum(int(r["v_at42"]) for r in arm),
            prior_failure_by_stage=Counter(r["stage"] for r in arm if r["v_at42"] == "0"),
            contact=Counter(r[rule + "_first_gt_contact_class"] for r in arm),
        )
    events = rows(a, "place_events")
    final = group_by_block([r for r in events if r["attempt_index"] == r["total_attempts_in_run"]])
    for k, r in final.items():
        check(r["run_id"] == src[k]["run_id"], k)
    finish = rows(c, "finish")
    r44 = group_by_block([r for r in finish if r["cohort"] == "r44G2" and r["arm"] == "V"])
    check(set(r44) == {k for k in src if src[k]["stage"] == "G2"} and len(r44) == 144, "V")
    no_open = {}
    for k, r in r44.items():
        for field, key in (
            ("delay", "delay_ms"),
            ("relative", "relative_rl_phase"),
            ("at42", "at42"),
            ("J", "J"),
            ("arm", "arm"),
            ("phase_end", "final_phase"),
        ):
            check(r[field] == src[k][key], (k, field))
        if r["stage_loss"] != "relift_no_last_open":
            continue
        check(r["b_lifts"] == r["b_closes"] == "1" and not r["last_open_ms"], k)
        if r["phase_end"] == "PRE_PLACE":
            step = "pre_place"
        else:
            event = final[k]
            check(r["phase_end"] == "DESCEND_PLACE" and event["is_first_place"] == "0", k)
            check(int(event["enter_ms"]) >= int(r["b_lift_ms"]), k)
            step = "completed_down_" + event["n_completed_down"]
        no_open[k] = dict(state=step, first_P_attempt=score[k]["p_first_attempt"])
    m_late = [
        e
        for e in final.values()
        if e["stage"] == "M"
        and e["is_first_place"] == "0"
        and e["exit_next_phase"] == "TRUNCATED_4200"
    ]
    late = [r for r in r44.values() if r["b_lift_ms"] and int(r["b_lift_ms"]) >= 37000]
    votes = rows(c, "votes")
    sl = [v for v in votes if v["template"] == "SL" and v["s1"] != "outside"]
    picks = [v for v in sl if v["s1"] == "soft_start"]
    rv = [v for v in votes if v["cohort"] == "r44G2"]
    check(set(group_by_block(rv)) == set(r44), "V votes")
    candidates = shortlist(rv)
    targets = group_by_block(
        [r for r in rows(c, "targets") if r["cohort"] == "r44G2" and r["arm"] == "V"]
    )
    onsets = rows(c, "onsets")
    onset = group_by_block(onsets)
    groups = defaultdict(list)
    for v in rv:
        k = v["block"]
        o = onset[k]
        check(o["order"] == v["order"] == targets[k]["order"] == r44[k]["order"], k)
        if v["s1"] == "soft_start" and o["status"] == "aligned":
            groups[o["edge_floor_region"] or "no_early_floor"].append(k)
    medians = {}
    for name, keys in groups.items():
        medians[name] = dict(
            n=len(keys),
            target_dx_mm=median(float(targets[k]["target_dx"]) for k in keys),
            off_vx_mm_s=median(float(onset[k]["edge_off_vx"]) for k in keys),
            impact_margin_mm=median(float(onset[k]["edge_impact_mx"]) for k in keys),
        )
    all_start = onsets + rows(c, "others")
    active = [r for r in rows(c, "targets") if r["bind_ms"]]
    check(len(finish) == len(all_start) == 752, "C sources")
    check(all(r["bind_ms"] == "10" and r["rx_knots"] == "51" for r in active), "reference")
    return dict(
        ticket_count=len(host),
        utc_minus_monotonic_less_than_minus_1s=sum(
            float(h["drift_s"]) < -1 for h in host if h["drift_s"] != "NA"
        ),
        D_wire_count=sum(int(r["sync_n_wire_sends"]) for r in host if r["stage"] == "D"),
        A_votes=exposure,
        R44_V_n=len(r44),
        R44_V_no_last_open=no_open,
        R44_V_no_open_counts=Counter(v["state"] for v in no_open.values()),
        R45_M_V_final_repeat_truncated=Counter(e["n_completed_down"] for e in m_late),
        R44_V_first_B_relift_ge_37s_posthoc=dict(
            n=len(late), at42=sum(int(r["at42"]) for r in late), J=sum(int(r["J"]) for r in late)
        ),
        C_entries=len(active),
        clipped_x=sum(float(r["clip_x"]) != 0 for r in active),
        floor_region=Counter(r["edge_floor_region"] for r in all_start if r["edge_floor_region"]),
        SL_V_entries=len(sl),
        SL_V_soft=len(picks),
        SL_V_soft_even=sum(int(v["relative"]) % 2 == 0 for v in picks),
        R44_V_s1_soft_same_anchor=medians,
        draft_only_no_launch=candidates,
    )


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1]), Path(sys.argv[2])), indent=2, sort_keys=True))
