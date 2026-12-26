"""Frozen H1 transaction replay. All live-path probes are CPU fixtures."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r35b import b13_policy as audit
from research.r35b.b2.provider import provider
from rua.harness.mobile import IDLE, MobileRequest, MobileTask, decision_step
from rua.harness.receipts import OPS, Withdrawn

REQ = MobileRequest("policy-replay")


def frame(t):
    row = [0.0] * 52
    row[:6] = t, 11.5 + t * 0.01, 11.5 + t * 0.01, 1000 + t * 100, 2, 1
    row[14] = row[48] = 1
    row[8:11] = 0.40, 0.0, 0.55
    row[24:26] = 0.044, 0.044
    row[28] = 15
    row[30:33] = 0.435, 0.0, 0.522
    row[37] = 1
    row[45] = 100
    return tuple(row)


def digest(packet):
    return hashlib.sha256(json.dumps(list(map(float, packet))).encode()).hexdigest()


class Trace:
    """One omitted frame, one uncommitted ARM and a fresh replacement."""

    async_rt = True

    def __init__(self):
        self.rows = []
        self.observed = []
        self.visibility_ns = []
        self.decisions = []
        self.ledger = []
        self.journal = SimpleNamespace(entries=lambda: self.ledger)
        self.sent = {}
        self.revocation = {}
        self.withdrawn = {}

    def propose(self, row, packet, phase):
        t, arrival, selected = self.observed[-1]
        self.decisions.append((t, arrival, selected + 1, phase, packet))
        if packet == IDLE:
            return
        cid = int(packet[1])
        state = "withdrawn" if cid == 1002 else "sent"
        self.ledger.append(
            dict(
                tick=t,
                request=cid,
                op=OPS[int(packet[0])],
                epoch=1,
                state=state,
                owner="direct",
                digest=digest(packet),
            )
        )
        if state == "withdrawn":
            self.withdrawn[cid] = dict(tick=t, epoch=1, reason="arm_busy", owner="direct")
            raise Withdrawn("arm_busy")
        self.sent[cid] = dict(latest_tick=t)


@pytest.fixture
def trial():
    session = Trace()
    task = MobileTask(REQ, session, provider)
    for tick in range(5):
        r = frame(tick)
        arrival = int(r[3]) + 1
        session.rows.append((r, arrival))
        session.visibility_ns.append(arrival + 2)
        if tick != 3:
            session.observed.append((tick, arrival, arrival + 3))
            assert task._advance(r) is None
    return session, task.policy


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("arm", "B1"),
        ("decision", "B"),
        ("skill", "G0"),
        ("station_b_yaw", 0.1),
        ("active_slot_b_xy", [0.420, 0.9]),
        ("slot_b_xy", [0.426, 0.9]),
        ("place_xy", [0.426, 0.9]),
        ("layout", "l_station_90deg"),
        ("slot_shift_tick", 100),
        ("slot_shifted", True),
        ("duration_ticks", 4201),
        ("max_recoveries", 4),
        ("table_b_bounds", (0, 1, 0, 1)),
        ("token", 2),
    ],
)
def test_effective_configuration(field, bad):
    p = provider(REQ)
    assert audit.policy_digest(p, REQ) == audit.POLICY
    setattr(p, field, bad)
    with pytest.raises(ValueError, match="policy_configuration"):
        audit.policy_digest(p, REQ)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("phase", "DONE"),
        ("phase_enter_tick", 7),
        ("cid", 1001),
        ("last_cmd_tick", -1),
        ("carry_lost_ticks", 2),
        ("sub_iters", 1),
        ("grasp_z", 0.53 + 1e-8),
        ("walk_wps", [(0, 1)]),
        ("trace", []),
        ("claimed_success", True),
        ("aborted", True),
        ("recovery_attempts", 1),
    ],
)
def test_full_factory_state(field, bad):
    p = provider(REQ)
    assert audit.initial_digest(p, REQ) == audit.initial_digest(provider(REQ), REQ)
    setattr(p, field, bad)
    with pytest.raises(ValueError, match="initial_state"):
        audit.initial_digest(p, REQ)


def test_actual_transaction_and_new_id(trial):
    session, p = trial
    assert p.sub_iters == 1 and p.last_cmd_tick == 4 and p.cid == 1003
    result = audit.replay(REQ, session, p)
    assert (result["replayed"], result["frames"], result["proposals"]) == (4, 5, 3)
    assert result["rollbacks"] == [dict(tick=2, request=1002, reason="arm_busy")]
    saved = json.loads(json.dumps(p.summary()))
    assert audit.replay_stored(REQ, session, saved) == result
    saved["claimed_success"] = True
    with pytest.raises(ValueError, match="policy_summary"):
        audit.replay_stored(REQ, session, saved)


@pytest.mark.parametrize(
    "fault",
    [
        "early_visibility",
        "missing_observation",
        "absent_rollback",
        "reused_id",
        "resent",
        "forged_digest",
        "phase",
        "command_and_digest",
        "hidden_counter",
        "summary",
        "unresolved",
        "invalid_epoch",
    ],
)
def test_replay_rejects_bad_evidence(trial, fault):
    s, p = trial
    if fault == "early_visibility":
        t, a, _ = s.observed[-1]
        s.observed[-1] = (t, a, a + 1)
    elif fault == "missing_observation":
        del s.observed[1]
    elif fault == "absent_rollback":
        s.withdrawn.clear()
    elif fault == "reused_id":
        s.ledger[-1]["request"] = 1002
    elif fault == "resent":
        s.sent[1002] = dict(latest_tick=3)
    elif fault == "forged_digest":
        s.ledger[0]["digest"] = "0" * 64
    elif fault == "phase":
        s.decisions[1] = (*s.decisions[1][:3], "DONE", IDLE)
    elif fault == "command_and_digest":
        p2 = list(s.decisions[-1][4])
        p2[3] += 0.005
        s.decisions[-1] = (*s.decisions[-1][:4], tuple(p2))
        s.ledger[-1]["digest"] = digest(p2)
    elif fault == "hidden_counter":
        p.sub_iters += 1
    elif fault == "summary":
        p.claimed_success = True
        p.done_tick = 4
    elif fault == "unresolved":
        s.ledger[-1]["state"] = "unknown"
    else:
        s.withdrawn[1002]["epoch"] = 2
    with pytest.raises(ValueError):
        audit.replay(REQ, s, p)


@pytest.mark.parametrize(("tick", "expected"), [(4199, True), (4200, True), (4201, False)])
def test_deadline_with_real_h1_verifier(tick, expected):
    p = provider(REQ)
    p._go("VERIFY_TERMINAL", 4100)
    row = list(frame(tick))
    row[30:32] = REQ.goal_xy
    row[37] = 4
    current, packet = decision_step(p, tuple(row))
    assert not p.claimed_success
    model, checked = audit._decision(p, tuple(row))
    assert model.claimed_success is expected and packet == checked == IDLE
    assert model.summary() == (current or p).summary()


def test_archived_fixed_input_diagnostic():
    path = Path(__file__).resolve().parents[2] / "reports/r35b/b13/policy.json"
    result = json.loads(path.read_text())
    assert result["matched"] and result["g2"] == audit.BASE and result["frozen_h1"] == audit.POLICY
    assert [r["run_id"] for r in result["runs"]] == list(audit.pins())
    assert [sum(r[k] for r in result["runs"]) for k in ("frames", "replayed", "proposals")] == [
        48411,
        47399,
        1132,
    ]
    for r in result["runs"]:
        assert r["first_diff"] is None
        assert r["agent_sha256"] == r["archived_agent_sha256"]
        assert r["policy_sha256"] == r["archived_policy_sha256"]
