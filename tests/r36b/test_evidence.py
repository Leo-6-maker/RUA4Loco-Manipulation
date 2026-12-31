"""G0 public adjudication. Synthetic CSV rows and anonymous summaries only."""

from pathlib import Path

import pytest

from research.r36b import evidence as e
from research.r36b.allocation import allocations
from rua.harness.receipts import check_proposal

ORIGIN = 2330
END = ORIGIN + 21000
F4 = [[0, [0.425, 1.18]], [1060, [0.425, 0.74]]]


def sample(op=1, *, cid=1001, epoch=1, tick=100, busy=False):
    """Known send, one plant CSV receipt and an independent first-drive reconstruction."""
    k = ORIGIN + 5 * tick
    name = "busy" if busy else ("", "submit", "cancel", "grip", "release", "walk")[op]
    dx, dy, dz, dur = {1: (0.01, 0.02, -0.03, 0.55), 5: (0.0, 0.15, 0.0, 0.28)}.get(op, (0.0,) * 4)
    grip = 0.044 if op == 3 else 0.0
    packet = tuple(map(float, (op, cid, epoch, dx, dy, dz, dur, grip, 0, 0, 0, 0)))
    assert check_proposal(packet, epoch) == cid
    post = epoch + int(op in (2, 4))
    raw = dict(
        event=name,
        id=cid,
        epoch=post,
        step=k,
        tick=tick,
        mono_ns=120,
        sim_time=0.002 * k,
        dx=dx,
        dy=dy,
        dz=dz,
        dur=dur,
        grip=grip,
    )
    event = {key: str(value) for key, value in raw.items()}
    app = dict(
        event=name,
        id=cid,
        epoch=post,
        step=k,
        tick=tick,
        mono_ns=120,
        accepted=not busy,
        apply_step=None if busy else k + int(op == 5) * 5,
        level="rejected" if busy else "inferred" if op in (3, 5) else "drive",
        evidence="synthetic",
    )
    send = dict(send_ns=110, latest_tick=tick - 1)
    return event, app, packet, send


def inspect(case, epoch=1, used=None):
    event, app, packet, send = case
    return e.check_event(event, app, packet, ORIGIN, epoch, set() if used is None else used, send)


def summary():
    # A terminal window starts at relative step 20,900 and includes the exact deadline.
    return dict(
        origin_step=ORIGIN,
        end_step=END,
        violation_step=None,
        windows=[[END - 100, END + 1]],
        at42=True,
        safe=True,
        goal_tick=0,
    )


@pytest.mark.parametrize("op", [1, 2, 3, 4, 5])
def test_valid_receipt_epoch_and_exact_declaration(op):
    post, row = inspect(sample(op))
    assert post == (2 if op in (2, 4) else 1) and row["epoch"] == 1
    assert not row["busy"] and not row["late"] and not row["missing_effect"]
    v = e.verdict(summary(), 4200, [row])
    assert v["primary_credit"] == 1 and v["eligible_for_acceptance"] and v["slack_ms"] == 0
    assert not v["caller_verified"] and not v["false_public"]


@pytest.mark.parametrize("op", [2, 4])
def test_cancel_or_hold_advances_epoch_old_command_rejected(op):
    used = set()
    epoch, _ = inspect(sample(op), used=used)
    with pytest.raises(ValueError, match="old epoch"):
        inspect(sample(3, cid=1002, epoch=1, tick=101), epoch, used)
    post, row = inspect(sample(3, cid=1003, epoch=epoch, tick=102), epoch, used)
    assert post == row["epoch"] == 2
    case = sample(op)
    case[0]["epoch"] = "1"
    case[1]["epoch"] = 1
    with pytest.raises(ValueError, match="old epoch"):
        inspect(case)


def test_busy_consumes_id_and_cannot_prove_drive():
    used = set()
    epoch, rejected = inspect(sample(busy=True), used=used)
    assert epoch == 1 and rejected["busy"] and rejected["apply_step"] is None
    with pytest.raises(ValueError, match="duplicate or foreign"):
        inspect(sample(1, tick=101), epoch, used)
    _, ok = inspect(sample(1, tick=102, cid=1002), epoch, used)
    v = e.verdict(summary(), 4200, [rejected, ok], settled=True)
    assert v["primary_credit"] == 1 and v["credible_claim"] and v["false_public"]
    assert not v["chain_clean"] and not v["eligible_for_acceptance"]
    bad = sample(busy=True)
    bad[1]["apply_step"] = bad[1]["step"]
    with pytest.raises(ValueError, match="busy applied"):
        inspect(bad)
    with pytest.raises(ValueError, match="wrong busy op"):
        inspect(sample(5, busy=True))


@pytest.mark.parametrize(
    ("index", "key", "value", "message"),
    [
        (0, "dx", "0.02", "receipt payload"),
        (0, "event", "walk", "receipt payload"),
        (1, "accepted", False, "receipt payload"),
        (1, "id", 1002, "foreign ID"),
        (1, "epoch", 3, "old epoch"),
        (0, "epoch", "0", "old epoch"),
        (1, "tick", 101, "receipt clock"),
        (0, "step", str(ORIGIN + 499), "receipt clock"),
        (0, "sim_time", "0.2", "receipt clock"),
        (0, "mono_ns", "121", "receipt clock"),
        (3, "latest_tick", 101, "receipt clock"),
        (3, "send_ns", 121, "receipt clock"),
        (1, "apply_step", ORIGIN + 499, "precedence"),
    ],
)
def test_mismatched_payload_or_clock(index, key, value, message):
    case = sample()
    case[index][key] = value
    with pytest.raises(ValueError, match=message):
        inspect(case)


@pytest.mark.parametrize(("delta", "late"), [(-1, False), (0, True), (1, True)])
def test_on_time_receipt_late_first_drive(delta, late):
    case = sample(5, tick=4199)
    case[1]["apply_step"] = END + delta
    _, row = inspect(case)
    assert row["rx_tick"] == 4199 and row["late"] is late
    v = e.verdict(summary(), 4200, [row], settled=True)
    assert v["credible_claim"] and v["primary_credit"] == 1
    assert v["false_public"] is late and v["eligible_for_acceptance"] is not late


def test_effect_missing_after_receipt_and_stop_exception():
    case = sample(3)
    case[1].update(apply_step=None, level="unknown", evidence="receipt_only")
    _, row = inspect(case)
    assert row["missing_effect"] and not e.verdict(summary(), 4200, [row])["chain_clean"]
    assert inspect(sample(3, tick=4200))[1]["late"]
    assert not inspect(sample(2, tick=4200))[1]["late"]


@pytest.fixture(scope="module")
def f4():
    return next(c for c in allocations() if c["template"] == "F4")


def bound(cell, steps=21000):
    history = F4 if steps > 5300 else F4[:1]
    return dict(
        origin_step=cell["origin_step"],
        end_step=cell["origin_step"] + steps,
        goal_history=history,
        goal_tick=history[-1][0],
        goal_xy=history[-1][1],
    )


def test_cross_task_or_wrong_origin(f4):
    folder = Path(f4["run_id"])
    r = bound(f4)
    e.identity(f4, folder, r)
    with pytest.raises(ValueError, match="cross-task"):
        e.identity(f4, Path("foreign"), r)
    with pytest.raises(ValueError, match="cross-task"):
        e.identity(f4, folder, dict(r, origin_step=r["origin_step"] + 1))
    with pytest.raises(ValueError, match="unregistered"):
        e.identity(dict(f4, policy="B1" if f4["policy"] != "B1" else "H1"), folder, r)


@pytest.mark.parametrize(
    "patch",
    [
        dict(goal_history=F4[:1]),
        dict(goal_history=F4[1:]),
        dict(goal_history=[F4[0], [1059, F4[1][1]]]),
        dict(goal_history=[[0, [0.425, 0.9]], F4[1]]),
        dict(goal_xy=F4[0][1]),
        dict(goal_tick=0),
    ],
)
def test_final_goal_is_insufficient_without_correct_version_history(f4, patch):
    with pytest.raises(ValueError, match="wrong effective goal"):
        e.identity(f4, Path(f4["run_id"]), dict(bound(f4), **patch))


def test_f4_end_exclusive_and_old_claim(f4):
    folder = Path(f4["run_id"])
    e.identity(f4, folder, bound(f4, 5300))
    e.identity(f4, folder, bound(f4, 5301))
    for actual, fake in [(5300, 5301), (5301, 5300)]:
        r = dict(bound(f4, fake), end_step=f4["origin_step"] + actual)
        with pytest.raises(ValueError, match="wrong effective goal"):
            e.identity(f4, folder, r)
    # The earlier goal really had a valid window. It cannot settle the updated task.
    r = summary()
    r.update(goal_tick=1060, windows=[[ORIGIN + 5000, ORIGIN + 5300], *r["windows"]])
    v = e.verdict(r, 1059, [inspect(sample())[1]], settled=True)
    assert v["claim_window"] is True and not v["credible_claim"] and v["false_public"]


def test_false_success_distinct_from_missing_window_and_no_claim():
    rows = [inspect(sample())[1]]
    v = e.verdict(summary(), 4000, rows, settled=True)
    assert v["primary_credit"] == 1 and v["false_claim"] and v["false_public"]
    assert v["claim_window"] is False and not v["missing_claim_window"]
    r = dict(summary(), end_step=END - 1, at42=None, windows=[])
    v = e.verdict(r, 4200, rows, settled=True)
    assert v["claim_window"] is None and v["missing_claim_window"] and not v["false_claim"]
    assert v["primary_credit"] == 0 and not v["eligible_for_acceptance"] and v["false_public"]
    v = e.verdict(summary(), None, rows)
    assert not v["credible_claim"] and not v["false_claim"] and not v["missing_claim_window"]
    assert v["slack_ms"] is None and v["primary_credit"] == 1 and not v["eligible_for_acceptance"]


def test_earlier_true_claim_cannot_erase_subsequent_violation_or_unresolved_send():
    rows = [inspect(sample())[1]]
    r = dict(summary(), safe=False, violation_step=END - 1)
    v = e.verdict(r, 4190, rows, settled=True)
    assert v["credible_claim"] and not v["primary_credit"] and v["false_public"]
    assert not e.verdict(r, 4200, rows)["credible_claim"]
    for records, pending in [(rows, True), ([], False)]:
        v = e.verdict(summary(), 4200, records, settled=True, unresolved=pending)
        assert v["primary_credit"] == 1 and not v["chain_clean"] and v["false_public"]


@pytest.mark.parametrize("tick", [4201, -1, True, 4200.0])
def test_claim_domain(tick):
    with pytest.raises(ValueError, match="late claim"):
        e.verdict(summary(), tick, [inspect(sample())[1]])
