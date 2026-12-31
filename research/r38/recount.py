"""Offline R38 closeout. Requires only CPython 3.12 and the small published files."""

import json
import math
import sys
from collections import Counter
from pathlib import Path

from research.r37.records import ROOT, check, csvfile, data, digest, rows, save, sha
from research.r37.witness import compute

BASE = ROOT / "reports/r38"
TABLE = ROOT / "docs/plans/r38/blocks.csv"
GROUPS = ("38A1", "38A2", "38R1", "38R2", "38B1", "38B2", "38X", "38V")
DONE = GROUPS[:3]
KEYS = """run_id execution checked_sha sealed_utc dispatched_utc status cost_s abort_reason
terminal_phase decision_count writes withdrawals accepted busy grasp lift carry carried_with_walk
b_regrasp b_relift closes opens releases recoveries base_repositions recontacts last_chain
last_open_ms last_detach_ms first_window_ms observed full_window old_at42 extra_hold_steps safe
violation safety_stop floor_drop collision max_xy_mm final_xy_mm bad_position bad_chain bad_pad
bad_support bad_speed at42 measured_exit42 delivered_exit42 exit_confirmed_ms retract_min_wrist_mm
tail_min_wrist_mm tail_min_tcp_object_mm tail_min_rise_mm claim_ms credible_claim false_claim
full_acceptance caller_received signed_success false_public unauthorized unresolved
logical_s path_m tcp_path_m visible_fork fork_tick sustained disposition effect_tick real_effect_ms""".split()


def csv_value(v):
    return "NA" if v is None else str(int(v)) if type(v) is bool else str(v)


def adjudicate(line, meta, attempts, commands):
    """Check interval witness against ledger, including the final actual grasp."""
    check(
        meta["run_id"] == line["run_id"]
        and meta["arm"] == line["arm"]
        and meta["block_id"] == line["block_id"]
        and meta["order"] == int(line["order"]),
        "wrong packet",
    )
    check(
        sum(x["state"] == "sent" for x in commands) == int(line["writes"])
        and sum(x["state"] == "withdrawn" for x in commands) == int(line["withdrawals"]),
        "write count",
    )
    p = meta["packet"]
    if p is None:
        check(
            line["finished"] == "0"
            and line["status"] == "stopped"
            and line["at42"] == "NA"
            and all(x["rx_tick"] == "NA" for x in commands)
            and not attempts,
            "invented receipt",
        )
        return
    check(line["finished"] == "1" and digest(p) == line["packet_hash"], "packet digest")
    check(sum(x["accepted"] == "1" for x in commands) == int(line["accepted"]), "accepted")
    clock = None if line["claim_tick"] == "NA" else int(line["claim_tick"])
    outcome, episodes = compute(p, line["template"], clock)
    for k, v in outcome.items():
        check(line[k] == csv_value(v), "mismatched independent " + k)
    for a, b in zip(attempts, episodes, strict=True):
        for k, m in (
            ("close", "close_ms"),
            ("dual", "dual_ms"),
            ("lift", "lift_ms"),
            ("last", "last_lift_ms"),
            ("open", "open_ms"),
            ("detach", "detach_ms"),
        ):
            check(a[m] == csv_value(None if b[k] is None else 2 * b[k]), m)
        check(
            a["valid_release"] == csv_value(b["valid"]) and a["passive_rises"] == str(b["passive"]),
            "episode",
        )
    check(
        line["signed_success"]
        == csv_value(line["full_acceptance"] == line["caller_received"] == "1"),
        "caller",
    )


def audited():
    mapped = {}
    for g in DONE:
        d = BASE / "groups" / g
        doc = data(d / "stage.json")
        check(doc["stage"] == g and doc["assigned"] == 8 and doc["ticket"]["stage"] == g, "stage")
        for f, h in doc["index"].items():
            check(sha(d / f) == h, "modified evidence " + g + "/" + f)
        ledger = rows(d / "ledger.csv")
        attempts = rows(d / "attempts.csv")
        commands = rows(d / "commands.csv")
        packets = [json.loads(s) for s in (d / "physical.jsonl").read_text().splitlines()]
        check(len(ledger) == doc["collected"], "ledger size")
        for i, (r, m) in enumerate(zip(ledger, packets, strict=True), start=1):
            check(
                g == r["stage"] and r["execution"] == doc["ticket"]["E"] and r["order"] == str(i),
                "execution identity",
            )
            rid = r["run_id"]
            adjudicate(
                r,
                m,
                [x for x in attempts if x["run_id"] == rid],
                [x for x in commands if x["run_id"] == rid],
            )
            mapped[g, i] = r
    return mapped


def allocation():
    check(sha(TABLE) == "837311ea43b9115d2bd9e0b67609065adf661faf1e572f50220beb8dd69c22b2", "input")
    plan = rows(TABLE)
    executed = audited()
    counters = Counter()
    check(data(BASE / "PICK.json")["selected"] is None, "unexpected substitution")
    stop = data(BASE / "NR03_STOP.json")["stop_record"]
    check(stop["stage"] == "38R1" and stop["started"] == 6, "unexpected interruption")
    for n, b in enumerate(plan):
        g = GROUPS[min(n // 4, 7)]
        block = b["block_id"]
        for j in range(1, int(b["n_arms"]) + 1):
            slot = b["arm_" + str(j)]
            counters[g] += 1
            i = counters[g]
            r = executed.get((g, i), {})
            keys = dict(
                stage=g,
                order=i,
                block_id=block,
                position=j,
                template=b["template"],
                stratum=b["vision"],
                arm=slot,
                delay_ms=int(b["xr_added_ms"]),
                phase=int(b["phase"]),
                shift=int(b["shift"]),
                vision_seed=int(b["vision_seed"]),
            )
            if r:
                check(
                    all(str(x) == r[k] for k, x in keys.items())
                    and int(r["origin_step"]) == (2300 + keys["shift"]) * 5 // 2
                    and r["scheduler"] == "R1"
                    and r["skills"] == "G1",
                    "table drift",
                )
            cause = "not_eligible" if g == "38X" else "no_pick_STOP" if g == "38V" else "STOP"
            item = dict(
                keys,
                assigned=g in DONE,
                started=bool(r),
                finished=r.get("finished") == "1",
                disposition_stage=r.get("status", cause),
            )
            item.update({k: r.get(k, "NA") for k in KEYS})
            yield item
    check(sum(counters.values()) == 112 and len(executed) == 22, "allocation")


def pair_status(a, b):
    if not (a["started"] and b["started"]):
        return "not_started"
    x, y = a["at42"], b["at42"]
    if "NA" in (x, y):
        return "unknown"
    if x == y:
        return "both_yes" if x == "1" else "both_no"
    return "win" if x == "1" else "loss"


def blocks(ledger):
    for raw in rows(TABLE):
        group = [x for x in ledger if x["block_id"] == raw["block_id"]]
        control = next(x for x in group if x["arm"] == "C2")
        candidate = next(x for x in group if x["arm"] != "C2")
        tag = pair_status(candidate, control)
        line = {
            k: control[k]
            for k in ("stage", "block_id", "template", "delay_ms", "stratum", "assigned")
        }
        line.update(
            order="/".join(x["arm"] for x in group),
            slots=len(group),
            started=sum(x["started"] for x in group),
            finished=sum(x["finished"] for x in group),
            candidate=candidate["arm"] if len(group) == 2 else "not_run_4_arms",
            physical=tag,
            win_with_exit=tag == "win" and candidate["delivered_exit42"] == "1",
            gain_from_unknown=candidate["at42"] == "1" and control["at42"] == "NA",
            case=candidate["disposition"]
            if candidate["started"]
            else candidate["disposition_stage"],
        )
        for side, row in (("c", candidate), ("r", control)):
            for k in (
                "at42",
                "delivered_exit42",
                "credible_claim",
                "full_acceptance",
                "signed_success",
                "logical_s",
                "path_m",
                "recoveries",
            ):
                line[side + "_" + k] = row[k]
        yield line


def paired(t):
    """Counts give both the confirmed difference and sharp missing-outcome bounds."""
    n = len(t)
    counts = Counter(x["physical"] for x in t)
    w, losses = counts["win"], counts["loss"]
    known = w + losses + counts["both_yes"] + counts["both_no"]
    c, r = (Counter(x[k] for x in t) for k in ("c_at42", "r_at42"))
    d = c["1"] - r["1"]
    discord = w + losses
    p = (
        min(1.0, 2 * sum(math.comb(discord, j) for j in range(min(w, losses) + 1)) / 2**discord)
        if discord
        else None
    )
    return dict(
        n=n,
        known=known,
        **{k: counts[k] for k in ("win", "both_yes", "both_no", "loss", "unknown", "not_started")},
        win_with_exit=sum(x["win_with_exit"] for x in t),
        verified_from_unknown=sum(x["gain_from_unknown"] for x in t),
        candidate_confirmed=c["1"],
        reference_confirmed=r["1"],
        candidate_na=c["NA"],
        reference_na=r["NA"],
        confirmed_pp=round(100 * d / n, 5),
        minimum_pp=round(100 * (d - r["NA"]) / n, 5),
        maximum_pp=round(100 * (d + c["NA"]) / n, 5),
        known_mcnemar=p,
    )


def costs(g, t):
    """Incomplete tasks have no imputed total time, path, acceptance, or recovery count."""
    known = [x for x in t if x["finished"]]
    success = sum(x["at42"] == "1" for x in known)
    seen = sum(x["started"] for x in t)
    item = dict(
        stage=g,
        arm=t[0]["arm"],
        assigned=len(t),
        started=seen,
        finished=len(known),
        not_started=len(t) - seen,
        unknown_started=sum(x["started"] and x["at42"] == "NA" for x in t),
        known_failed=sum(x["at42"] == "0" for x in t),
    )
    for k in (
        "grasp",
        "lift",
        "carry",
        "carried_with_walk",
        "b_regrasp",
        "b_relift",
        "at42",
        "delivered_exit42",
        "credible_claim",
        "full_acceptance",
        "caller_received",
        "signed_success",
        "false_claim",
        "false_public",
        "safety_stop",
        "violation",
        "floor_drop",
        "collision",
        "unauthorized",
        "unresolved",
    ):
        item[k] = sum(x[k] == "1" for x in known)
    for k in ("recoveries", "recontacts", "base_repositions", "logical_s", "path_m", "tcp_path_m"):
        total = math.fsum(float(x[k]) for x in known)
        item["total_" + k] = round(total, 6)
        item["complete_" + k + "_per_delivery"] = round(total / success, 6) if success else None
    item["wall_s_all_started"] = round(math.fsum(float(x["cost_s"]) for x in t if x["started"]), 6)
    return item


def tally(ledger, table):
    scope = []
    arms = []
    for g in DONE:
        t = [x for x in table if x["stage"] == g]
        for label, selected in (
            ("assigned", t),
            ("started", [x for x in t if x["started"] == x["slots"]]),
            ("both_known", [x for x in t if x["physical"] not in ("unknown", "not_started")]),
        ):
            if selected:
                scope.append(
                    dict(stage=g, candidate=t[0]["candidate"], population=label, **paired(selected))
                )
        cells = [r for r in ledger if r["stage"] == g]
        arms.extend(
            costs(g, [x for x in cells if x["arm"] == arm])
            for arm in sorted({v["arm"] for v in cells})
        )
    return scope, arms


def summarize():
    led = list(allocation())
    table = list(blocks(led))
    check(len(table) == 52 and len({r["block_id"] for r in table}) == 52, "table")
    for g in DONE:
        started = [x for x in table if x["stage"] == g and x["started"]]
        for a, b in zip(started, rows(BASE / "groups" / g / "pairs.csv"), strict=True):
            for k in ("block_id", "candidate", "physical", "c_at42", "r_at42"):
                check(a[k] == b[k], "pair mismatch " + k)
    t = [x for x in led if x["started"]]
    scope, arms = tally(led, table)
    stat = dict(
        planned=len(led),
        assigned=sum(x["assigned"] for x in led),
        started=len(t),
        finished=sum(x["finished"] for x in t),
        not_started=len(led) - len(t),
        prior_cut=dict(Counter(x["old_at42"] for x in t)),
        at42=dict(Counter(x["at42"] for x in t)),
        signed=dict(Counter(x["signed_success"] for x in t)),
        exits=dict(Counter(x["delivered_exit42"] for x in t)),
        pairs=dict(Counter(x["physical"] for x in table)),
        selected=None,
        stopped="NR03/REC",
    )
    return dict(ledger=led, blocks=table, paired=scope, arms=arms), stat


def main(dest=None):
    items, stat = summarize()
    if dest is not None:
        folder = Path(dest)
        for k, v in items.items():
            csvfile(folder / (k + ".csv"), v)
        save(folder / "recount.json", stat)
    else:
        check(data(BASE / "recount.json") == stat, "published count")
        for k, v in items.items():
            for raw, computed in zip(rows(BASE / (k + ".csv")), v, strict=True):
                check(raw == {n: csv_value(x) for n, x in computed.items()}, k + " export")
    print(json.dumps(stat, sort_keys=True))


if __name__ == "__main__":
    main(*sys.argv[1:])
