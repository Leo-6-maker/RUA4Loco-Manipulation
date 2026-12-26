"""The only endpoint in these tests is an AF_UNIX socket pair."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from research.r35b.b4.phase import DESC, GUARD_NS, PhaseDispatch, allocations, ordinal
from rua.harness.mobile import IDLE, primitive
from rua.harness.receipts import Withdrawn
from tests.r35b.test_arbitration import arm, open_link, packet, publish, sample


def test_assignment_and_first_visit():
    cells = allocations()
    assert (
        len(
            set(
                (r["arm_ordinal"], r["rx_target_minus_proposal_ticks"], r["scheduler"])
                for r in cells
            )
        )
        == 12
    )
    assert [r["order"] for r in cells] == list(range(1, 13))
    records = [(0, 0, 0, DESC, IDLE), (1, 0, 0, DESC, arm()), (8, 0, 0, DESC, arm(1002))]
    assert ordinal(records, {1001: {}}) == 2
    assert ordinal(records + [(9, 0, 0, "CLOSE_GRIP", IDLE), *records], {}) is None


@pytest.mark.parametrize(
    "case", ["R0", "R1", "fence", "protection", "busy", "skipped", "stale", "deadline"]
)
def test_real_writer_and_interrupts(tmp_path, case):
    s, b = open_link(tmp_path, scheduler="R0" if case == "R0" else "R1")
    endpoint = PhaseDispatch(
        s,
        next(
            x
            for x in allocations()
            if x["scheduler"] == s.scheduler
            and x["arm_ordinal"] == 2
            and x["rx_target_minus_proposal_ticks"] == 7
        ),
    )
    entered = threading.Event()

    class Loop:
        owner = "cpu"

        def submit(self, raw):
            entered.set()
            return endpoint(raw)

    s.host = Loop()
    try:
        s.bind("cpu")
        publish(s, b, sample(0))
        s.propose(s.observe(), IDLE, DESC)
        publish(s, b, sample(1))
        s.propose(s.observe(), arm(), DESC)
        assert packet(b)[1] == 1001 and not endpoint.trace
        entered.clear()
        publish(s, b, sample(20, active=1001))

        def interrupt():
            assert entered.wait(2)
            if case == "fence":
                s.request_fence()
            elif case == "protection":
                publish(s, b, sample(21, change=(29, 1)))
            elif case == "deadline":
                publish(s, b, sample(4200, active=1001))
            elif case != "stale":
                publish(
                    s,
                    b,
                    sample(28 if case == "skipped" else 26, active=1001, busy=int(case == "busy")),
                )

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(interrupt)
            if case in ("R1", "R0", "skipped"):
                s.propose(s.observe(), arm(1002), DESC)
                assert packet(b)[1] == 1002
                rec = endpoint.trace[0]
                if case == "skipped":
                    assert rec["status"] == "late"
                else:
                    assert rec["status"] == "released"
                    assert rec["release_ns"] >= rec["release_visible_ns"] + GUARD_NS
                    assert s.sent[1002]["latest_tick"] == 26
            else:
                with pytest.raises(Withdrawn):
                    s.propose(s.observe(), arm(1002), DESC)
                assert 1002 not in s.sent
                if case == "fence":
                    assert s.revocation["fence_ns"] <= endpoint.trace[0]["release_ns"]
                if case == "protection":
                    assert s.withdrawn[1002]["reason"] == "protected"
            future.result()
        assert len(endpoint.trace) == 1
    finally:
        s.close()
        b.close()


@pytest.mark.parametrize("op", [2, 4])
def test_stop_does_not_enter_timing_gate(op, tmp_path):
    s, b = open_link(tmp_path, scheduler="R0")
    endpoint = PhaseDispatch(s, allocations()[0])
    try:
        cmd = primitive(op, 1002, 1)
        s.decisions.extend([(0, 0, 0, DESC, IDLE), (1, 0, 0, DESC, arm()), (2, 0, 0, DESC, cmd)])
        s._pending = s._pack(cmd)
        s.dispatch_callback = lambda p: p == s._pending
        assert endpoint(s._pending) and not endpoint.trace
    finally:
        s.close()
        b.close()
