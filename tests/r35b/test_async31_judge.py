"""CPU synthetic traces in pytest temporary directories. No SDK, plant or simulation."""

import csv
import itertools
import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from research.r35b import b13_terminal, settle
from research.r35b.async31 import judge as j
from research.r35b.b2.provider import provider
from research.r35b.b13_gates import gate_evidence
from rua.backends import system0
from rua.harness import receipts
from rua.harness.mobile import MobileRequest, MobileTask, TaskResult
from rua.harness.receipts import Withdrawn

from .test_arbitration import arm, open_link, packet, publish, sample
from .test_b13_gates import link
from .test_b13_policy import frame

REVIEW = dict(execution_sha="a" * 40, config_sha256="b" * 64)


@pytest.fixture(autouse=True)
def synthetic_clocks(monkeypatch):
    # Keep these CPU orderings independent of GC, host load, and runner pause.
    clock = SimpleNamespace(monotonic_ns=itertools.count(2_000_000, 10_000).__next__)
    monkeypatch.setattr(system0, "time", clock)
    monkeypatch.setattr(receipts, "time", clock)


def _save(folder, name, record):
    (folder / name).write_text(json.dumps(record, allow_nan=False))


def _seal(folder):
    _save(
        folder,
        "hashes.json",
        {p.name: j.digest(p) for p in folder.iterdir() if p.name != "hashes.json"},
    )


def _feed(t):
    f = list(frame(t))
    f[17] = 0.28
    f[7] = float(t == 3)
    return tuple(f)


def _raw(folder, s, *, busy):
    """First five policy ticks. Values are synthetic and do not imply delivery."""
    events = []
    for _, _, _, _, p in s.decisions:
        cid = int(p[1])
        if cid not in s.sent:
            continue
        w = s.sent[cid]
        t = w["latest_tick"]
        k = j.ORIGIN + 5 * t
        what = "grip" if p[0] == 3 else "busy" if busy else "submit"
        events.append([t, k, k * 0.002, w["end_ns"] + 1, what, cid, 1, *p[3:8]])
    with (folder / "events.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerows([j.truth.EVENTS, *events])
    points = {e[1]: e for e in events if e[4] == "submit"}
    with (folder / "markers.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerows([j.truth.MARKERS, [j.ORIGIN, 0, "origin"]])
        for k in points:
            writer.writerow([k, 0, "intent"])
        writer.writerow(["END", 0, "simulation_end"])
    n = j.ORIGIN + 25 if busy else j.END + 5
    with (folder / "states.bin").open("wb") as raw:
        for k in range(n):
            r = [0.0] * 64
            r[:5] = k, k * 0.002, 2, 0, 15
            f = _feed(max(0, (k - j.ORIGIN) // 5))
            if k >= j.ORIGIN and k % 5 == 0:
                r[1] = f[1]
            r[8:11] = f[15:18]
            r[15:18] = f[8:11]
            r[45:47] = (0.044, 0.044)
            r[49:52] = f[30:33]
            r[52:56] = f[48:52]
            r[61] = 1
            raw.write(j.truth.STATE.pack(*r))
    with (folder / "ticks.bin").open("wb") as raw:
        for i in range(n * 2 // 5):
            k = i * 5 // 2
            d = [0.0] * 24
            d[:4] = k, i, 0, 1
            if k in points:
                sec = _feed((k - j.ORIGIN) // 5)[1]
                d[5:9] = sec, 51, sec, sec + points[k][10]
            raw.write(j.truth.DRIVE.pack(*d))
    with (folder / "feed.bin").open("wb") as f:
        for r, ns in s.rows:
            f.write(settle.FEED.pack(*r, ns))
    with (folder / "policy.bin").open("wb") as raw, (folder / "decisions.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(["tick", "arrival_ns", "decision_ns", "phase"])
        for tick, arrival, decision, phase, p in s.decisions:
            writer.writerow([tick, arrival, decision, phase])
            raw.write(settle.COMMAND.pack(*p))


def _fixture(tmp_path, busy, *, lost=False):
    plan = j.load(j.MATRIX)
    cell = plan["cells"][0 if busy else 1]
    run = cell["run_id"]
    folder = tmp_path / run
    folder.mkdir()
    (folder / "disturbances.txt").write_text(j.INIT + "\n")
    _save(
        folder,
        "inputs.json",
        dict(
            **cell,
            **{"sha": REVIEW["execution_sha"], "config_sha256": REVIEW["config_sha256"]},
            assets=plan["assets"],
            cache=j.load(j.G2)["private_cache_before_launch"],
            family="F1",
            seed=0,
            obs_mode="oracle",
            async_rt=True,
            dirty=False,
            judge=j.TRUTH_SHA,
            matrix_sha256=j.MATRIX_SHA,
            dist=j.digest(folder / "disturbances.txt"),
        ),
    )
    s, peer = open_link(folder, scheduler=cell["scheduler"])
    try:
        req = MobileRequest(run)
        task = MobileTask(req, s, provider)
        initial = settle.initial_digest(task.policy, req)
        s.bind(run)
        if lost:
            write = s._write

            def missing_ack(payload):
                assert write(payload)
                raise TimeoutError("synthetic loss after send")

            s._write = missing_ack
        # t=3 becomes visible just before the write at t=2, and is reused as
        # the next policy observation. R0 sends. R1 must consume the vetoed ID.
        for t in [0, 1, 2, 3, 4] if busy else [0, 1, 2, 3, 4, 4200]:
            if t != 3:
                publish(s, peer, _feed(t))
            s._wait_before_write = (
                (lambda: publish(s, peer, _feed(3))) if t == 2 else (lambda: None)
            )
            count = len(s.sent)
            if lost:
                with pytest.raises(TimeoutError):
                    task._advance(s.observe())
                packet(peer)
                break
            assert task._advance(s.observe()) is None
            if len(s.sent) != count:
                packet(peer)
        peer.close()
        s.thread.join(3)
        assert s.peer_eof
        _raw(folder, s, busy=busy)
        score = j.truth.score(folder, j.GOAL)
        assert score["safe"] and score["control_ok"] and not score["physical_window_42"]
        bind = dict(
            pid=13,
            task_id=run,
            run_id=run,
            owner="direct",
            transport="direct",
            transport_id=s.session_id,
            session_id=s.session_id,
            policy="H1+G1",
            policy_sha256=settle.POLICY,
            common_sha256=settle.COMMON,
            plant_sha256=settle.PLANT,
            origin_step=j.ORIGIN,
            request_sha256=j.sha(settle.canonical(asdict(req))),
            goal_sha256=score["goal_sha256"],
            protocol="B1.3-v1/R34",
            scheduler=s.scheduler,
            delay_ms=0,
            async_rt=True,
            judge_sha256=j.TRUTH_SHA,
            initial_sha256=initial,
        )
        _save(folder, "start.json", dict(pid=13, ns=1_000_000, run_id=run))
        (folder / "binding.json").write_bytes(settle.canonical(bind))
        _save(folder, "gate_evidence.json", gate_evidence(s))
        runtime = {} if lost else settle.verify_runtime(req, s, task.policy, bind, None)
        ledger, extra = s.journal.reconcile(score["applications"])
        states, _, events = j.truth._records(folder)
        frames = settle.match_rows(states, s.rows, j.ORIGIN)
        receipt = None
        try:
            receipt = settle.chain(s, bind, score, events, frames)
            reason = "unverified_delivery"
        except ValueError as exc:
            assert busy and (lost or str(exc).startswith("explicit_rejection:"))
            reason = "TimeoutError" if lost else str(exc)
        result = (
            TaskResult(run, "unknown", reason)
            if busy
            else TaskResult(run, "failed", reason, None, False)
        )
        sources = {k: j.digest(folder / k) for k in (*settle.RAW, "binding.json")}
        sources.update(
            feed=j.digest(folder / "feed.bin"), decisions=j.sha(settle.canonical(s.decisions))
        )
        if lost:
            sources = {}
        trace = dict(
            ledger=s.journal.entries(),
            sent=s.sent,
            withdrawn=s.withdrawn,
            xr={},
            revocation={},
            applications=[] if lost else score["applications"],
        )
        online = asdict(
            TaskResult(run, "unknown", "TimeoutError" if lost else "eof_pending_evidence")
        )
        forensic = dict(
            eof=True,
            online=online,
            sha256=j.sha(settle.canonical(trace)),
            pending=[1001] if lost else [],
            withdrawn=list(s.withdrawn),
            rejected=[[a["id"], a["event"]] for a in score["applications"] if not a["accepted"]],
        )
        final = dict(
            binding=bind,
            sources=sources,
            exit_code=0,
            receipt_digest=receipt,
            forensic=forensic,
            admission=s.checks,
            withdrawals=s.withdrawn,
            runtime=runtime,
            **asdict(result),
        )
        b13_terminal.archive(folder, final, result)
        data = dict(
            run_id=run,
            errors=[],
            online=online,
            trace=task.trace,
            extra=extra,
            exit_code=0,
            task=asdict(result),
            agent=task.policy.summary(),
            started=True,
            score=score,
            sent=s.sent,
            withdrawn=s.withdrawn,
            xr={},
            revocation={},
            ledger=ledger,
            feed=len(s.rows),
            decisions=len(s.decisions),
            receipts_ok=bool(receipt),
        )
        _save(folder, "result.json", data)
    finally:
        peer.close()
        s.close()
    _seal(folder)
    return folder, cell


@pytest.mark.parametrize("busy", [True, False])
def test_real_journal_replay_synthetic_short_trace(tmp_path, busy):
    folder, cell = _fixture(tmp_path, busy)
    outcome = j.audit(folder, cell, REVIEW)
    assert not outcome["full_acceptance"] and outcome["physical_window_42"] is (
        None if busy else False
    )
    assert outcome["validated"] and not outcome["red_lines"] and not outcome["unresolved"]
    assert outcome["terminal_busy_count"] == int(busy)
    assert outcome["inferred"] == 1 and outcome["drive"] == int(not busy)
    assert outcome["withdrawals"] == outcome["effective_replacements"] == int(not busy)
    assert outcome["busy_per_ARM_proposal"] == (1 if busy else 0)
    assert not outcome["decision_skips"] and outcome["skipped_frames"] == (0 if busy else 4195)
    cmd = outcome["commands"][1]
    assert cmd["vote"]["r0"] == "allow" and cmd["vote"]["r1"] == "arm_busy"
    assert cmd["vote"]["latest_tick"] == cmd["next_decision_tick"] == 3
    if not busy:
        assert cmd["next_id"] == 1003 and cmd["rollback"]["request"] == 1002
        assert cmd["application"] is None and cmd["send"] is None
        assert outcome["delay_distributions_by_clock"]["send_rx_ms"]["missing"] == 1
    else:
        assert cmd["application"]["event"] == "busy" and cmd["rollback"] is None


@pytest.mark.parametrize(
    "fault", ["hash", "asset", "review", "receipt", "vote", "terminal", "owner", "rollback"]
)
def test_resealed_corrupt_archive_cannot_pass(tmp_path, fault):
    folder, cell = _fixture(tmp_path, True)
    inputs = j.load(folder / "inputs.json")
    data = j.load(folder / "result.json")
    if fault == "hash":
        (folder / "states.bin").write_bytes(b"")
    elif fault == "asset":
        inputs["assets"]["testbed34"] = "0" * 64
        _save(folder, "inputs.json", inputs)
    elif fault == "review":
        inputs["config_sha256"] = "9" * 64
        _save(folder, "inputs.json", inputs)
    elif fault == "vote":
        raw = j.load(folder / "gate_evidence.json")
        raw["checks"]["1002"]["r1"] = "allow"
        _save(folder, "gate_evidence.json", raw)
    elif fault == "terminal":
        raw = j.load(folder / "settlement.json")
        raw["task_id"] = "other"
        _save(folder, "settlement.json", raw)
    else:
        if fault == "receipt":
            data["ledger"][1]["received"] = True
        elif fault == "owner":
            data["ledger"][1]["owner"] = "retired"
        else:
            data["withdrawn"]["1002"] = {"reason": "arm_busy"}
        _save(folder, "result.json", data)
    if fault != "hash":
        _seal(folder)
    with pytest.raises(ValueError):
        j.audit(folder, cell, REVIEW)


def test_ack_loss_with_true_application_is_unresolved(tmp_path):
    folder, cell = _fixture(tmp_path, True, lost=True)
    result = j.audit(folder, cell, REVIEW)
    assert result["unresolved"] == 1 and result["pending"] == [1001]
    assert result["timeouts"] == 1 and result["inferred"] == 1
    assert not result["validated"] and not result["full_acceptance"]
    assert result["commands"][0]["disposition"] == "received"


def _states():
    # No trajectory is created. Only the two test windows are populated.
    rows = [[0.0] * 64] * (j.END + 1)
    rows[j.ORIGIN] = [0.0] * 64
    rows[j.ORIGIN][59] = 3
    rows[j.ORIGIN][51] = 0.58
    for i in range(j.END - 201, j.END + 1):
        r = [0.0] * 64
        r[0] = i
        r[61] = 4
        r[49:51] = j.GOAL
        rows[i] = r
    return rows


@pytest.mark.parametrize("field,value", [(59, 1), (61, 1), (49, 0.441), (56, 0.015)])
def test_two_distinct_100_sample_windows(field, value):
    rows = _states()
    assert j._window(rows, j.END)
    rows[j.END][field] = value
    assert j._window(rows, j.END)
    rows[j.END - 101][field] = value
    assert not j._window(rows, j.END - 100) and j._window(rows, j.END)
    rows[j.END - 100][field] = value
    assert not j._window(rows, j.END)
    assert j._window(rows[: j.END - 1], j.END) is None


def test_lift_must_be_simultaneous_and_prior():
    states = _states()
    states[j.ORIGIN][59] = 0
    states[j.ORIGIN + 1] = [0.0] * 64
    states[j.ORIGIN + 1][59] = 3
    assert j._window(states, j.END) is False
    states[j.ORIGIN + 1][51] = 0.58
    states[j.ORIGIN + 1][61] = 1
    assert not j._window(states, j.END)
    states[j.ORIGIN + 1][61] = 0
    assert j._window(states, j.END)


@pytest.mark.parametrize(
    "tick,write,rx,apply,expected",
    [
        (4199, 4199, 4199, 4199, []),
        (4199, 4199, 4200, 4200, ["receipt", "application"]),
        (4199, 4199, 4199, 4200, ["application"]),
        (4199, 4200, 4200, 4201, ["write", "receipt", "application"]),
        (4200, 4200, 4200, 4201, ["proposal", "write", "receipt", "application"]),
    ],
)
def test_independent_motion_deadlines(tick, write, rx, apply, expected):
    v = dict(proposal_tick=tick, latest_tick=write, op=1)
    app = dict(step=j.ORIGIN + 5 * rx, apply_step=j.ORIGIN + 5 * apply)
    assert j._late(v, {"latest_tick": write}, app) == expected
    assert j._late(dict(v, op=2), {"latest_tick": write}, app) == []


@pytest.mark.parametrize(
    "claim,receipt,safe,visible,accept",
    [
        (4200, True, True, True, True),
        (4199, True, True, True, True),
        (4201, True, True, True, False),
        (4200, True, True, False, False),
        (4199, False, True, True, False),
        (4199, True, False, True, False),
    ],
)
def test_full_verdict_depends_on_all_layers(claim, receipt, safe, visible, accept):
    f = list(frame(0))
    f[36], f[37], f[32] = 3, 0, 0.58
    s = SimpleNamespace(
        rows=[(f, 0)],
        decisions=[],
        terminal_cause="EOFError",
        revocation={},
        observed=[(0, 0, 0), (claim, 1, 2)] if visible else [],
    )
    data = dict(
        agent=dict(claimed_success=True, done_tick=claim, aborted=False),
        task=dict(claim_tick=claim, effect_verified=True, status="verified", reason="delivery"),
        receipts_ok=receipt,
        exit_code=0,
    )
    physical = dict(
        origin_step=j.ORIGIN,
        safe=safe,
        at42=True,
        control_ok=True,
        clean_end=True,
        task_path_m=1.0,
        safety_stop=not safe,
    )
    rows = [
        dict(
            op=1,
            level="drive",
            vote={"state": "sent"},
            late=[],
            disposition="received",
            unresolved=False,
            redecision=False,
            conflict_withdrawal=False,
            effective_replacement=False,
            clocks_ms={},
            xr=None,
        )
    ]
    out = j._metrics(
        s, data, _states(), physical, {"withdrawn": 0, "gaps": 0}, rows, validated=True
    )
    assert out["full_acceptance"] is accept
    assert ("false_verified" in out["red_lines"]) is not accept


def test_stationary_unseen_and_revoked_interleaving(tmp_path):
    with link(tmp_path) as (s, peer):
        s.propose(s.observe(), arm(), "first")
        packet(peer)
        publish(s, peer, sample(2, active=10))
        with pytest.raises(Withdrawn, match="selection_unobserved"):
            s.propose(s.observe(), arm(1002), "second")
        publish(s, peer, sample(4, active=1001))
        s._wait_before_write = s.request_fence
        with pytest.raises(Withdrawn, match="owner_fenced"):
            s.propose(s.observe(), arm(1003), "stop")
        ledger, _ = s.journal.reconcile([])
        gates, rows = j._commands(s, ledger, [], [], None)
        assert gates["gaps"] == 2 and gates["withdrawn"] == 2
        assert rows[1]["conflict_withdrawal"] and not rows[2]["conflict_withdrawal"]
        assert not any(r["effective_replacement"] for r in rows)
        with pytest.raises(ValueError, match="unsent"):
            j._commands(s, ledger, [{"id": 1002}], [{"id": 1002}], None)
        with pytest.raises(ValueError, match="rollback"):
            j._commands(s, ledger, [], [], [])


def test_xr_local_withdrawal_is_not_commands_sent():
    s = SimpleNamespace(host=SimpleNamespace(evidence={"session": "abc"}))
    v = dict(
        cid=1002,
        op=1,
        epoch=1,
        owner="generation",
        packet_sha256="STAMP",
        reason="arm_busy",
        state="withdrawn",
        permit_ns=10,
        wait_start_ns=23,
        gate_ns=24,
    )
    rpc = dict(
        cid=1002,
        request_id="r35b-abc-1002",
        epoch=1,
        owner="generation",
        attempted=True,
        correlated=True,
        tool="move",
        payload_sha256="STAMP",
        terminal="succeeded",
        err_code="",
        states=["running", "succeeded"],
        sent=False,
        local_veto="arm_busy",
        completion="withdrawn",
        start_ns=15,
        dispatch_ns=22,
        send_end_ns=25,
        end_ns=26,
    )
    j._xr_check(s, rpc, v, {})
    for key, value in [
        ("completion", "commands_sent"),
        ("sent", True),
        ("local_veto", "stance"),
        ("owner", "old"),
        ("request_id", "foreign"),
        ("states", ["succeeded"]),
    ]:
        with pytest.raises(ValueError, match="XR"):
            j._xr_check(s, {**rpc, key: value}, v, {})


def test_protection_during_delay_is_a_veto_not_a_write(tmp_path):
    with link(tmp_path) as (s, peer):
        row = s.observe()
        s._wait_before_write = lambda: publish(s, peer, sample(2, change=(29, 1)))
        with pytest.raises(Withdrawn, match="protected"):
            s.propose(row, arm(), "safety")
        ledger, _ = s.journal.reconcile([])
        gates, rows = j._commands(s, ledger, [], [], None)
        assert gates["withdrawn"] == 1 and rows[0]["vote"]["reason"] == "protected"
        assert not rows[0]["effective_replacement"] and not rows[0]["send"]
    event = dict(id=0, event="safety_stop:base_height_violation")
    phy = dict(applications=[event], safety_stop=True)
    assert j._command_events(phy, [event], [0]) == ([], [], [event])
    with pytest.raises(ValueError, match="unowned"):
        j._command_events(phy, [dict(event, id=1001)], [0])
