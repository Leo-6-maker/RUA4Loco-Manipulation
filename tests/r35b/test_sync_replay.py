"""The CPU transport has only observation/proposal methods, never an actuator."""

import json
import os
from pathlib import Path

import pytest

from research.r35b import sync_replay as replay


def frame(tick=0):
    row = [0.0] * 52
    row[0:6] = [tick, 11.5 + tick / 100, 11.5 + tick / 100, 1, 2, 1]
    row[14] = row[48] = 1
    row[15:18] = [0, 0, 0.32]
    row[28], row[45] = 15, 55
    row[30:33] = [0.435, 0, 0.522]
    row[37] = 1
    return replay.FEED.pack(*row, 2)


def test_policy_reads_one_frame_per_proposal():
    session = replay.FeedOnly(frame() + frame(1))
    assert not hasattr(session, "send") and not hasattr(session, "channel")
    session.bind("opaque")
    assert len(session.observe()) == 52
    with pytest.raises(ValueError):
        session.observe()
    with pytest.raises(ValueError):
        session.propose((0.0,) * 52, (0.0,) * 12, "OPEN")
    with pytest.raises(ValueError):
        replay.FeedOnly(frame()[:-1])


def test_real_runtime_does_not_grant_verification_from_eof():
    pytest.importorskip("numpy")
    rows, agent, terminal = replay.replay(frame())
    assert rows[0][:2] == (0, "OPEN_GRIP")
    assert replay.CMD.unpack(rows[0][2])[0] == 3
    assert not agent["claimed_success"] and not terminal.verified
    assert terminal.status == "unknown" and terminal.effect_verified is None


@pytest.mark.parametrize("change", ["tick", "phase", "packet[4]", "length"])
def test_first_difference_and_signed_zero(change):
    original = [(0, "IDLE", bytes(96))]
    different = {
        "length": [],
        "phase": [(0, "NEW", bytes(96))],
        "tick": [(1, "IDLE", bytes(96))],
        "packet[4]": [(0, "IDLE", replay.CMD.pack(*([0.0] * 4), -0.0, *([0.0] * 7)))],
    }[change]
    assert replay.compare(original, different) == dict(
        first=dict(tick=0, field=change), different_frames=1
    )


def test_replay_report_and_optional_archive():
    root = replay.ROOT
    result = json.loads((root / "reports/r35b/b1/sync_replay.json").read_bytes())
    assert result["matched"] and result["starts"] == result["writes"] == 0
    cases = result["cases"]
    assert tuple(row["run_id"] for row in cases) == replay.NAMES
    assert [row["frames"] for row in cases] == [4260, 4260, 1181]
    assert [row["proposals"] for row in cases] == [86, 105, 42]
    assert [row["claim_tick"] for row in cases] == [2145, 3557, None]
    assert cases[2]["policy"]["abort_reason"] == "unrecoverable_midgap_floor_drop"
    for row in cases:
        assert row["matched"] and row["claim_match"] and row["replay_status"] == "unknown"
        assert row["first"] is None and row["different_frames"] == 0
        for key in ("policy", "agent", "phase"):
            assert row[f"archived_{key}_sha256"] == row[f"replay_{key}_sha256"]
    if "RUA_B1_ARCHIVE" in os.environ:
        pytest.importorskip("numpy")
        current = replay.run(Path(os.environ["RUA_B1_ARCHIVE"]))
        # B1.3 changes the clock adapter. Keep the old sealed digest pinned
        # and compare every output, including all other source digests.
        assert current["sources"].pop("mobile.py") == replay.sha(
            (root / "src/rua/harness/mobile.py").read_bytes()
        )
        assert (
            result["sources"].pop("mobile.py")
            == "672042739e3bd1ba53a3188a2f83a6b37d662706eb3285d37ab33b28e907455f"
        )
        assert current == result
