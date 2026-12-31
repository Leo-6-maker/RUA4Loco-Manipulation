"""Decompose measured time before writing and the loss of stable stance at A."""

import math
import sys
from pathlib import Path
from statistics import median

from research.r35b.b13_evidence import restore
from research.r35b.b13_gates import verify_gates
from research.r36b.runtime import fingerprint
from research.r37.records import check, csvfile, data, rows, sha
from rua.harness.mobile import standing

from .design import REPORT, matrix, target
from .recount import DONE


def times(record, s):
    """One monotone clock. Time before permit includes the commit, packing and CV."""
    vi = verify_gates(s)
    check(fingerprint(vi) == record["gate_sha256"], "unchanged gate evidence")
    led = {x["request"]: x for x in record["ledger"]}
    for t, arrival, decision, phase, packet in s.decisions:
        if not packet[0]:
            continue
        cid = int(packet[1])
        log = led[cid]
        v = s.checks[cid]
        pending, permit = log["pending_ns"], v["permit_ns"]
        wait, end = v["wait_start_ns"], v["wait_end_ns"]
        gate, terminal = v["gate_ns"], log["terminal_ns"]
        latest = v["latest_tick"]
        check(
            t == log["tick"] == v["proposal_tick"]
            and log["state"] == v["state"]
            and arrival <= decision <= pending <= permit <= wait <= end <= gate <= terminal,
            "clock",
        )
        packet_ns = s.rows[t][0][3]
        sent = s.sent.get(cid)
        yield dict(
            cid=cid,
            op=log["op"],
            phase=phase,
            state=log["state"],
            reason=v["reason"],
            proposal_tick=t,
            check_tick=latest,
            advance=latest - t,
            publish_to_decision_ms=(decision - packet_ns) / 1e6,
            select_to_pending_ms=(pending - arrival) / 1e6,
            pending_to_permit_ms=(permit - pending) / 1e6,
            permit_to_wait_ms=(wait - permit) / 1e6,
            wait_ms=(end - wait) / 1e6,
            wait_to_gate_ms=(gate - end) / 1e6,
            send_ms=(sent["send_ns"] - arrival) / 1e6 if sent else None,
            gate_to_terminal_ms=(terminal - gate) / 1e6,
            refreshed_capture_age_ms=v["sensor_age_ms"],
            latest_wall_age_ms=v["latest_wall_age_ms"],
        )


def per_cell(r, s, values):
    first = values[0]
    grip = next(x for x in values if x["op"] == "grip" and x["phase"] == "OPEN_GRIP")
    prepare = next(t for t, p in r["policy"]["trace"] if p == "PRE_GRASP")
    reaches = [x for x in values if x["op"] == "submit" and x["phase"] == "PRE_GRASP"]
    proposal = reaches[0]["proposal_tick"] if reaches else s.observed[-1][0]
    check(
        proposal > prepare and (reaches or len(s.observed) == len(s.decisions) + 1),
        "first pregrasp",
    )
    at = s.rows[proposal][0]
    early = [x for x in values if x["op"] == "walk" and x["proposal_tick"] < prepare]
    peak = max(x[0][43] for x in s.rows[grip["proposal_tick"] : proposal + 1])
    pre = [x["pending_to_permit_ms"] for x in values]
    delays = [x["wait_ms"] for x in values]

    def percentile(v):
        return sorted(v)[math.ceil(0.95 * len(v)) - 1]

    return dict(
        first_op=first["op"],
        first_proposal=first["proposal_tick"],
        first_check=first["check_tick"],
        first_write_age_ms=first["send_ms"],
        first_pending_ms=first["pending_to_permit_ms"],
        first_wait_ms=first["wait_ms"],
        first_bridge_ms=first["permit_to_wait_ms"],
        attempts=len(values),
        pre_permit_p50_ms=median(pre),
        pre_permit_p95_ms=percentile(pre),
        pre_permit_max_ms=max(pre),
        pre_permit_ge100=sum(d >= 100 for d in pre),
        added_wait_p50_ms=median(delays),
        added_wait_p95_ms=percentile(delays),
        advance_max=max(x["advance"] for x in values),
        stance_withdrawals=sum(x["reason"] == "stance" for x in values),
        a_walk_commands=len(early),
        grip_tick=grip["proposal_tick"],
        grip_check=grip["check_tick"],
        grip_check_settled=s.rows[grip["check_tick"]][0][45],
        pre_grasp_enter=prepare,
        pre_grasp_first_try=proposal,
        transition_delay_ms=(proposal - prepare) * 10,
        open_to_pre_max_speed=1000 * peak,
        speed_mm_s=at[43] * 1000,
        settled=int(at[45]),
        yaw_rate=at[41],
        feet=int(at[28]),
        busy=int(at[38]),
        valid=standing(at),
        reached_writer=bool(reaches),
    )


def arrival_extrema(s, p, c, full):
    """Compare the original auxiliary labels to a sorted, independent FEED scan."""
    from .tail import audit

    delays = [a - int(r[3]) for r, a in s.rows]
    ordered = sorted(delays)
    n = len(ordered)
    middle = (ordered[n // 2] + ordered[(n - 1) // 2]) / 2
    old = None
    if full:
        legacy = data(p / "causal.json")["controls"]
        old = legacy["feed_latency_ns"]
        check(old == dict(min=delays[0], median=middle, max=delays[-1]), "old latency fields")
        actual = audit(p, phase=c["phase"], origin=c["origin_step"])
        check(
            actual["feed_latency_ns"] == dict(min=ordered[0], median=middle, max=ordered[-1]),
            "corrected extrema",
        )
        check(dict(actual, feed_latency_ns=old) == legacy, "unexpected control change")
    ages = [
        v["gate_ns"] - int(s.rows[v["latest_tick"]][0][3])
        for k, v in s.checks.items()
        if k in s.sent
    ]
    return dict(
        frames=n,
        first_ns=delays[0],
        last_ns=delays[-1],
        min_ns=ordered[0],
        median_ns=middle,
        max_ns=ordered[-1],
        max_tick=delays.index(ordered[-1]),
        original_min_wrong=old["min"] != ordered[0] if old else None,
        original_max_wrong=old["max"] != ordered[-1] if old else None,
        sent_max_publish_to_gate_ms=max(ages) / 1e6,
        selected_404_ns=delays[404] if c["block_id"] == "NR03" else None,
    )


def main(dest):
    identity = []
    arrivals = []
    selected = []
    for g in DONE:
        table = rows(REPORT / "groups" / g / "ledger.csv")
        for c, entry in zip(matrix(g), table, strict=False):
            p = target(g) / c["run_id"]
            path = target(g) / f"checked-{c['order']:03d}.json"
            check(sha(path) == entry["checked_sha"], "seal")
            for name in (
                "record.json",
                "gate_evidence.json",
                "decisions.csv",
                "feed.bin",
                "policy.bin",
            ):
                check(sha(p / name) == data(path)["files"][name], "inputs")
            r = data(p / "record.json")
            s = restore(p, r)
            vals = list(times(r, s))
            k = {name: c[name] for name in ("stage", "order", "arm", "block_id", "delay_ms")}
            full = entry["finished"] == "1"
            if full:
                check(
                    sha(p / "causal.json") == data(path)["files"]["causal.json"], "control record"
                )
            arrivals.append(dict(k, **arrival_extrema(s, p, c, full)))
            identity.append(dict(k, **per_cell(r, s, vals)))
            if c["block_id"] == "NR03":
                selected.extend(dict(k, **row) for row in vals if row["proposal_tick"] <= 404)
    csvfile(dest / "feed.csv", arrivals)
    csvfile(dest / "timing.csv", identity)
    csvfile(dest / "NR03_timing.csv", selected)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
