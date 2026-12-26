"""CPU boundary tests. Only the OS/plant witnesses are synthetic in these fixtures."""

import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from rua.backends.system0 import System0Session
from rua.harness.mobile import MobileRequest, MobileTask, primitive
from rua.harness.receipts import Journal, Unresolved


@pytest.fixture
def mod(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from research.r35b import settle

    return settle


class Channel:
    def settimeout(self, _):
        pass


class Provider:
    def __init__(self, _):
        pass

    def summary(self):
        return dict(claimed_success=True, done_tick=50, aborted=False)


@pytest.fixture
def example(mod, tmp_path, monkeypatch):
    request = MobileRequest(tmp_path.name)
    session = System0Session(Channel(), 1, tmp_path)
    task = MobileTask(request, session, Provider)
    proc = NS(pid=123, returncode=0, poll=lambda: 0)
    rec = dict(
        task_id=request.task_id,
        run_id=request.task_id,
        session_id=session.session_id,
        transport="direct",
        owner="direct",
        pid=proc.pid,
        policy_sha256=mod.POLICY,
        goal_sha256="target",
        async_rt=False,
        scheduler="R0",
        delay_ms=0,
        origin_step=mod.ORIGIN,
        protocol="B1.1-v1/R34",
        request_sha256=mod.digest(mod.canonical(asdict(request))),
        judge_sha256=mod.checksum(Path(mod.judge.__file__)),
    )
    monkeypatch.setattr(mod, "binding", lambda *args: rec)
    monkeypatch.setattr(mod, "policy_digest", lambda *args: mod.POLICY)
    # The separate B1.3 replay suites test the full provider and visibility streams.
    monkeypatch.setattr(mod, "verify_runtime", lambda *_: {"fixture": True})
    control = mod.SupervisedRun(task, proc)
    session.bind(request.task_id)
    session.peer_eof = True
    task.running = True
    task.airborne = True
    task._observed_claim = 50
    task._set("unknown", "eof_pending_evidence")
    row = [0.0] * 64
    row[1] = 11.5
    row[49:51] = request.goal_xy
    row[61] = 4
    states = []
    for i in range(mod.ORIGIN + mod.LIMIT):
        sample = list(row)
        sample[0] = i
        sample[1] = 0.002 * i
        states.append(sample)
    states[mod.ORIGIN + 100][59] = 3
    states[mod.ORIGIN + 100][61] = 0
    states[mod.ORIGIN + 100][51] = 0.61
    packet = primitive(1, 1001, 1, (0.02, 0, 0), 0.45)
    for t in (0, 50):
        frame = [0.0] * 52
        frame[:6] = [t, 11.5 + t * 0.01, 11.5 + t * 0.01, t + 1, 2, 1]
        frame[30:32] = request.goal_xy
        frame[37] = 4
        session.rows.append((tuple(frame), t + 2))
        session.decisions.append(
            (
                t,
                t + 2,
                t + 3,
                "DONE" if t else "LIFT",
                mod.COMMAND.unpack(bytes(96)) if t else packet,
            )
        )
    entry = dict(
        session=session.session_id,
        request=1001,
        owner="direct",
        epoch=1,
        op="submit",
        tick=0,
        digest=mod.digest(json.dumps(list(map(float, packet))).encode()),
        pending_ns=5,
        terminal_ns=8,
        state="sent",
    )
    journal = [entry]
    monkeypatch.setattr(Journal, "entries", lambda _: journal)
    session.sent = {1001: dict(send_ns=6, end_ns=7, latest_tick=0)}
    application = dict(
        id=1001,
        event="submit",
        accepted=True,
        epoch=1,
        mono_ns=9,
        tick=0,
        step=mod.ORIGIN,
        level="drive",
        apply_step=mod.ORIGIN,
    )
    event = dict(id="1001", event="submit", dx=".02", dy="0", dz="0", dur=".45")
    physical = dict(
        applications=[application],
        safe=True,
        clean_end=True,
        at42=True,
        control_ok=True,
        goal_sha256="target",
        origin_step=mod.ORIGIN,
        dual_lift_step=mod.ORIGIN + 100,
        post_cutoff_actions=0,
        safety_stop=False,
        hold_step=None,
    )
    for name in mod.RAW:
        (tmp_path / name).write_bytes(b"cpu")
    monkeypatch.setattr(mod.judge, "_markers", lambda _: (None, None, [], True, []))
    monkeypatch.setattr(mod.judge, "_records", lambda _: (list(map(tuple, states)), [], [event]))
    monkeypatch.setattr(mod.judge, "score", lambda *_: physical)
    yield NS(
        s=session,
        t=task,
        c=control,
        p=proc,
        score=physical,
        entry=entry,
        journal=journal,
        app=application,
        states=states,
        folder=tmp_path,
    )
    session.journal.close()


def test_bound_positive_and_finality(example):
    x = example
    assert x.t.reconcile().status == "unknown"
    assert x.c.finish().verified
    x.p.returncode = 2
    assert x.c.finish() is x.t.query() and x.t.query().verified
    with pytest.raises(Unresolved):
        x.t._enrol(object())


@pytest.mark.parametrize(
    "change",
    [
        "other_task",
        "goal",
        "session",
        "wrong_process",
        "epoch",
        "order",
        "digest",
        "empty",
        "duplicate",
        "unknown",
        "missing_end",
        "holdout",
        "early",
        "safety",
        "eof",
        "late_application",
        "tail_action",
        "revoked",
        "origin",
        "missing_step",
        "control",
        "owner",
        "unbound_source",
        "goal_change",
        "bad_exit",
    ],
)
def test_wrong_evidence_never_grants_success(example, mod, change):
    x = example
    if change == "other_task":
        x.s.task_id = "alien"
    elif change == "goal":
        x.score["goal_sha256"] = "alien"
    elif change == "goal_change":
        x.t.request = MobileRequest(x.t.request.task_id, goal_xy=(0.6, 0.85))
    elif change == "session":
        x.s.session_id = "alien"
    elif change == "wrong_process":
        x.p.pid += 1
    elif change == "epoch":
        x.app["epoch"] = 0
    elif change == "order":
        x.s.decisions.reverse()
    elif change == "digest":
        x.entry["digest"] = "alien"
    elif change == "empty":
        x.journal.clear()
    elif change == "duplicate":
        x.score["applications"].append(x.app)
    elif change == "unknown":
        x.entry["state"] = "unknown"
    elif change == "missing_end":
        x.score["clean_end"] = False
    elif change == "holdout":
        x.states.pop()
    elif change == "early":
        x.states[mod.ORIGIN + 249][56] = 0.015
    elif change == "safety":
        x.score["safety_stop"] = True
    elif change == "eof":
        x.s.peer_eof = False
    elif change == "late_application":
        x.app["apply_step"] = mod.ORIGIN + 21000
    elif change == "tail_action":
        x.score["post_cutoff_actions"] = 1
    elif change == "revoked":
        x.s.revocation = dict(old_owner="direct", new_owner="second", denied_id=1001, fence_ns=4)
    elif change == "origin":
        x.score["origin_step"] += 1
    elif change == "missing_step":
        x.states[mod.ORIGIN + 234][0] += 1
    elif change == "control":
        x.score["control_ok"] = False
    elif change == "owner":
        x.entry["owner"] = "alien"
    elif change == "unbound_source":
        (x.folder / "binding.json").write_text("{}")
    elif change == "bad_exit":
        x.p.returncode = 1
    result = x.c.finish()
    assert not result.verified
    if change == "safety":
        assert result.status == "safety"
    if change in ("early", "bad_exit"):
        assert result.status == "failed"
    assert x.c.finish() == result


def test_unauthenticated_session_cannot_enrol(mod, tmp_path):
    s = System0Session(Channel(), 1, tmp_path)
    t = MobileTask(MobileRequest(tmp_path.name), s, Provider)
    with pytest.raises(ValueError, match="untrusted_endpoint"):
        mod.SupervisedRun(t, NS(pid=1))


@pytest.mark.parametrize(
    "mode,status",
    [
        ("normal", "verified"),
        ("unconfirmed", "unknown"),
        ("io", "unknown"),
        ("exit", "failed"),
        ("prior_failure", "failed"),
        ("protect", "safety"),
        ("vetoed", "unknown"),
        ("disk", "unknown"),
        ("lost_receipt", "unknown"),
        ("busy", "unknown"),
    ],
)
def test_b13_terminal_commit(example, monkeypatch, mode, status):
    from research.r35b import b13_terminal as store

    x = example
    if mode == "io":
        x.t._set("unknown", "OSError")
    if mode == "unconfirmed":
        x.s.peer_eof = False
    if mode == "exit":
        x.p.returncode = 1
    if mode in ("prior_failure", "protect"):
        x.t._set("failed", "earlier", False)
    if mode == "protect":
        x.p.returncode = 2
    if mode == "vetoed":
        x.entry["state"] = "withdrawn"
        x.s.withdrawn = {1001: dict(reason="arm_busy")}
    if mode == "lost_receipt":
        x.entry["state"] = "unknown"
    if mode == "busy":
        x.app.update(event="busy", accepted=False)
    if mode == "disk":
        original = store._put

        def deny(path, data):
            if path.name == "settlement.json":
                raise OSError("simulated failure before terminal commit")
            return original(path, data)

        monkeypatch.setattr(store, "_put", deny)
    decision = x.c.finish()
    assert decision.status == status and x.t.query() is x.c.finish() is decision
    assert store.read_terminal(x.folder, x.t.request.task_id, x.s.session_id) == decision
    assert not store.read_terminal(x.folder, "forged", x.s.session_id).verified
    assert not store.read_terminal(x.folder, x.t.request.task_id, "alien").verified
    if mode == "disk":
        assert not (x.folder / "settlement.json").exists()
        assert decision.reason == "archive_failure"
    else:
        final = json.loads((x.folder / "settlement.json").read_text())
        assert all(final[k] == v for k, v in asdict(decision).items())
        assert len(final["forensic"]["sha256"]) == 64
        if mode == "lost_receipt":
            assert final["forensic"]["pending"] == [1001]
        if mode == "busy":
            assert final["forensic"]["rejected"] == [[1001, "busy"]]
        if mode == "vetoed":
            assert final["forensic"]["withdrawn"] == [1001]
        if mode == "normal":
            final.update(task_id="foreign")
            (x.folder / "settlement.json").write_text(json.dumps(final))
            assert not store.read_terminal(x.folder, x.t.request.task_id, x.s.session_id).verified


@pytest.mark.parametrize(
    "receipt,application,valid", [(4199, 4199, True), (4199, 4200, False), (4200, 4200, False)]
)
def test_b13_late_receipt_or_physical_use(example, mod, receipt, application, valid):
    x = example
    r, *_ = x.s.rows[0]
    r = list(r)
    r[0] = 4199
    x.s.decisions = [(4199, *x.s.decisions[0][1:])]
    x.entry["tick"] = 4199
    x.s.sent[1001]["latest_tick"] = 4199
    x.app.update(
        tick=receipt, step=mod.ORIGIN + receipt * 5, apply_step=mod.ORIGIN + application * 5
    )

    def test():
        return mod.chain(
            x.s,
            json.loads(x.c._binding),
            x.score,
            [dict(id="1001", event="submit", dx=".02", dy="0", dz="0", dur=".45")],
            {4199: (tuple(r), 2)},
        )

    if valid:
        assert len(test()) == 64
    else:
        with pytest.raises(ValueError, match="late_"):
            test()
