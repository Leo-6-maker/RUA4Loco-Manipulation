"""CPU-only publication, transition and registration checks."""

from __future__ import annotations

import pytest

from research.r36b.g1.probes import commit, step
from research.r36b.vision import VisionStream
from research.r37.design import request_for
from research.r37.probes import example
from research.r37.records import ROOT, rows
from research.r38.camera import Camera
from research.r38.design import STAGES, blocks, matrix
from research.r38.policy import Method
from research.r38.tail import SOURCE, end, extend


def test_block_identity_order():
    b = blocks()
    c = [x for s in STAGES for x in matrix(s, static=True)]
    assert len(b) == 52 and len(c) == len({x["run_id"] for x in c}) == 112
    assert [(x["block_id"], x["slot"]) for x in c] == [
        (r["block_id"], r["arm_" + str(i + 1)]) for r in b for i in range(int(r["n_arms"]))
    ]
    prior = []
    for p in [
        "reports/r36b/inputs/PILOT32.csv",
        "reports/audit_r37/DEV8.csv",
        "reports/audit_r37/EVAL24.csv",
    ]:
        prior += rows(ROOT / p)
    for keys in (("phase", "shift"), ("vision_seed",)):
        new = {tuple(x[k] for k in keys) for x in b}
        assert len(new) == 52 and not new & {tuple(x[k] for k in keys) for x in prior}
    with pytest.raises(ValueError):
        request_for(dict(c[0], arm="A2"))


def test_hold_has_identical_pre_exit_path():
    src = (SOURCE / "plant34.cpp").read_text()
    extended = extend(src)
    assert extended.count("hold_countdown") == src.count("hold_countdown") == 5
    assert "std::max(120, duration_ticks * 5 - rel_step)" in extended
    assert end(5750, None) == 27050
    for tick in range(4260):
        first = 5750 + tick * 5
        old = min(27050, first + 120)
        new = end(5750, first)
        assert new >= old and new == max(old, 26750)
        assert all(i < new for i in range(first, old))


def wait_ready(method):
    _, r = example("stall", x=0.413)
    m = Method(request_for(matrix("38A1")[0]), method)
    m._last = (99, 1.0, 1)
    m._model._go("DESCEND_PLACE", 100)
    for t in range(100, 200):
        p = step(m, r, t)
        commit(m, p)
        if p.cid:
            r[6] = p.cid
        if p.reason == "R37_WAIT":
            return m, r, t
    raise AssertionError("no stall")


@pytest.mark.parametrize("method", ["C2", "A2"])
def test_actual_fallback_and_no_cid_credit(method):
    m, r, t = wait_ready(method)
    cid = m._model.cid
    iters = m._model.sub_iters
    p = step(m, r, t + 1, dropped=True)
    commit(m, p)
    if method == "C2":
        assert p.packet[0] == 1 and p.packet[5] < 0
    else:
        assert not p.cid and p.reason == "R38_EXTEND" and m.forked
        assert m._model.cid == cid and m._model.sub_iters == iters and m._wait_start == t
        for i in range(2, 18):
            p = step(m, r, t + i, dropped=True)
            assert not p.cid
            commit(m, p)
        p = step(m, r, t + 18, dropped=True)
        assert p.cid == cid + 1 and p.packet[0] == 1 and p.packet[5] < 0


@pytest.mark.parametrize(
    "mode", ["epoch", "intent", "deadline", "unconfirmed", "stance", "gap", "busy"]
)
def test_old_wait_never_carries_authority(mode):
    m, r, t = wait_ready("A2")
    if mode == "epoch":
        r[5], r[6] = 2, 0
    elif mode == "unconfirmed":
        r[6] = 0
    elif mode == "stance":
        r[45] = 1
    elif mode == "busy":
        r[7] = 1
    kwargs = dict(version=2, goal=(0.425, 0.74)) if mode == "intent" else {}
    p = step(
        m,
        r,
        4200 if mode == "deadline" else t + (18 if mode == "gap" else 1),
        dropped=True,
        **kwargs,
    )
    assert p.reason != "R38_EXTEND" and not (p.packet[0] == 3)
    if mode in ("epoch", "intent"):
        assert m.latched is None and m._wait_start == t


def test_one_camera_publication_keeps_noise_and_current_body():
    _, r = example("stall")
    a, b = VisionStream(4), Camera(4)
    ref = []
    for t in range(32):
        r[0] = t
        r[1] = r[2] = t * 0.01
        r[3] = 10 * t + 1
        r[30] = t * 0.001
        r[24] = r[25] = 0.017 if t == 9 else 0
        r[44] = 2
        x, y = [cam.push(tuple(r), 10 * t + 2, 10 * t + 3) for cam in (a, b)]
        if t == 8:
            b.arm(t, t, 10 * t + 4)
        if t == 9:
            assert y.dropped and y.source_tick == ref[-1].source_tick == 5
            assert (
                y.row[30:36] == ref[-1].row[30:36] and y.row[:30] == x.row[:30] and y.row[36] == 3
            )
            assert x.source_tick == 6 and y.source_visible_ns == ref[-1].source_visible_ns
        else:
            assert x == y
        ref.append(x)
    assert b.event["delivered"] and a.tape_sha256 == b.tape_sha256
