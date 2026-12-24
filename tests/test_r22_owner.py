"""Serial no-actuator port only. Never promotes solver carry to physical use."""

from dataclasses import replace

import pytest

from rua.harness.revocation import Authority, Ledger, Permit
from rua.harness.single_owner import FrozenPort, OwnerView, pose_bytes

POSE = (0.2, 0.1, 0.5, 0.0, 0.0, 0.0, 1.0)
A = Authority("test", "graph", "sole", "boot", "WBC")
NOW = 1_000_000_000


def example():
    lease = Permit(A, "one", 1, NOW, NOW + 2_000_000_000, "obs1", pose_bytes(POSE))
    ledger = Ledger(A)
    assert ledger.request(lease, NOW) == "NEW"
    view = OwnerView(
        A,
        "one",
        1,
        "obs1",
        "obs1",
        "world",
        True,
        True,
        True,
        True,
        True,
        True,
        NOW,
        NOW,
        NOW,
        1.0,
        1.0,
        (1.0,),
        (POSE,),
        ((0.0,) * 12,),
        POSE,
        POSE,
    )
    return FrozenPort(ledger, lease), view


@pytest.mark.parametrize(
    "bad",
    [
        dict(authority=replace(A, boot="past")),
        dict(intent="stale"),
        dict(request_seq=2),
        dict(bound="old"),
        dict(version="other"),
        dict(frame="base"),
        dict(reset=None),
        dict(enabled=False),
        dict(exclusive=False),
        dict(undisputed=False),
        dict(base_empty=False),
        dict(fixed_input=None),
        dict(ee_time=0),
        dict(observed=NOW - 100_000_001),
        dict(measured=NOW + 1),
        dict(requested=NOW - 100_000_001),
        dict(times=(1.0, 1.1)),
        dict(times=(1.5,)),
        dict(states=(POSE + POSE,)),
        dict(states=((float("nan"),) + POSE[1:],)),
        dict(states=((0.2000001,) + POSE[1:],)),
        dict(inputs=((1.0,) * 12,)),
        dict(anchor=((0.211,) + POSE[1:])),
        dict(actual=((0.211,) + POSE[1:])),
    ],
)
def test_unknown_or_changed_cannot_reach_handoff(bad):
    port, x = example()
    y = replace(x, **bad)
    packets = []
    assert not port.publish(y, lambda: y, lambda: NOW, lambda: packets.append(1))
    assert not port.publish(x, lambda: x, lambda: NOW, lambda: packets.append(2))
    assert not packets and port.closed


def test_cancel_before_and_late_after_release():
    port, x = example()

    def revoke():
        assert port.cancel(lambda: None)
        return x

    assert not port.publish(x, revoke, lambda: NOW, lambda: pytest.fail("revoked"))
    other, x = example()
    q = []
    assert other.publish(x, lambda: x, lambda: NOW, lambda: q.append("late"))
    assert other.cancel(lambda: None)
    assert other.db.query("one") == ("CANCELLED", (1,)) and q == ["late"]
    assert not other.publish(x, lambda: x, lambda: NOW, lambda: pytest.fail("late"))


def test_fresh_observation_needed_for_same_geometry_renewal():
    port, x = example()
    packets = []
    assert port.publish(x, lambda: x, lambda: NOW, lambda: packets.append(1))
    assert port.db.retire(port.permit, 1)
    y = replace(
        x,
        version="obs2",
        observed=NOW + 1,
        measured=NOW + 1,
        observation_time=1.05,
        ee_time=1.05,
        times=(1.05,),
    )
    assert port.publish(y, lambda: y, lambda: NOW + 2, lambda: packets.append(2))
    assert port.db.retire(port.permit, 2)
    assert not port.publish(y, lambda: y, lambda: NOW + 3, lambda: packets.append(3))
    assert packets == [1, 2]


def test_no_timeout_retry():
    port, x = example()
    with pytest.raises(TimeoutError):
        port.publish(x, lambda: x, lambda: NOW, lambda: (_ for _ in ()).throw(TimeoutError()))
    assert port.closed and port.db.request(port.permit, NOW + 1) == "QUERY"
    assert not port.publish(x, lambda: x, lambda: NOW + 1, lambda: pytest.fail("retry"))


def test_deadline_recheck_and_unsettled_predecessor():
    port, x = example()
    later = iter([NOW, NOW + 100_000_001, NOW + 100_000_001, NOW + 100_000_001])
    assert not port.publish(x, lambda: x, lambda: next(later), lambda: pytest.fail("stale"))
    other, x = example()
    assert other.publish(x, lambda: x, lambda: NOW, lambda: None)
    y = replace(
        x,
        version="obs2",
        observed=NOW + 1,
        measured=NOW + 1,
        observation_time=1.05,
        ee_time=1.05,
        times=(1.05,),
    )
    assert not other.publish(y, lambda: y, lambda: NOW + 2, lambda: pytest.fail("pending"))


def test_serialized_final_read_differs_from_prepare():
    port, x = example()
    assert not port.publish(
        x,
        lambda: replace(x, exclusive=False),
        lambda: NOW,
        lambda: pytest.fail("ownership changed"),
    )


def test_solver_receipt_does_not_clear_a_graph_for_another_intent(tmp_path):
    from rua.harness.single_owner import OneInstallation

    path = tmp_path / "owner.sqlite"
    lease = Permit(A, "one", 1, NOW, NOW + 2_000_000_000, "obs1", pose_bytes(POSE))
    nxt = replace(lease, key="two", seq=2)
    db = OneInstallation(A, path)
    assert db.request(lease, NOW) == "NEW" and db.bind(lease, NOW)
    assert db.tick(lease, 1, lambda: NOW, lambda: True, lambda: None)
    assert db.cancel(lease, lambda: None)
    assert db.retire(lease, 1)
    assert db.request(nxt, NOW) == "BLOCK" and db.request(lease, NOW) == "QUERY"
    db.close()
    reopened = OneInstallation(A, path)
    assert reopened.request(nxt, NOW) == "BLOCK" and reopened.request(lease, NOW) == "QUERY"
    reopened.close()
