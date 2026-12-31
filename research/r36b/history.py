"""Read-only validation of two generations of complete original R35 sessions."""

import argparse
import json
from pathlib import Path

from research.r35b import b13_evidence
from research.r35b.b2.intake import digest, load, require
from research.r35b.b13_gates import verify_gates

from . import blind
from .anonymous import anonymous_score
from .evidence import command_chain, durable, verdict
from .replay import journal

B4 = "7443d0247e5c87acd1a2ab917e45d29f61f3445f46a0a4399f616a31f9718a3f"
G3 = "a3f9a0d02a20566ed458a1a1aaf2d9c5bb6754f841f43ad747f3b390323b11e0"
F2 = "01055062be051190528a0de6"


def one(root, matrix, name):
    manifest = root / "matrix_seal.json"
    require(digest(manifest) == matrix, "wrong origin batch")
    require(digest(root / "runs.json") == load(manifest)["runs.json"], "wrong ledger")
    [row] = [r for r in load(root / "runs.json") if r["run_id"] == name]
    folder = root / name
    require(row["seal"] == digest(folder / "hashes.json"), "run identity")
    b13_evidence.verify_seal(folder)
    grade = anonymous_score(folder, [(0, (0.425, 0.900))])
    data = load(folder / "result.json")
    task = data["task"]
    s = b13_evidence.restore(folder, data)
    require(name == s.task_id == data["run_id"] == task["task_id"], "different runs")
    durable(folder, s)
    votes = verify_gates(s)
    journal(s, votes)
    rows = command_chain(folder, s, 5750, phase=0)
    claim = task["claim_tick"]
    quality = verdict(grade, claim, rows, settled=task["status"] == "verified")
    require(len(s.sent) + len(s.withdrawn) == len(votes["votes"]), "disposition")
    require(blind.at_tick(grade, claim) == quality["claim_window"], "claim window")
    b13_evidence.verify_seal(folder)
    require(row["seal"] == digest(folder / "hashes.json"), "changed archive")
    return dict(
        run_id=name,
        source=row["seal"],
        frames=len(s.rows),
        selections=len(s.decisions),
        approved_r36=False,
        original_task=task,
        summary=quality,
        commands=len(rows),
        receipt_ids_busy=[r["cid"] for r in rows if r["busy"]],
        rollbacks=list(s.withdrawn),
        physical={
            k: grade[k]
            for k in (
                "at42",
                "primary_credit",
                "windows",
                "attempts",
                "releases",
                "max_xy_mm",
                "max_speed_mm_s",
                "safe",
                "task_path_m",
                "first_window_end",
                "dual_lift_step",
            )
        },
    )


def recount(b4, g3):
    return dict(
        historical_only=True,
        r36_starts=0,
        matrices=dict(b43=B4, g3=G3),
        trials=[*(one(b4, B4, f"b4_{i:02}") for i in range(1, 13)), one(g3, G3, F2)],
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("b4", type=Path)
    cli.add_argument("g3", type=Path)
    args = cli.parse_args()
    print(json.dumps(recount(args.b4, args.g3), sort_keys=True, allow_nan=False, indent=2))
