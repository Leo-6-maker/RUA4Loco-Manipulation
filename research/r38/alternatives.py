"""Unexecuted proposals on C2 histories. Stop at the first fork for each alternative."""

import sys
from dataclasses import asdict
from pathlib import Path

from research.r35b.b13_evidence import restore
from research.r36b.runtime import effective
from research.r37.design import request_for
from research.r37.records import check, csvfile, data, digest, rows, sha

from .camera import variant
from .design import REPORT, matrix, target
from .recount import DONE
from .verification import observations


def compare(c, r, s, frames, arm):
    m = variant(request_for(c), arm)
    stream = iter(frames.values())
    matching = 0
    changed = None
    for p in r["proposals"]:
        t = p["tick"]
        if not p["proposal"]:
            continue
        for f in stream:
            xy, version = effective(c, f.tick)
            m.ingest(f, version)
            if f.tick == t:
                break
        check(t == f.tick and f.row, "missing")
        q = m.propose(
            f.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=f.source_tick,
            vision_age_ms=f.vision_age_ms,
        )
        if digest(asdict(q)) != digest(p["proposal"]):
            z = m.shadow[-1]
            check(
                m.forked
                and z["tick"] == t
                and z["base_packet"] == p["packet"]
                and z["actual_packet"] == list(q.packet),
                "different prefix",
            )
            changed = z
            break
        if p["state"] == "withdrawn":
            m.withdraw(q, p["reason"])
        else:
            m.commit(q)
            if q.cid:
                m.sent(q, s.sent[q.cid])
        matching += 1
    opportunities = [v["opening"] for v in m.choices if "opening" in v]
    return dict(
        alternative=arm,
        matching_proposals=matching,
        divergence=(changed or {}).get("tick"),
        original=(changed or {}).get("base"),
        alternative_choice=(changed or {}).get("actual"),
        details=changed,
        natural_release_cues=opportunities if arm == "OPEN" else None,
        alternative_writes=0,
        alternative_at42=None,
    )


def main(dest):
    items = []
    for g in DONE:
        for c, x in zip(matrix(g), rows(REPORT / "groups" / g / "ledger.csv"), strict=False):
            if c["arm"] != "C2":
                continue
            p = target(g) / c["run_id"]
            check(
                sha(target(g) / f"checked-{c['order']:03d}.json") == x["checked_sha"],
                "different case",
            )
            r = data(p / "record.json")
            s = restore(p, r)
            frames = observations(p, c, r)
            for arm in ["A2"] if g == "38A1" else ["A2", "REC", "OPEN"]:
                row = compare(c, r, s, frames, arm)
                print(c["block_id"], arm, row["matching_proposals"], row["divergence"], flush=True)
                items.append(dict(block=c["block_id"], stage=g, actual_run=c["run_id"], **row))
    csvfile(dest, items)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
