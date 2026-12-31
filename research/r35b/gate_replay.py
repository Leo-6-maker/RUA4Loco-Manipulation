"""Offline B1.2 replay. Run from the root with python -B -m research.r35b.gate_replay RAW_V2.

Only the gate's local memory evolves. Both variants are fed the same archived
proposals and feedback. No controller, physical runner, or socket is involved.
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from rua.backends.admission import PriorArm, before_write
from rua.harness.receipts import Withdrawn

from .b1_timing import BASE, EVIDENCE, FEED, POLICY, digest, pins, read, require

ARM_COLUMNS = "cid proposal_tick proposal_active proposal_busy latest_tick epoch active busy prior seen R0 R1".split()


def replay(samples, writes):
    """Consume only through the last visible frame at each write decision."""
    incoming = iter(samples)
    previous = -1
    arm = {"R0": None, "R1": None}
    for proposal, packet, latest, send_ns in writes:
        require(previous < proposal <= latest and packet[0] and packet[8] == 0, "unbound proposal")
        for tick in range(previous + 1, latest + 1):
            sample = next(incoming, None)
            require(
                sample is not None
                and len(sample) == 53
                and sample[0] == tick
                and sample[3] <= sample[-1] <= send_ns,
                "unavailable or out-of-order observation",
            )
            row = sample[:52]
            if tick == proposal:
                proposed = row
            for key, prior in arm.items():
                if prior is not None:
                    arm[key] = prior.observe(row)
        previous = latest
        cid = int(packet[1])
        prior = arm["R1"]
        result = dict(
            cid=cid,
            proposal_tick=proposal,
            proposal_active=int(proposed[6]),
            proposal_busy=int(proposed[7]),
            latest_tick=latest,
            epoch=int(row[5]),
            active=int(row[6]),
            busy=int(row[7]),
            prior=prior.request if prior else None,
            seen=prior.seen if prior else None,
        )
        for key, prior in arm.items():
            try:
                before_write(row, packet, scheduler=key, prior=prior)
            except Withdrawn as exc:
                result[key] = str(exc)
            else:
                result[key] = "allow"
                if packet[0] == 1:
                    arm[key] = PriorArm(cid, int(packet[2]), latest)
        yield dict(**result, op=int(packet[0]))


def proposals(folder):
    # Project only the writer metadata. No receipt, disposition or policy
    # summary is passed into replay().
    writes = json.loads((folder / "result.json").read_bytes())["sent"]
    commands = POLICY.iter_unpack((folder / "policy.bin").read_bytes())
    for d, p in zip(read(folder / "decisions.csv"), commands, strict=True):
        if p[0]:
            w = writes.pop(str(int(p[1])))
            yield int(d["tick"]), p, w["latest_tick"], w["send_ns"]
    require(not writes, "unmatched sends")


def run(root):
    sealed = pins()
    decisions = {}
    for name, pin in sealed.items():
        folder = root / name
        for fn in ("result.json", "policy.bin", "feed.bin", "decisions.csv"):
            require(digest(folder / fn) == pin[fn], name + " " + fn)
        feed = FEED.iter_unpack((folder / "feed.bin").read_bytes())
        decisions[name] = list(replay(feed, proposals(folder)))

    # Freeze all 15 prediction streams before opening any plant labels.
    prediction_sha256 = hashlib.sha256(json.dumps(decisions, sort_keys=True).encode()).hexdigest()
    arms = {}
    by_op = {}
    summary = {}
    for name, rows in decisions.items():
        table = root / name / "events.csv"
        require(digest(table) == sealed[name]["events.csv"], name + " plant receipts")
        arms[name] = []
        route = (
            "reference" if name.endswith("_reference") else "direct" if "_direct" in name else "xr"
        )
        for row, ev in zip(rows, read(table), strict=True):
            require(row["cid"] == int(ev["id"]), "event ID")
            label = ev["event"]
            op = ("", "submit", "cancel", "grip", "release", "walk")[row["op"]]
            require(label == op or (op == "submit" and label == "busy"), "unexpected disposition")
            stats = by_op.setdefault(op, Counter())
            stats["n"] += 1
            for key in ("R0", "R1"):
                stats[key + "_" + row[key]] += 1
            if row["op"] == 1:
                arms[name].append([row[k] for k in ARM_COLUMNS])
                groups = ["all", route] + (["public"] if route != "reference" else [])
                for group in groups:
                    c = summary.setdefault(group, Counter())
                    c[label] += 1
                    for key in ("R0", "R1"):
                        c[f"{label}_{key}_{row[key]}"] += 1

    return dict(
        source=BASE,
        evidence_sha256=EVIDENCE,
        projection_sha256=prediction_sha256,
        scope="CPU gate on fixed historical inputs. Both variants advance prior ARM only on local allow.",
        commands=by_op,
        arm_counts=summary,
        arm_columns=ARM_COLUMNS,
        arm_rows=arms,
    )


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1])), indent=2, allow_nan=False))
