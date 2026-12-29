"""Replay four measured-input alternatives without a writer, solver or plant.

Use all held-out starts (no override anywhere), and D's original C0 arms.
D trajectories altered by an override are separately covered by prefixes.csv.
Never provide outcomes or post-divergence feedback for a changed action.
"""

import argparse
from pathlib import Path

from . import island, seal, stopped
from .design import request_for
from .prefix import follow, stream
from .records import REPORT, check, csvfile, data, digest, rows, sha

RULES = {"C0": "original", "C1": "limit", "C2": "stall", "C3": "budget"}


def observations(stage):
    if stage == "V":
        root, cells = stopped.prefix(REPORT / "V")
    else:
        root = island.target("D")
        check(
            sha(root / "batch-seal.json") == data(REPORT / "D/stage.json")["batch"]
            and len(seal.verify_batch("D")) == 32,
            "wrong D",
        )
        cells = [x for x in data(root / "assigned.json") if x["arm"] == "C0"]
    measured = {(r["order"], r["other"]): r for r in rows(REPORT / stage / "prefixes.csv")}
    for c in cells:
        p = root / c["run_id"]
        r = data(p / "record.json")
        check(all(x["action"] == "KEEP" for x in r["choices"]), "alternative starting tape")
        view = stream(p, c, r)
        req = request_for(c)
        for arm, rule in RULES.items():
            audit = follow(c, r, view, rule, req)
            event = audit["difference"] or {}
            if c["arm"] == arm:
                check(not event and audit["rule"] == c["rule"], "factual replay mismatch")
            else:
                ref = measured[str(c["order"]), arm]
                check(
                    (not event and ref["first_tick"] == "NA")
                    or (
                        event
                        and ref["first_tick"] == str(event["tick"])
                        and ref["alternative"] == event["choice"]
                        and ref["actual"] == "KEEP"
                        and ref["alternative_outcome"] == "NA"
                    ),
                    "pointwise vs full-FSM mismatch",
                )
            yield dict(
                stage=stage,
                order=c["order"],
                block_id=c["block_id"],
                template=c["template"],
                actual=c["arm"],
                candidate=arm,
                factual=arm == c["arm"],
                through=audit["through"],
                matched=audit["matched"],
                checked=audit["examined"],
                common_commands=audit["sent"],
                withdrawals=audit["withdrawals"],
                last_cid=audit["last_common_packet"],
                shared_stream=audit["visible_sha256"],
                choices_sha=digest(audit["witnesses"]),
                opportunities=len(audit["witnesses"]),
                first_difference=event.get("tick"),
                actual_cid=event.get("original_cid"),
                actual_dz_mm=event.get("original_dz_mm"),
                actual_state=event.get("original_disposition"),
                alternative=event.get("choice"),
                alternative_outcome=None,
            )
        print("checked", stage, c["order"], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    csvfile(args.output, [r for stage in ("V", "D") for r in observations(stage)])
