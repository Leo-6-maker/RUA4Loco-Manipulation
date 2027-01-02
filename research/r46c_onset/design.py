"""Render paper slots only. No new seeds, run IDs, tickets or claims of execution."""

import argparse
from collections import Counter
from pathlib import Path

from research.r46c.archives import require, save

from .recount import OUT, rows
from .sources import panel


def design(candidates, cut, packets, clocks):
    require(len(candidates) == len(cut) == len(clocks) == 16 and len(packets) == 32, "denominator")
    counter = Counter()
    out = []
    for n, (cand, p, clock) in enumerate(zip(candidates, cut, clocks, strict=True)):
        source = cand["source"]
        require(
            source == p["block"] == clock["block"]
            and p["seal"] == clock["seal"]
            and p["proposal_tick"] == clock["proposal_tick"]
            and p["cid"] == clock["cid"]
            and p["s1"] == cand["s1"],
            "binding",
        )
        which = (
            "soft" if cand["s1"] == "soft_start" else ("odd" if cand["relative"] % 2 else "even")
        )
        subgroup = cand["xr_ms"], which
        first = (counter[subgroup] + int(cand["xr_ms"] > 0)) % 2
        counter[subgroup] += 1
        v, f = packets[n * 2 : n * 2 + 2]
        require(
            v["block"] == f["block"] == source
            and v["candidate"] == "V"
            and f["candidate"] == "F"
            and v["struct_sha256"] == clock["packet_sha256"],
            "packet",
        )
        for pos, row in enumerate(((v, f), (f, v))[first], 1):
            out.append(
                dict(
                    slot=len(out) + 1,
                    source=source,
                    position=pos,
                    action=row["candidate"],
                    xr_ms=cand["xr_ms"],
                    relative=cand["relative"],
                    s1_uses=int(row["candidate"] == p["mapped"]),
                    historical_receipt_k=clock["receipt_k"],
                    prefix_digest=p["snapshot_sha256"],
                    payload_digest=row["struct_sha256"],
                    authorization="NONE",
                    launches=0,
                    result="NOT_RUN",
                )
            )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    save(
        args.out,
        design(
            panel(),
            rows(OUT / "prefix_check.csv"),
            rows(OUT / "candidate_mapping.csv"),
            rows(OUT / "v_clock.csv"),
        ),
    )
