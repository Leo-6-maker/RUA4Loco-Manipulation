"""Post-hoc replay only. Never drives the live plant or presumes outcomes of removed actions."""

import csv
import json
import struct
import sys
from pathlib import Path


def commands(p):
    data = json.loads((p / "result.json").read_text())
    feed = {int(r[0]): r for r in struct.iter_unpack("<52dQ", (p / "feed.bin").read_bytes())}
    last = None
    for event, issued in zip(data["score"]["applications"], data["ledger"], strict=True):
        if issued["op"] != "submit":
            continue
        cid, t = issued["request"], issued["tick"]
        if cid != event["id"]:
            raise ValueError("receipt identity")
        write = data["sent"][str(cid)]
        proposal = feed[t]
        current = feed[write["latest_tick"]]
        if current[-1] > write["send_ns"]:
            raise ValueError("noncausal sample")
        yield dict(
            run_id=p.name,
            cid=cid,
            proposal_tick=t,
            active_at_proposal=int(proposal[6]),
            busy_at_proposal=int(proposal[7]),
            last_submit=last,
            latest_tick=int(current[0]),
            active_before_send=int(current[6]),
            busy_before_send=int(current[7]),
            age_to_send_ms=(write["send_ns"] - proposal[-1]) / 1e6,
            receive_tick=event["tick"],
            receive_step=event["step"],
            result=event["event"],
            posthoc_would_veto=int(current[7] != 0),
        )
        if event["accepted"]:
            last = cid


def main(src, out):
    rows = [row for p in sorted(src.glob("*/result.json")) for row in commands(p.parent)]
    with out.open("x", newline="") as f:
        writer = csv.DictWriter(f, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(
        len(rows),
        "arm proposals",
        sum(r["posthoc_would_veto"] for r in rows),
        "veto flags",
        sum(r["result"] == "busy" and r["posthoc_would_veto"] for r in rows),
        "flags on actual busy",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
