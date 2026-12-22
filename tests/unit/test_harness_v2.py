"""The plan fixtures remain read-only test inputs. Never send their labels to the runtime."""

import json
from dataclasses import replace
from io import StringIO
from pathlib import Path

import pytest

from rua.backends.mock import MockBackend
from rua.backends.telemetry import Replay
from rua.core.types import HarnessConfig
from rua.evaluation.paired import paired, rates
from rua.harness.evidence import (
    SCHEMA,
    Event,
    Journal,
    Request,
    admission,
    agent,
    angle,
    confirmed_stop,
    terminal,
)
from rua.harness.runtime import Runtime
from rua.harness.temporal import Contact, progress, released, sustained, world_hold

CASES = Path("outputs/SYS0-R6-WBC-HARNESS/c02/authority/SYS0_R6_CASES.json")


def event(seq=1, mono=1, **changes):
    state = dict(
        protected=False,
        ownership=True,
        payload="empty",
        standing=True,
        transform=True,
        capability="VERIFIED",
        offsets_m=[0, 0.005],
    )
    return Event("e", seq, "fixture", mono, mono, dict(state, **changes))


def api():
    b = Replay(StringIO(""), "e")
    b.prefix.sequence = 8
    b.prefix.wall = 1.05
    return b


def case(f, scenario, path):
    b = api()
    req = Request("e", "1", None, "observe", {}, "1", 1.50)
    db = Journal(path)

    def run(ev, arm=False, q=req):
        return Runtime.execute_evidenced(db, q, b, ev, allow_reread=arm)

    if scenario == "resume":
        return dict(resume=f["schema"] == SCHEMA)
    if scenario == "replay":
        b.stream = StringIO('[1.06,"key","5"]\n')
        assert b.poll(lambda _: True)
        return dict(publishers=b.publishers, native_steps=b.native_steps)

    if scenario == "request":
        if f.get("intent_persisted"):
            assert db.claim(req) is None
            db.db.close()
            db = Journal(path)
            result = run(event())
            assert run(event(), q=replace(req, request="other")) == "RECONCILE"
            return dict(redispatches=len(b.calls), reconcile=result == "RECONCILE")
        assert run(event()).advance
        other = req if f["same_digest"] else replace(req, parameters={"changed": True})
        second = run(event(), q=other)
        return dict(mock_dispatches=len(b.calls), second=second)
    if scenario == "cancel":
        stub = MockBackend()
        seen = []

        def fail():
            raise OSError("step")

        stub.step = fail
        stub.cancel = lambda: seen.append(1)
        Runtime(stub, HarnessConfig()).call("observe", {})
        return dict(mock_cancel_calls=len(seen))
    if scenario == "reach":
        if f.get("ack") == "missing":
            b.step = lambda: None
            result = run(event())
            assert run(event()) == result
            return dict(
                redispatches=len(b.calls) - 1, stop=result.motion_stop, next_motion=result.advance
            )
        if f.get("provider"):
            reason, effect = terminal(
                f["provider"],
                f.get("protection_same_frame", False),
                f.get("outcome_samples", 1) > 0,
                True,
            )
            return dict(
                protection_priority=reason == "PROTECTION",
                effect=effect,
                advance=effect == "VERIFIED",
            )
        limits = f.get("effective_offsets_mm", [f.get("first_knot_error_mm", 2)])
        ev = event(
            transform=f.get("transform") != "unavailable",
            capability=f.get("provider_status", "VERIFIED"),
            offsets_m=[x * 0.001 for x in limits],
        )
        return dict(admit=admission(replace(req, skill="reach"), ev, b.now()) == "OK")
    if scenario == "active_cancel":
        stop = confirmed_stop(f["ack"], "HOLD", f["old_commands_applied_after_ack"], 0.005)
        return dict(stop_verified=stop, advance=stop)
    if scenario == "wait_world_tcp":
        return dict(
            effect=world_hold(
                [0] * 3,
                [(1, [0, 0, 0.001 * f["tcp_drift_mm"]], False)],
                0.001 * f["fixture_tolerance_mm"],
            )
        )
    if scenario == "orientation":
        return dict(angle_rad=angle(f["target_xyzw"], f["actual_xyzw"]))
    if scenario in ("grasp", "lift", "sustained_lift", "release"):
        c = Contact(
            0,
            4.0,
            4.0,
            True,
            True,
            False,
            False,
            0.001 * f.get("object_delta_mm", 20),
            0,
            0.04,
            0.0007,
            0,
        )
        if scenario == "release":
            c = replace(
                c,
                normal_left=0,
                normal_right=0,
                target_left=False,
                target_right=False,
                support=True,
                gap_m=0.081,
            )
            rows = [
                (
                    replace(c, tick=i),
                    0.02 if f["object_dragged_on_retract"] and i == 500 else 0,
                    0,
                    0.04,
                )
                for i in range(501)
            ]
            return dict(verified=released(rows) == "VERIFIED")
        if scenario == "grasp":
            c = replace(
                c,
                target_left=f.get("valid_left", False),
                target_right=f.get("valid_right", False),
                support=f.get("table_support", False),
            )
        if scenario == "lift":
            c = replace(c, support=f["table_support"])
        rows = []
        for n in f.get("valid_intervals_2ms", [500]):
            if rows:
                rows.append(
                    None
                    if f["separator"] == "missing_data"
                    else replace(c, tick=len(rows), slip_m=0.003)
                )
            for _ in range(n + 1):
                rows.append(replace(c, tick=len(rows)))
        rows.extend([rows[-1]] * f.get("duplicate_last_samples", 0))
        good = sustained(rows, lifting=scenario != "grasp") == "VERIFIED"
        return dict(verified=good, grasp_verified=good, lift_verified=good)
    if scenario in ("stale_before_dispatch", "recover"):
        packet = event(mono=0.5, payload=f.get("payload", "empty"))

        def again():
            value = f.get("reread")
            if value == "fresh_after_deadline":
                b.prefix.wall = 1.51
            return event(2, 0.6 if value == "stale" else b.now())

        b.read_again = again
        result = run(packet, f.get("arm", "B") == "B")
        return dict(
            rereads=result.rereads,
            mock_dispatches=len(b.calls),
            escalate=agent(result) == "ESCALATE",
        )
    if scenario == "causality":

        class Trap(dict):
            forbidden = 0

            def __getitem__(self, key):
                if key in ("private", "future"):
                    Trap.forbidden += 1
                return super().__getitem__(key)

        def prefix(d):
            return admission(req, d["now"], 1.05)

        x, y = [prefix(Trap(now=event(), future=i, private=i)) for i in (1, 2)]
        return dict(identical_prefix_decisions=x == y, private_fields_read=Trap.forbidden)
    if scenario == "report":
        return rates([("UNKNOWN", "PASS"), ("PASS", "UNKNOWN")])
    if scenario == "pair":
        a = dict(
            task="obs",
            verification="v",
            deadline=0.5,
            pair=1,
            condition="s",
            provider="x",
            seed=None,
            startup="a",
            scene="empty",
        )
        return dict(eligible_pair=paired(a, dict(a, deadline=0.6)))
    if scenario == "finalize":
        from contextlib import contextmanager

        from rua.evaluation.paired import finalize

        lock = []

        @contextmanager
        def owned():
            lock.append(True)
            try:
                yield
            finally:
                lock.pop()

        output = path.parent / "out.json"
        partial = path.parent / "log"
        partial.write_text("failure\npartial")
        finalize(owned, partial, output, f["blocked"])
        return dict(
            preserve_failures=partial.read_text() == "failure\npartial",
            write_report=output.exists()
            and json.loads(output.read_text())["blocked"] == f["blocked"],
            release_owned_locks=not lock,
        )
    raise AssertionError(scenario)


@pytest.mark.parametrize(
    "row",
    json.loads(CASES.read_text())["cases"] if CASES.exists() else [],
    ids=lambda d: d["id"] if isinstance(d, dict) else "",
)
def test_plan_case(row, tmp_path):
    result = case(row["fixture"], row["scenario"], tmp_path / "calls")
    for key, expected in row["expect"].items():
        assert result[key] == expected


def test_stagnation():
    assert progress([(i, 0.013, False) for i in range(4)], 0.002) == "NO_PROGRESS"
    assert progress([(1, 0.001, False), (2, 0.001, True)], 0.002) == "SAFETY_STOP"


def test_reject_double_dispatch_at_stop(tmp_path):
    j = Journal(tmp_path / "events.db")
    q = Request("e", "1", None, "observe", {}, "1", 1.5)
    b = api()
    b.step = lambda: ("COMPLETED", event(protected=True))
    r = Runtime.execute_evidenced(j, q, b, event())
    assert r.reason == "PROTECTION" and not r.advance
    assert j.claim(replace(q, request="2")) == "RECONCILE"
    j.db.close()
