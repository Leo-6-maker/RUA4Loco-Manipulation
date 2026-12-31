"""Cross-check committed G1 evidence without requiring private assets on CI."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r36b.allocation import allocations
from research.r36b.g1 import environment, join
from research.r36b.g1.probes import commit, probe_plugin, setup, step
from research.r36b.g1.provider import Common
from research.r36b.policy import borderline_frames
from research.r36b.runtime import fingerprint
from rua.harness.mobile import MobileRequest

ROOT = Path("reports/r36b/g1")


def test_allocation_and_equal_prefix():
    a = json.loads((ROOT / "precheck.json").read_bytes())
    assert a["fixture"] and a["physical_starts"] == 0
    design = allocations()
    assert len(design) == len(a["cells"]) == 160
    assert a["allocation_sha256"] == fingerprint(design)
    for row, cell in zip(a["cells"], design, strict=True):
        assert row["assignment"] == fingerprint(cell)
        assert row["script"] == cell["script_sha256"]
        assert [row[k] for k in ("policy", "arm", "scheduler")] == [
            cell[k] for k in ("policy", "arm", "scheduler")
        ]
    for i in range(0, 160, 5):
        group = {c["arm"]: c for c in a["cells"][i : i + 5]}
        assert len(set(r["noise"] for r in group.values())) == 1
        for u, v in (("00", "01"), ("10", "11")):
            for scene in ("placement", "race"):
                a0, a1 = group[u][scene], group[v][scene]
                for key in ("ticks", "visible", "proposals", "options", "actions"):
                    assert a0[key] == a1[key]
                if scene == "race":
                    assert a0["writer_veto"] is None and a1["writer_veto"] == "arm_busy"


def test_real_sdk_negative_controls():
    j = json.loads((ROOT / "xr.json").read_bytes())
    rows = j["cells"] + j["race"] + j["placement"] + j["revoke"]
    assert j["physical_starts"] == 0 and len(rows) == 12
    for row in rows:
        assert row["xr_revision"] == environment.xr.REVISION
        assert not row["fixture"] and row["policy"] in {"B1", "H1"}
        assert row["durable_replay"] and len(set(row["rejected_mutations"])) == 12
        assert row["terminal"] == "eof_pending_evidence"
    first, second = sorted(j["race"], key=lambda r: r["scheduler"])
    assert first["proposals"][:3] == second["proposals"][:3]
    assert first["sink"] == [1001, 1002] and second["sink"] == [1001]
    [cancel] = j["revoke"]
    assert cancel["revoked"] == dict(
        denied=1002, denial="PERMISSION_DENIED", distinct_owner=True, prior=[1001]
    )
    assert cancel["sink"] == [1001, 1003, 1004]


def test_future_intent_has_no_channel():
    def prefix(future):
        m = Common(MobileRequest("same", goal_xy=(0.425, 1.18)), "H2", h2=probe_plugin())
        seq = []
        for t in (1058, 1059, 1061):
            goal = (0.425, 1.18) if t < 1060 else future
            p = step(m, borderline_frames()[0], t, goal=goal, version=1 + int(t >= 1060))
            seq.append(p)
            commit(m, p)
        return seq

    a, b = prefix((0.425, 0.74)), prefix((0.425, 0.93))
    assert a[:2] == b[:2] and a[2].goal_xy != b[2].goal_xy


def test_impossible_skip_cannot_seed_stability():
    m, raw, t = setup(0, "H2", plugin=probe_plugin())
    raw[5] = 1.75
    with pytest.raises(ValueError, match="intermediate"):
        step(m, raw, t)


def test_positive_fence_violation_and_ambiguous_receipt():
    e = dict(session="abc", request=1001, owner="A", state="sent", epoch=1)
    g = dict(
        session_id="abc",
        task_id="t",
        owner="A",
        cid=1001,
        state="sent",
        authorized=True,
        current_epoch=1,
    )
    s = SimpleNamespace(
        task_id="t",
        session_id="abc",
        sent={1001: dict(send_ns=3)},
        checks={1001: g},
        journal=SimpleNamespace(entries=lambda: [e]),
        revocation={},
    )
    cell = dict(run_id="t")
    assert not join.forbidden_writes(s, cell)
    s.revocation = dict(old_owner="A", fence_ns=3)
    assert join.forbidden_writes(s, cell) == [1001]
    s.revocation = {}
    g["authorized"] = False
    assert join.forbidden_writes(s, cell) == [1001]
    g["owner"] = "B"
    with pytest.raises(ValueError, match="authority"):
        join.forbidden_writes(s, cell)


def test_fake_h2_never_accepted_as_real():
    from dataclasses import replace

    from research.r36b.g1 import pin

    fixture = probe_plugin()
    with pytest.raises(ValueError, match="fixture"):
        pin.check(fixture)
    with pytest.raises(ValueError, match="unreviewed"):
        Common(MobileRequest("negative"), "H2", h2=replace(fixture, fixture=False))
    with pytest.raises(ValueError, match="selector source"):
        Common(MobileRequest("negative"), "H2", h2=replace(fixture, source_sha256="0" * 64))
    with pytest.raises(ValueError, match="H2 selector"):
        Common(MobileRequest("negative"), "H1", h2=fixture)
