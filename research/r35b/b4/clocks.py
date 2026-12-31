"""Read-only R35 clocks. No wall-time estimate for an unlogged task/API event."""

import argparse
import csv
import io
import math
import struct
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from .. import judge
from ..b2.intake import GOAL, ORIGIN, digest, load, require, same
from ..b13_terminal import read_terminal

LIMIT = ORIGIN + 21000
SEALS = {
    "B3": "e4ad9d8377bc24e6de0845c5321f9d1c7b0208d80e466e9e4a17acae696e21fe",
    "G3": "a3f9a0d02a20566ed458a1a1aaf2d9c5bb6754f841f43ad747f3b390323b11e0",
}
INTERVALS = ("desc_rx", "close_rx", "dual", "air", "lift", "window_end", "verify", "claim")


def verify_tree(root, stage):
    """Bind each original file through per-cell seal, batch ledger, pinned top seal."""
    need = SEALS[stage]

    def verify(d, key, expected):
        require(
            d.resolve() == d and not d.is_symlink() and digest(d / key) == expected,
            "changed " + key,
        )
        h = load(d / key)
        for name, checksum in h.items():
            require(
                Path(name).name == name
                and not (d / name).is_symlink()
                and digest(d / name) == checksum,
                "changed " + name,
            )
        return h

    top = verify(root, "matrix_seal.json", need)
    require({"runs.json", "request.json", "report.json"} <= top.keys(), "batch")
    runs = load(root / "runs.json")
    require(len(runs) == (24 if stage == "B3" else 12), "count")
    folders = []
    for i, run in enumerate(runs):
        c = load(root / f"intent-{i:02}.json")
        name = c["run_id"]
        require(
            run["run_id"] == name
            and run["cold_start"]
            and run["returncode"] == 0
            and Path(name).name == name,
            "run",
        )
        folder = root / name
        hashes = verify(folder, "hashes.json", run["seal"])
        require(
            {
                "states.bin",
                "ticks.bin",
                "events.csv",
                "markers.csv",
                "result.json",
                "decisions.csv",
                "feed.bin",
                "policy.bin",
            }
            <= hashes.keys(),
            "missing",
        )
        folders.append((c, folder, run, hashes))
    return folders


def windows(states):
    """Half-open intervals in absolute simulator steps, no decision data."""
    first_dual = first_air = lift = first = None
    n = 0
    for k in range(ORIGIN, min(len(states), LIMIT)):
        s = states[k]
        if s[59] == 3:
            if first_dual is None:
                first_dual = k
            if s[61] == 0:
                if first_air is None:
                    first_air = k
                if s[51] >= 0.580 and lift is None:
                    lift = k
        ok = (
            lift is not None
            and lift < k
            and int(s[61]) & 4
            and s[59] == 0
            and math.dist(s[49:51], GOAL) <= 0.015
            and math.hypot(*s[56:59]) < 0.015
        )
        n = n + 1 if ok else 0
        if n == 100 and first is None:
            first = k + 1
    return dict(
        dual=first_dual,
        air=first_air,
        lift=lift,
        window_end=first,
        window_last=first - 1 if first else None,
        end42=LIMIT if len(states) >= LIMIT else None,
        placed_at42=n >= 100 if len(states) >= LIMIT else None,
    )


def physical(folder):
    states, drives, events = judge._records(folder)
    origin, hold, stops, ended, marks = judge._markers(folder)
    require(
        origin == ORIGIN and ended and not stops and all(judge._safe(x) for x in states[ORIGIN:]),
        "unsafe or incomplete historical record",
    )
    arm, peak = judge._arm(states, drives, origin, hold)
    jaw, grip = judge._jaw(states, origin, events)
    require(peak is not None and peak < 1e-8 and grip is not None and grip < 1e-8, "drive residual")
    apps = judge._applications(states, drives, events, marks, arm, jaw)
    ticks = Counter(a["tick"] for a in apps)
    accepted = [a for a in apps if a["accepted"]]
    arms = [a for a in accepted if a["event"] == "submit"]
    failed = [a["id"] for a in accepted if a["apply_step"] is None]
    data = windows(states)
    data.update(
        multi_ticks=[k for k, n in ticks.items() if n > 1],
        accepted=len(accepted),
        unapplied=failed,
        arm_rx=len(arms),
        arm_drive=sum(a["level"] == "drive" and a["step"] == a["apply_step"] for a in arms),
        dispatches=len(apps),
        rejected=len(apps) - len(accepted),
        overlap=sum(a["evidence"] == "same_drain_overlap" for a in apps),
    )
    return data, apps


def joined(folder, physics, apps):
    """Read strategy and clocks only after anonymous physical scoring."""
    d = load(folder / "result.json")
    require(
        same(d["score"]["applications"], apps) and d["run_id"] == folder.name, "recomputed events"
    )
    ds = list(csv.DictReader(io.StringIO((folder / "decisions.csv").read_text())))
    packets = list(struct.iter_unpack("<12d", (folder / "policy.bin").read_bytes()))
    proposals = {int(p[1]): (r, p) for r, p in zip(ds, packets, strict=True) if p[0]}

    def first_rx(phase, op):
        match = next(
            (
                a
                for a in apps
                if a["accepted"]
                and proposals[a["id"]][0]["phase"] == phase
                and proposals[a["id"]][1][0] == op
            ),
            None,
        )
        return match["step"] if match else None

    first_prop = next(
        (
            int(r["tick"])
            for r, p in proposals.values()
            if r["phase"] == "DESCEND_GRASP" and p[0] == 1
        ),
        None,
    )
    switches = [
        (int(ds[i]["tick"]), int(ds[i]["decision_ns"]))
        for i in range(1, len(ds))
        if ds[i - 1]["phase"] == "RETRACT" and ds[i]["phase"] == "VERIFY_TERMINAL"
    ]
    done = next((r for r in ds if r["phase"] == "DONE"), None)
    tick = int(done["tick"]) if done else None
    require(
        bool(done) == d["agent"]["claimed_success"]
        and (not done or tick == d["agent"]["done_tick"] <= 4200),
        "claim",
    )
    verify, verify_ns = switches[-1] if switches else (None, None)
    ref = "reference" in d
    ev = d["reference"] if ref else load(folder / "gate_evidence.json")
    require(ev["terminal_cause"] == "EOFError", "unknown termination")
    eof = ev["terminal_ns"]
    task = d.get("task", {})
    if not ref:
        require(
            same(task, asdict(read_terminal(folder, folder.name, ev["session_id"])))
            and d["online"]["reason"] == "eof_pending_evidence",
            "terminal mismatch",
        )
    claim_ns = int(done["decision_ns"]) if done else None
    if claim_ns is not None:
        require(claim_ns <= eof, "clock order")
    # None for simulation and wall events that were never directly recorded.
    out = dict(
        **physics,
        first_desc_proposal_tick=first_prop,
        desc_rx=first_rx("DESCEND_GRASP", 1),
        close_rx=first_rx("CLOSE_GRIP", 3),
        retract_to_verify_ticks=[v[0] for v in switches],
        verify=ORIGIN + 5 * verify if verify is not None else None,
        verify_ns=verify_ns,
        claim=ORIGIN + 5 * tick if tick is not None else None,
        claim_ns=claim_ns,
        slack_ms=(4200 - tick) * 10 if tick is not None else None,
        censored=tick is None,
        eof_ns=eof,
        claim_to_eof_wall_ms=(eof - claim_ns) / 1e6 if claim_ns else None,
        online=d.get("online", {}).get("reason"),
        settlement=task.get("status"),
        reason=task.get("reason"),
        commit_ns=None,
        caller_receipt_ns=None,
        claim_to_receipt_ms=None,
        last_xr_command_terminal_ns=max(
            (x["end_ns"] for x in d["xr"].get("requests", ())), default=None
        ),
        first_conflict_withdraw_tick=min(
            (
                x["tick"]
                for x in d["withdrawn"].values()
                if x["reason"] in {"arm_busy", "selection_unobserved"}
            ),
            default=None,
        ),
    )
    for k in INTERVALS:
        out[k + "_ms"] = (out[k] - ORIGIN) * 2 if out[k] is not None else None
    return out


def pair_deltas(rows):
    pairs = {}
    for r in rows:
        if r["stage"] == "B3":
            pairs.setdefault(r["pair_id"], {})[r["scheduler"]] = r
    for pair, rs in pairs.items():
        p, q = rs["R0"], rs["R1"]
        delta = dict(pair_id=pair)
        prev = 0
        for k in INTERVALS:
            a, b = p[k + "_ms"], q[k + "_ms"]
            diff = b - a if None not in (a, b) else None
            delta.update(
                {
                    k + "_R0_ms": a,
                    k + "_R1_ms": b,
                    k + "_cumulative_ms": diff,
                    k + "_interval_ms": diff - prev if None not in (diff, prev) else None,
                }
            )
            prev = diff
        delta["R1_first_withdraw_tick"] = q["first_conflict_withdraw_tick"]
        yield delta


def emit(folder, name, rows):
    f = io.StringIO()
    writer = csv.DictWriter(
        f, fieldnames=list(dict.fromkeys(k for row in rows for k in row)), lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)
    target = folder / name
    if target.exists():
        require(target.read_bytes() == f.getvalue().encode(), name + " mismatch")
    else:
        with target.open("x") as fp:
            fp.write(f.getvalue())


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("b3", type=Path)
    cli.add_argument("g3", type=Path)
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    items = [
        (stage, *item)
        for stage, path in [("B3", args.b3), ("G3", args.g3)]
        for item in verify_tree(path, stage)
    ]
    raw = [physical(folder) for _, _, folder, _, _ in items]
    rows = []
    for (stage, c, folder, run, h), p in zip(items, raw, strict=True):
        meta = dict(
            stage=stage,
            **c,
            run_end_ns=run["end_ns"],
            evidence_sha256=run["seal"],
            states_sha256=h["states.bin"],
            events_sha256=h["events.csv"],
        )
        rows.append(dict(**meta, **joined(folder, *p)))
    args.directory.mkdir(exist_ok=True, parents=True)
    emit(args.directory, "milestones.csv", rows)
    emit(args.directory, "differences.csv", list(pair_deltas(rows)))
    print(len(rows), "cells", sum(x["arm_drive"] for x in rows), "ARM drives")


if __name__ == "__main__":
    main()
