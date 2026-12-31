"""Standard library, public interval and tally checks. No sessions or simulator."""

import json
import math
from collections import Counter
from statistics import median

from research.r37.records import ROOT, check, data, digest, rows, sha
from research.r37.witness import compute

REPORT = ROOT / "reports/r39"
PHYS = REPORT / "physical"
MON = REPORT / "monitor"
HIST = REPORT / "history"


def text(value):
    return "NA" if value is None else str(int(value)) if type(value) is bool else str(value)


def mcnemar(w, losses):
    n = w + losses
    if not n:
        return None
    return min(1, 2 * sum(math.comb(n, x) for x in range(min(w, losses) + 1)) / 2**n)


def signed_range(x, y):
    """One candidate minus one control. Include one-sided incomplete pairs."""
    return int(x == "1") - int(y != "0"), int(x != "0") - int(y == "1")


def describe(tab, col):
    seq = [int(x[col]) for x in tab if x[col] != "NA"]
    return dict(observed=len(seq), minimum=min(seq), median=median(seq), maximum=max(seq))


def primary(line, entry, attempts, cmd):
    rid = line["run_id"]
    check(
        entry["run_id"] == rid
        and all(entry[k] == line[k] for k in ("stage", "arm", "block_id"))
        and entry["order"] == int(line["order"])
        and all(x["run_id"] == rid for x in attempts + cmd),
        "cross-task linkage",
    )
    packed = entry["packet"]
    check(digest(packed) == line["packet_hash"], "physical packet hash")
    t = line["claim_tick"]
    facts, runs = compute(packed, line["template"], None if t == "NA" else int(t))
    for k, v in facts.items():
        check(line[k] == text(v), "physical predicate " + k)
    for a, b in zip(attempts, runs, strict=True):
        for k, j in (
            ("close_ms", "close"),
            ("dual_ms", "dual"),
            ("lift_ms", "lift"),
            ("last_lift_ms", "last"),
            ("open_ms", "open"),
            ("detach_ms", "detach"),
        ):
            check(a[k] == text(None if b[j] is None else 2 * b[j]), "attempt " + k)
        check(
            int(a["passive_rises"]) == b["passive"] and a["valid_release"] == text(b["valid"]),
            "recontact",
        )
    for q in cmd:
        check(int(q["propose"]) <= int(q["check"]) and int(q["propose"]) < 4200, "proposal time")
        if q["state"] == "sent":
            check(
                q["r1"] == "allow"
                and int(q["sent_tick"]) <= int(q["rx_tick"])
                and q["accepted"] == "1",
                "receiver evidence",
            )
        else:
            check(
                q["state"] == "withdrawn"
                and q["accepted"] == "0"
                and all(q[k] == "NA" for k in ("rx_tick", "drive_ms", "proxy_ms", "sent_tick")),
                "phantom action",
            )
    for s, k in (("sent", "writes"), ("withdrawn", "withdrawals")):
        check(sum(x["state"] == s for x in cmd) == int(line[k]), "proposal counts")
    check(int(line["accepted"]) == sum(x["accepted"] == "1" for x in cmd), "acceptance")
    check(len(set(c["cid"] for c in cmd)) == len(cmd), "CID reuse")
    check(
        (line["public_status"] == "verified") == (line["full_acceptance"] == "1")
        and (line["signed_success"] == "1")
        == (line["full_acceptance"] == "1" and line["caller_received"] == "1"),
        "settlement",
    )
    if line["signed_success"] == "1":
        check(
            facts["at42"] and facts["credible_claim"] and line["chain_clean"] == "1",
            "unearned success",
        )
    check(float(line["physical_end_s"]) == (packed["n"] + packed["drain"]) / 500, "archived span")


def totals(tab):
    wins = sum(x["at42"] == "1" for x in tab)
    result = {
        field: sum(x[field] == "1" for x in tab)
        for field in (
            "assigned",
            "started",
            "finished",
            "stance_trigger",
            "grasp",
            "lift",
            "carried_with_walk",
            "at42",
            "retract_phase_exit",
            "measured_exit42",
            "delivered_exit42",
            "credible_claim",
            "full_acceptance",
            "signed_success",
            "caller_received",
            "false_claim",
            "false_public",
            "safety_stop",
            "collision",
            "floor_drop",
            "unauthorized",
            "unresolved",
        )
    }
    started = [x for x in tab if x["started"] == "1"]
    result.update(
        planned=len(tab),
        disabled=len(tab) - len(started),
        unknown_started=sum(x["at42"] == "NA" for x in started),
        floor_unobserved=sum(x["floor_drop"] == "NA" for x in started),
        delivered_unsigned=sum(x["at42"] == "1" and x["signed_success"] != "1" for x in started),
    )
    for k in (
        "writes",
        "withdrawals",
        "accepted",
        "busy",
        "first_drive_count",
        "proxy_count",
        "recoveries",
        "b_regrasp",
        "b_relift",
        "recontacts",
        "prefix_equal",
    ):
        result[k] = sum(int(x[k]) for x in started)
    for k in ("logical_s", "physical_end_s", "wall_ms", "cost_s", "path_m", "tcp_path_m"):
        cost = math.fsum(float(x[k]) for x in started)
        result[k] = cost
        result[k + "_per_delivery"] = cost / wins if wins else None
    return result


def recount():
    book = rows(PHYS / "ledger.csv")
    pairs = rows(PHYS / "paired.csv")
    params = ROOT / "docs/plans/r39"
    plan = rows(params / "blocks.csv")
    grant = data(params / "CONDITIONAL.json")
    archive = data(PHYS / "archive.json")
    check(
        all(sha(ROOT / a["path"]) == a["sha256"] for a in grant["inputs"])
        and sha(params / "CONDITIONAL.json") == archive["ticket"]["grant"],
        "plan",
    )
    check(len(book) == len({x["run_id"] for x in book}) == 108 and len(pairs) == 46, "denominator")
    seen = 0
    for g, p in zip(plan, pairs, strict=True):
        check(g["block_id"] == p["block_id"] and g["physical_authorized"] == "0", "base table")
        arms = []
        for i in range(1, int(g["n_arms"]) + 1):
            x = book[seen]
            check(
                int(x["global_order"]) == seen + 1
                and x["block_id"] == g["block_id"]
                and x["arm"] == g[f"arm_{i}"]
                and x["template"] == g["template"]
                and x["delay_ms"] == g["xr_added_ms"]
                and x["started"] == text(seen < 5)
                and x["assigned"] == text(seen < 12)
                and x["stage"][2:4] == g["stage"],
                "slot",
            )
            if seen >= 5:
                check(
                    x["at42"] == "NA" and x["status"] == "not_started" and x["execution"] == "NA",
                    "non-run imputation",
                )
            arms.append(x)
            seen += 1
        if g["stage"] != "G0":
            check(p["result"] == "not_admitted", "false comparison")
            continue
        cand, ctrl = (next(x for x in arms if x["arm"] == a) for a in ("S30", "S0"))
        a, b = cand["at42"], ctrl["at42"]
        check(
            (p["candidate"], p["control"]) == (a, b)
            and (int(p["low"]), int(p["high"])) == signed_range(a, b),
            "pair bound",
        )
        tag = (
            "not_started"
            if "0" in {cand["started"], ctrl["started"]}
            else {
                ("1", "0"): "rescue",
                ("0", "1"): "regression",
                ("0", "0"): "both_failure",
                ("1", "1"): "both_success",
            }.get((a, b), "unknown")
        )
        check(tag == p["result"], "pair tag")
    cmd = rows(PHYS / "commands.csv")
    attempts = rows(PHYS / "attempts.csv")
    for line, entry, cross in zip(
        book[:5], data(PHYS / "intervals.json"), data(PHYS / "prefixes.json"), strict=True
    ):
        check(
            cross["run_id"] == line["run_id"]
            and cross["cross"]["divergence"] is None
            and cross["cross"]["decisions"] == int(line["prefix_equal"]),
            "stance",
        )
        primary(
            line,
            entry,
            [a for a in attempts if a["run_id"] == line["run_id"]],
            [c for c in cmd if c["run_id"] == line["run_id"]],
        )
    counts = Counter(p["result"] for p in pairs[:6])
    check(
        len(cmd) == sum(int(x["writes"]) + int(x["withdrawals"]) for x in book[:5]),
        "orphan commands",
    )
    incident = data(REPORT / "alarm/incident.json")
    check(
        incident["run_id"] == book[4]["run_id"]
        and incident["alarm"] - incident["origin"] == int(book[4]["observed"])
        and book[4]["at42"] == "0"
        and book[4]["full_window"] == "0"
        and book[4]["safety_stop"] == "1",
        "known safety loss",
    )
    return dict(
        total=totals(book),
        stance={a: totals([x for x in book if x["arm"] == a]) for a in ("S30", "S0")},
        G0={
            v: counts[v]
            for v in (
                "rescue",
                "regression",
                "both_success",
                "both_failure",
                "unknown",
                "not_started",
            )
        },
        mcnemar_g0=mcnemar(counts["rescue"], counts["regression"]),
        G0_bounds_count=[sum(int(x[k]) for x in pairs[:6]) for k in ("low", "high")],
        P11_minus_P01=None,
        holdout="not admitted: G0 native table_collision",
    )


def validate_vote(w, row):
    t = w["tick"]
    u = w["vote"]["views"]
    check(
        len(u) <= 5
        and len({x["source"] for x in u}) == len(u)
        and all(t - 9 <= x["tick"] <= t and x["source"] == x["tick"] - 3 for x in u)
        and all(x["tick"] < y["tick"] for x, y in zip(u, u[1:], strict=False)),
        "camera chronology",
    )
    errors = [x["error"] for x in u]
    speeds = [x["speed"] for x in u]
    trend = (
        len(u) == 5
        and all(x["table"] and x["free"] for x in u)
        and min(errors[-2:]) > 15
        and median(errors) > 18
        and speeds[-1] < 15
        and median(speeds) < 15
    )
    current = bool(u and u[-1]["tick"] == t)
    check(
        row["trend"] == text(trend)
        and row["current"] == text(current)
        and w["vote"]["trend"] == trend
        and w["vote"]["fresh"] == current,
        "freshness vote",
    )
    a = w["clearance"]
    geo = bool(
        a["continuous"]
        and a["free"]
        and a["min_rise_mm"] >= 40
        and a["wrist_mm"] >= 20
        and len(set(a["sources"])) >= 2
        and a["min_distance_mm"] >= 80
    )
    check(row["geo"] == text(geo) and a["clear"] == geo, "retreat geometry")
    dt = 4200 - t
    f = w["fields"]
    base = abs(f["dy_mm"]) > 165 or not 360 <= f["dx_mm"] <= 460
    need = 1550 if base else 1080
    ordinary = dt >= need
    exception = not w["reviewed"] and w["dual"] and (1300 if base else 950) <= dt < need
    check(
        need == int(row["need"])
        and f["left"] == dt == int(row["left"])
        and ordinary == f["ordinary"]
        and exception == w["exception"]
        and f["match"] == ((f["route"] == "BASE") == base),
        "time band",
    )
    for name, test in w_checks(row):
        q = (
            name[1] == "1"
            and trend
            and geo
            and w["ready"]
            and f["match"]
            and (ordinary or name[2] == "1" and exception)
        )
        tag = "HANDOFF" if q and current else "WAIT" if q and w["held"] else "SERIAL"
        check(tag == test and int(row["t"]) == t, "opportunity")
    if row["P11"] in ("HANDOFF", "WAIT"):
        check(
            w["actual_packet"] == [0] * 12
            and w["base_packet"][0] == 1
            and w["base_packet"][5] > 0
            and w["base_packet"][1] == w["cid_before"] + 1,
            "no command at fork",
        )
    else:
        check(w["actual_packet"] == w["base_packet"], "unexpected proposal")
    check(
        w["result"] == row["P11"]
        and row["opportunity_ms"] == str(t * 10)
        and int(row["lead_to_serial_ms"]) == (int(row["serial_tick"]) - t) * 10,
        "time index",
    )


def w_checks(row):
    return [(name, row[name]) for name in ("P00", "P01", "P10", "P11")]


def monitor():
    z = rows(MON / "opportunities.csv")
    tags = data(MON / "cuts.json")
    check(len(z) == len({x["run_id"] for x in z}) == 28, "prefix population")
    times = iter(rows(MON / "timing.csv"))
    for row, item in zip(z, tags, strict=True):
        check(
            row["run_id"] == item["run_id"]
            and item["alternate_at42"] is None
            and row["alternate_delivery"] == "NA",
            "counterfactual label",
        )
        for a, label in w_checks(row):
            record = item["checks"][a]
            check(label == text(record["decision"]), "prefix alignment")
            if label in ("WAIT", "HANDOFF"):
                check(record["divergence"] == record["last"] == int(row["t"]), "crossed fork")
        if item["overlap"] is None:
            check(row["t"] == "NA" and row["eligible_cut"] == "0", "missing opportunity")
            continue
        validate_vote(item["overlap"], row)
        t = next(times)
        check(
            t["run_id"] == row["run_id"]
            and t["at42"] == row["physical"]
            and t["offer_ms"] == row["opportunity_ms"]
            and t["serial_ms"] == str(int(row["serial_tick"]) * 10),
            "mechanism timing",
        )
    check(next(times, None) is None, "orphan timing")
    obs = [x for x in z if x["t"] != "NA"]
    hand = [x for x in z if x["P11"] == "HANDOFF"]
    e = data(MON / "edges.json")
    (late,) = data(MON / "late_proposal.json")
    veto = e["withdrawn"]
    check(
        late["initial"]["t"] == veto["commands"][1]["tick"]
        and late["later"]["t"] == veto["first_idle"]
        and veto["commands"][1]["rx"] is None
        and veto["alternate_at42"] is None,
        "withdrawal",
    )
    for key in ("held_G0", "held_NR02"):
        b = e[key]
        check(
            b["dual_unreleased"] == b["unsupported"] == b["within_15"] == 100
            and b["drain_steps"] == b["drain_held"]
            and b["next_open"] is None,
            "deadline hold",
        )
    probe = next(x["prior_to_write"] for x in tags if x["block"] == "NR02")
    rec = e["NR02_REC_prefix"]["prewrite_probe"]
    original = e["held_NR02"]
    for p in (probe, rec):
        check(
            p["lead_ms"] > 0
            and p["next"]["tick"] == 3133
            and p["window"]["source"] == 3130
            and p["next"]["cid"] is None
            and p["next"]["reason"] == "R39_EARLY_ARM_REC",
            "NR02",
        )
    lead = (original["actual_recovery"] - rec["next"]["tick"]) * 10
    return dict(
        histories=len(z),
        offered=len(obs),
        active=sum(x["active"] != "NA" for x in obs),
        by_arm={k: dict(Counter(x[k] for x in z)) for k, _ in w_checks(z[0])},
        trend=sum(x["trend"] == "1" for x in obs),
        trend_but_short=sum(
            x["trend"] == "1" and x["geo"] == "0" and float(x["near"]) < 80 for x in obs
        ),
        trend_and_clear=sum(x["trend"] == x["geo"] == "1" for x in obs),
        handoff_ordinary=sum(x["exception"] == "0" for x in hand),
        handoff_REC=sum(x["exception"] == "1" for x in hand),
        handoff_off200_exit50=sum(x["off_200ms"] == x["true_exit_50ms"] == "1" for x in hand),
        handoff_original_physical=dict(Counter(x["physical"] for x in hand)),
        handoff_original_exit=sum(x["original_exit"] == "1" for x in hand),
        handoff_lead_ms=describe(hand, "lead_to_serial_ms"),
        nr02=dict(
            opportunity_lead_ms=lead,
            remaining_after_busy_if_full_shift_ms=lead + 42000 - 10 * original["first_nonbusy"],
        ),
        alternate_outcomes_observed=0,
    )


def pickup():
    records = rows(HIST / "pickup.csv")
    proposals = rows(HIST / "proposals.csv")
    groups = {}
    for p in proposals:
        groups.setdefault(p["run_id"], []).append(p)
    entered = [e for e in records if e["entered"] == "1"]
    check(
        len(records) == len({x["run_id"] for x in records}) == 98
        and set(groups) == {x["run_id"] for x in entered},
        "cohort mismatch",
    )
    for rec in entered:
        past, chain, used = {}, [], set()
        cmds = groups[rec["run_id"]]
        check(len(cmds) == int(rec["proposals"]), "pickup count")
        for q in cmds:
            k = q["active"]
            fresh = k not in used and k in past and past[k]["epoch"] == q["epoch"]
            if fresh:
                if chain and chain[-1]["epoch"] != q["epoch"]:
                    chain = []
                chain.append(past[k])
                used.add(k)
            triple = chain[-2:] + [q]
            two = (
                fresh
                and len(triple) == 3
                and all(float(v["dz_mm"]) < 0 for v in triple)
                and all(
                    float(a["z_mm"]) - float(b["z_mm"]) <= 2
                    for a, b in zip(triple, triple[1:], strict=False)
                )
            )
            fifth = fresh and len(chain) >= 4 and float(q["dz_mm"]) < 0
            check(
                q["two"] == text(two) and q["fifth"] == text(fifth) and q["cid"] not in past,
                "descent",
            )
            past[q["cid"]] = q
        for field, label in [("two", "low2_ms"), ("fifth", "fifth_ms")]:
            t = next((10 * int(x["tick"]) for x in cmds if x[field] == "1"), None)
            check(text(t) == rec[label], "approach trigger")
    hits = [x for x in entered if x["low2_ms"] != "NA"]
    return dict(
        histories=len(records),
        by_group=dict(Counter(x["group"] for x in records)),
        entered=len(entered),
        proposals=len(proposals),
        flagged_proposals=sum(x["two"] == "1" for x in proposals),
        rule_disagreements=sum(x["two"] != x["fifth"] for x in proposals),
        flagged_runs=len(hits),
        alarms=sum(x["stop"] == "1" for x in hits),
        unflagged_alarms=sum(x["stop"] == "1" and x["low2_ms"] == "NA" for x in entered),
        lifts=sum(x["first_lift_ms"] != "NA" for x in hits),
        original_endpoint=dict(Counter(x["old_endpoint"] for x in hits)),
    )


def pulse():
    tab = rows(HIST / "F3.csv")
    samples = rows(HIST / "F3_load.csv")
    counts = {}
    for x in tab:
        if x["status"] != "complete":
            check(x["passive_touch_ms"] == "NA", "unobserved pulse")
            continue
        check(
            int(x["off_ms"]) - int(x["applied_ms"]) == 120
            and int(x["applied_ms"]) - int(x["first_open_ms"]) == 920
            and math.isclose(float(x["external_y_Ns"]), 0.1488),
            "different perturbation",
        )
        n = int(x["passive_touch_ms"])
        if x["group"] == "39G0":
            orig = [r for r in samples if r["order"] == x["order"]]
            check(
                [int(r["ms"]) for r in orig] == list(range(0, 120, 2))
                and n == 2 * sum(r["aligned_pad"] != "0" for r in orig)
                and all(
                    a["aligned_pad"] == b["original_pad"]
                    for a, b in zip(orig, orig[1:], strict=False)
                ),
                "passive contact timing",
            )
        k = "2-10" if 2 <= n <= 10 else "36-48" if 36 <= n <= 48 else "other"
        counts.setdefault(k, Counter())[x["at42"]] += 1
    return dict(
        population=len(tab),
        complete=sum(x["status"] == "complete" for x in tab),
        endpoints_by_observed_pad_dwell_ms={k: dict(v) for k, v in counts.items()},
    )


def history(slack):
    tt = rows(HIST / "recovery_time.csv")
    arm = [x for x in tt if x["initial"] == "arm_only"]
    check(
        len({x["run_id"] for x in tt}) == len(tt)
        and all(x["scheduler"] == "R1" and x["policy"] == "H1" and x["number"] == "1" for x in tt),
        "H1/R1 cohort",
    )
    for x in tt:
        for col in ("exit_ms", "stable_ms", "open_ms"):
            if x[col] != "NA":
                check(int(x[col]) - int(x["last_free_ms"]) == int(x["free_to_" + col]), "suffix")

    def observed(key, deadline):
        return sum(x[key] != "NA" and int(x[key]) <= deadline for x in arm)

    return dict(
        routes=dict(Counter(x["initial"] for x in tt)),
        arm_SL=sum(x["template"] == "SL" for x in arm),
        witnessed={
            str(dt): dict(
                stable=observed("stable_ms", dt),
                stable_and_exit=observed("complete_200_and_exit_ms", dt),
                claim=observed("claim_ms", dt),
                censored_before=sum(int(x["opportunity_ms"]) < dt for x in arm),
            )
            for dt in (9800, 10670, 10800)
        },
        arm={
            k: describe(arm, k)
            for k in (
                "stable_ms",
                "complete_200_and_exit_ms",
                "free_to_stable_ms",
                "free_to_exit_ms",
                "claim_ms",
            )
        },
        witnessed_within_suffix=dict(
            budget_ms=slack,
            stable=observed("free_to_stable_ms", slack),
            exit=observed("free_to_exit_ms", slack),
        ),
    )


def summary():
    m = monitor()
    return dict(
        physical=recount(),
        overlap=m,
        approach=pickup(),
        F3=pulse(),
        recovery=history(m["nr02"]["remaining_after_busy_if_full_shift_ms"]),
    )


if __name__ == "__main__":
    import sys

    from research.r37.records import save

    result = summary()
    if len(sys.argv) == 2:
        save(sys.argv[1], result)
    else:
        check(result == data(REPORT / "recount.json"), "different public aggregates")
    print(
        json.dumps(
            dict(G0=result["physical"]["G0"], P11_minus_P01=None, SHA256=digest(result)),
            sort_keys=True,
        )
    )
