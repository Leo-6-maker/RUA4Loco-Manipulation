"""Post-seal only: re-execute C2 on each candidate's prefix, including XR skips.

No shadow delivery or counterfactual continuation. The independent timing
columns below use native solver and actuator arrays rather than wire clocks.
"""

import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np

from research.r35b.b13_evidence import restore
from research.r36_j1_results import measure
from research.r36b.runtime import effective
from research.r37.design import request_for
from research.r37.provider import Placement
from research.r37.records import check, csvfile, data, digest, rows, sha

from .camera import reconstruction
from .design import REPORT, matrix, target


def control(c, folder, record):
    """Use the original R37 class, not the candidate's internal base choice."""
    s = restore(folder, record)
    req = request_for(c)
    policy = Placement(req, "stall")
    _, sensor = reconstruction(c, req, record, s)
    clock = iter(zip(s.rows, s.visibility_ns, record["vision"], strict=True))
    count = 0
    t_last = None
    for p in record["proposals"]:
        t = p["tick"]
        for (raw, arrival), visible, expected in clock:
            f = sensor.push(raw, arrival, visible)
            check(f.audit() == expected, "observation")
            policy.ingest(f, effective(c, f.tick)[1])
            if f.tick == t:
                break
        check(f.tick == t and f.row, "timeline")
        if p["proposal"] is None:
            continue
        xy, v = effective(c, t)
        alt = policy.propose(
            f.row,
            goal_xy=xy,
            goal_version=v,
            vision_tick=f.source_tick,
            vision_age_ms=f.vision_age_ms,
        )
        t_last = t
        if digest(asdict(alt)) != digest(p["proposal"]):
            fork = record["shadow"][-1]
            check(
                t == fork["tick"]
                and fork["base"] != fork["actual"]
                and tuple(fork["base_packet"]) == alt.packet
                and p["packet"] == fork["actual_packet"],
                "same-input C2 mismatch",
            )
            return dict(
                equal_decisions=count,
                last_checked_tick=t,
                divergence=t,
                c2_reason=alt.reason,
                candidate_reason=p["proposal"]["reason"],
                c2_command=list(alt.packet),
                candidate_command=p["packet"],
                equal_source=f.source_tick,
            )
        if p["state"] == "withdrawn":
            policy.withdraw(alt, p["reason"])
        elif p["state"] in ("idle", "sent"):
            policy.commit(alt)
            if alt.cid:
                policy.sent(alt, s.sent[alt.cid])
        else:
            policy.unresolved(alt)
        count += 1
    check(all(x["base"] == x["actual"] for x in record["shadow"]), "invisible change")
    return dict(equal_decisions=count, last_checked_tick=t_last, divergence=None)


def controls(p, q, origin):
    a, b = measure.states(p), measure.states(q)
    n = min(origin + 21000, len(a), len(b))

    def first(mask):
        k = measure.first(mask)
        return None if k is None else int(k - origin) * 2

    x, y = (np.fromfile(f / "ticks.bin", dtype="<f8").reshape(-1, 24) for f in (p, q))
    m = min(len(x), len(y))
    check(np.array_equal(x[:m, 0], y[:m, 0]), "unaligned controls")
    # u is not the applied HOLD in mode 3. Include only paired active cycles.
    k = x[:m, 0].astype(int)
    active = (k < n) & (a[k, 2] == 2) & (b[k, 2] == 2)

    def mismatch(lo, r):
        j = measure.first(active & (x[:m, lo:r] != y[:m, lo:r]).any(axis=1))
        return None if j is None else int(k[j] - origin) * 2

    def force(lo, r):
        return first((a[:n, lo:r] != b[:n, lo:r]).any(axis=1))

    return dict(
        first_mode_ms=force(2, 3),
        arm_reference_ms=mismatch(12, 24),
        arm_force_ms=force(39, 45),
        jaw_force_ms=force(47, 49),
        jaw_encoder_ms=force(45, 47),
        first_normal_ms=force(60, 61),
    )


def examine(group):
    entries = matrix(group)
    out = []
    proof = REPORT / "groups" / group
    book = data(proof / "stage.json")
    check(book["seal"] == sha(target(group) / "batch-seal.json"), "seal")
    for pr in rows(proof / "pairs.csv"):
        c, b = (entries[int(pr[k]) - 1] for k in ["candidate_order", "reference_order"])
        check(b["arm"] == "C2" and c["block_id"] == b["block_id"] == pr["block_id"], "group")
        p, q = (target(group) / x["run_id"] for x in (c, b))
        for e, j in ((c, p), (b, q)):
            files = data(target(group) / (f"checked-{e['order']:03d}.json"))["files"]
            for fn in ("record.json", "states.bin", "feed.bin", "ticks.bin"):
                check(sha(j / fn) == files[fn], "archive")
        record = data(p / "record.json")
        comp = control(c, p, record)
        check(
            comp["divergence"] == (None if pr["fork_tick"] == "NA" else int(pr["fork_tick"])),
            "fork",
        )
        clocks = controls(p, q, c["origin_step"])
        out.append(dict(stage=group, block=c["block_id"], candidate=c["arm"], **comp, **clocks))
        print(
            c["block_id"],
            comp["equal_decisions"],
            comp["divergence"],
            clocks["arm_force_ms"],
            flush=True,
        )
    return out


if __name__ == "__main__":
    csvfile(Path(sys.argv[1]), [r for g in sys.argv[2:] for r in examine(g)])
