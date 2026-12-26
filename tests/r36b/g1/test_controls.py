"""Synthetic logs only. No controller, physics worker or XR connection."""

import csv
import json
import math
from collections import Counter
from pathlib import Path

import pytest

from research.r35b import judge, settle
from research.r36b.g1 import controls

ORIGIN = 5750
HOLD = ORIGIN + 40


def _csv(path, fields, rows):
    with path.open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows(rows)


@pytest.fixture
def trace(tmp_path):
    """Manually authored pre-drain expectations, not derived by controls."""
    final = HOLD + 120
    n = final * 2 // 5
    with (tmp_path / "states.bin").open("wb") as output:
        for k in range(final):
            r = [0.0] * 64
            r[:5] = [k, k * 0.002, 3 if k >= HOLD else 2, 0, 0 if k == ORIGIN - 4 else 15]
            r[7] = 8 if k > ORIGIN + 20 else 0
            r[11] = 1
            r[45] = r[46] = 0.044
            output.write(judge.STATE.pack(*r))
    with (tmp_path / "ticks.bin").open("wb") as output:
        for i in range(n):
            k = i * 5 // 2
            t = [0.0] * 24
            t[:5] = [k, i, 0, int(k < HOLD), i // 4]
            if ORIGIN <= k < ORIGIN + 15:
                t[5:9] = [11.5, 51, 11.5, 11.95]
            elif k in (ORIGIN + 15, ORIGIN + 35):
                t[5:9] = [k * 0.002, 1, k * 0.002, k * 0.002]
            output.write(judge.DRIVE.pack(*t))
    _csv(
        tmp_path / "markers.csv",
        judge.MARKERS,
        [
            (5750, 2300, "origin"),
            (5750, 2300, "intent"),
            (5765, 2306, "cancel"),
            (5770, 2308, "walk_start"),
            (5785, 2314, "cancel_walk"),
            (5785, 2314, "cancel"),
            (5790, 2316, "HOLD"),
            ("END", n, "simulation_end"),
        ],
    )
    _csv(
        tmp_path / "events.csv",
        judge.EVENTS,
        [
            (t, 5750 + 5 * t, 11.5 + t / 100, 1001 + t * 10, op, cid, epoch, 0, 0, 0, dur, 0.044)
            for t, op, cid, epoch, dur in (
                (0, "submit", 1001, 1, 0.45),
                (1, "busy", 1002, 1, 0.45),
                (2, "grip", 1003, 1, 0),
                (3, "cancel", 1004, 2, 0),
                (4, "walk", 1005, 2, 0.5),
                (7, "cancel", 1006, 3, 0),
                (8, "release", 1007, 4, 0),
            )
        ],
    )
    with (tmp_path / "feed.bin").open("wb") as output:
        for t in range(32):
            r = [0.0] * 52
            sim = (ORIGIN + t * 5) * 0.002
            r[:5] = [t, sim, sim, 1000 + 10 * t, 3 if t > 8 else 2]
            r[5] = 1 + (t > 3) + (t > 7) + (t > 8)
            r[6] = [0, 1001, 1001, 1001, 1004, 1005, 1005, 1005, 1006][min(t, 8)]
            r[7] = int(1 <= t <= 3)
            r[38] = int(5 <= t <= 20)
            r[45] = 4 + 5 * t if t <= 4 else max(0, (t - 7) * 5)
            output.write(settle.FEED.pack(*r, 1002 + 10 * t))
    return tmp_path


def _change(path, fmt, index, field, value):
    with path.open("r+b") as output:
        output.seek(index * fmt.size)
        row = list(fmt.unpack(output.read(fmt.size)))
        row[field] = value
        output.seek(index * fmt.size)
        output.write(fmt.pack(*row))


def test_service_before_drain_and_evidence_strength(trace):
    result = controls.audit(trace, origin=ORIGIN, probes=True)
    assert result.get("reason") is None
    assert result["status"] == "verified" and result["fields_verified"]
    assert result["busy_frames"] == 3 and result["active_changes"] == 4
    assert set(result["rejected_mutations"]) == {"42", "6", "7", "45"}
    rows = result["first_drive"]
    assert [r["level"] for r in rows] == [
        "drive",
        "rejected",
        "inferred",
        "drive",
        "inferred",
        "drive",
        "drive",
    ]
    assert [r["first_drive_step"] for r in rows] == [5750, None, None, 5765, None, 5785, 5790]
    assert [r["proxy_step"] for r in rows] == [None, None, 5760, None, 5780, None, None]


@pytest.mark.parametrize("field,wrong", [(42, 0.01), (6, 1002), (7, 0), (45, 8)])
def test_one_feed_column_only(trace, field, wrong):
    _change(trace / "feed.bin", settle.FEED, 1, field, wrong)
    result = controls.audit(trace)
    assert result["status"] == "invalid" and not result["fields_verified"]
    assert result["reason"] == f"FEED[{field}] at tick 1"


@pytest.mark.parametrize("absent", list(controls.SOURCE))
def test_missing_original_is_not_verified(trace, absent):
    (trace / absent).unlink()
    result = controls.audit(trace)
    assert result["status"] == "unknown" and not result["fields_verified"]
    assert not result["first_drive"]


def test_truncated_tail_and_duplicate_tick(trace):
    path = trace / "feed.bin"
    _change(path, settle.FEED, 3, 0, 2)
    assert controls.audit(trace)["status"] == "invalid"
    path.write_bytes(path.read_bytes()[: -settle.FEED.size])
    assert controls.audit(trace)["status"] == "unknown"


def test_settled_counter_requires_reset(trace):
    _change(trace / "states.bin", judge.STATE, ORIGIN - 4, 4, 15)
    result = controls.audit(trace)
    assert result["status"] == "unknown" and "unobservable" in result["reason"]


def test_cached_feedback_does_not_cache_busy(trace):
    _change(trace / "states.bin", judge.STATE, ORIGIN + 5, 7, 2)
    path = trace / "feed.bin"
    for col, value in [(2, 11.5), (6, 0), (45, 4)]:
        _change(path, settle.FEED, 1, col, value)
    assert controls.audit(trace)["status"] == "verified"
    _change(path, settle.FEED, 1, 7, 0)
    assert controls.audit(trace)["reason"] == "FEED[7] at tick 1"


def test_wrong_origin_phase_and_missing_pd_output(trace):
    assert controls.audit(trace, phase=3)["status"] == "invalid"
    assert controls.audit(trace, origin=ORIGIN + 5)["status"] == "invalid"
    _change(trace / "states.bin", judge.STATE, ORIGIN, 39, 1)
    assert controls.audit(trace)["status"] == "invalid"


def test_rotation_is_from_previous_integration():
    rows = []
    for k in range(6):
        r = [0.0] * 64
        r[:5] = [k, k * 0.002, 2, 0, 15]
        angle = 0.1 * k
        r[11:15] = [math.cos(angle / 2), 0, 0, math.sin(angle / 2)]
        rows.append(r)
    ticks = [[float(k)] + [0.0] * 23 for k in [0, 2, 5]]
    [sample] = controls._timeline(rows, ticks, [], 5, [])
    assert sample[42] == pytest.approx(0.4)
    assert sample[45] == 0
    assert sample[43] > 0.035  # IMU lever arm, root position is constant.


def test_historical_output_contains_all_receipts():
    path = Path(__file__).resolve().parents[3] / "reports/r36b/g1/control.json"
    rows = json.loads(path.read_text())["trials"]
    assert len(rows) == 13 and all(t["status"] == "verified" for t in rows)
    assert sum(t["frames"] for t in rows) == 55380
    assert all(set(t["rejected_mutations"]) == {"42", "6", "7", "45"} for t in rows)
    assert Counter(r[4] for t in rows for r in t["commands"]) == {
        "drive": 250,
        "inferred": 903,
        "rejected": 4,
    }
    for t in rows:
        for r in t["commands"]:
            assert (r[5] is not None) == (r[4] == "drive")
            assert (r[6] is not None) == (r[4] == "inferred")
