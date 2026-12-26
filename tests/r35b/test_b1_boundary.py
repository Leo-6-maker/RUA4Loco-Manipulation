"""Replay the independent review at the public boundary without a plant or socket."""

import csv
import hashlib
import json
import os
from pathlib import Path

import pytest

from rua.harness.mobile import IDLE, MobileRequest, MobileTask

PUBLIC = Path(__file__).resolve().parents[2] / "reports/r35b"


class OneFrame:
    def bind(self, task_id):
        row = [0.0] * 52
        row[:8] = [2145, 32.95, 32.95, 1.0, 2, 1, 1001, 0]
        row[14] = row[48] = 1
        row[28], row[32], row[36], row[45] = 15, 0.60, 3, 100
        self.buffer = [tuple(row)]

    def observe(self):
        if self.buffer:
            return self.buffer.pop()
        raise EOFError

    def propose(self, row, packet, phase):
        assert packet == IDLE


class EarlyClaim:
    phase = "DONE"
    walk_is_carry = False

    def __init__(self, request):
        self.claim = False

    def step(self, row):
        self.claim = True
        return IDLE

    def summary(self):
        return dict(claimed_success=self.claim, done_tick=2145 if self.claim else -1, aborted=False)


def real_score():
    """Use the actual sealed result on the original machine, published columns elsewhere."""
    with (PUBLIC / "episodes.csv").open() as f:
        row = next(r for r in csv.DictReader(f) if r["run_id"] == "sync_F1_direct")
    assert row["status"] == "verified" and row["claim_tick"] == "2145"
    if root := os.environ.get("RUA_B1_ARCHIVE"):
        p = Path(root) / row["run_id"]
        seal = (p / "hashes.json").read_bytes()
        assert hashlib.sha256(seal).hexdigest() == row["evidence_sha256"]
        raw = (p / "result.json").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == json.loads(seal)["result.json"]
        return json.loads(raw)["score"]
    score = dict(row)
    for key in ("at42", "safe", "control_ok", "safety_stop"):
        score[key] = bool(int(row[key]))
    return score


@pytest.mark.xfail(strict=True, reason="G2 grants success from arbitrary caller input")
@pytest.mark.parametrize(
    "mutation",
    [
        {},
        {"task_id": "other"},
        {"goal_sha256": "0" * 64},
        {"post_cutoff_actions": 1},
        {"session_id": "alien"},
        {"origin_step": 22},
        {"applications": []},
        {"epoch": -1},
        {"clean_end": False},
        {"command_digest": "invalid"},
        {"claim_tick": 1},
        {"run_id": "unrelated"},
        {"revoked_writes": 1},
    ],
)
def test_another_delivery_cannot_authorize_this_task(mutation):
    task = MobileTask(MobileRequest("sync_F2_direct", goal_xy=(0.45, 0.9)), OneFrame(), EarlyClaim)
    assert task.run().reason == "eof_pending_evidence"
    try:
        task.reconcile(exit_code=0, score={**real_score(), **mutation}, receipts_ok=True)
    except TypeError:
        pass
    assert not task.query().verified
