"""Synthetic locks, receipts, watchdog and faults. Never access the host spent file."""

import json
import os
import runpy
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r35b import driver13
from research.r36_joint import host, island, launch, night, watch
from research.r36_joint.closeout import normal_refusal
from research.r36b.g1 import authority, grade
from scripts import r36_j1_gate as gate

fcntl = pytest.importorskip("fcntl")


def relative():
    now = datetime.now(UTC)
    return {
        k: (now + timedelta(seconds=v)).isoformat()
        for k, v in dict(
            not_before=-500,
            latest_batch_start=3600,
            last_new_cell_before=15700,
            simulation_stop_by=16000,
            freeze_work_by=17200,
        ).items()
    }


def test_time_crossing_midnight(monkeypatch):
    times = dict(
        not_before="2026-12-26T22:30:00+08:00",
        latest_batch_start="2026-12-27T01:15:00+08:00",
        last_new_cell_before="2026-12-27T04:25:00+08:00",
        simulation_stop_by="2026-12-27T04:30:00+08:00",
        freeze_work_by="2026-12-27T04:50:00+08:00",
    )
    base = datetime.fromisoformat("2026-12-26T23:59:59+08:00").timestamp()
    t = 0
    monkeypatch.setattr(watch, "clocks", lambda: (base + t, 5 + t, 70 + t))
    w = watch.Horizon(times)
    w.admit()
    t = 2
    w.before(1)
    t = w.t["latest_batch_start"] - base + 1
    with pytest.raises(ValueError, match="first"):
        w.before(1)
    w.before(2)
    t = w.t["last_new_cell_before"] - base
    with pytest.raises(ValueError, match="cell deadline"):
        w.before(160)
    w.first_due = False
    w.cutoff = 99999
    t = w.t["simulation_stop_by"] - base - 40
    with pytest.raises(ValueError, match="shutdown"):
        w.check()
    t -= 0.001
    with pytest.raises(ValueError, match="rollback"):
        w.now()


def test_drift_earliest_clock(monkeypatch):
    times = relative()
    t = 100
    anchor = datetime.now(UTC).timestamp()
    monkeypatch.setattr(watch, "clocks", lambda: (anchor + t - 100, t, t))
    w = watch.Horizon(times)
    t = 101
    monkeypatch.setattr(watch, "clocks", lambda: (anchor + 1, 101, 106))
    with pytest.raises(ValueError, match="drift"):
        w.now()
    t = w.t["last_new_cell_before"] - anchor
    monkeypatch.setattr(watch, "clocks", lambda: (anchor + t - 1.4, t + 100, t + 100))
    with pytest.raises(ValueError, match="deadline"):
        w.before(42)


@pytest.mark.skipif(not hasattr(os, "pidfd_open"), reason="Linux parent-death test")
def test_real_watchdog_hang(tmp_path):
    script = """
import sys,os,time,signal,fcntl,json
from pathlib import Path
from research.r36_joint import watch,island
times=json.loads(sys.argv[1])
island.old.LOCK=Path(sys.argv[2])
watch.CELL_LIMIT=.16
watch.INTERRUPT=.2
watch.FORCE=.45
def hung(c):
    with island.old.LOCK.open("xb") as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        c.progress("begin",1,f.fileno())
        c.progress("spawn",1,f.fileno())
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        while True:
            if c.cancelled():
                (island.old.LOCK.parent/"saw-stop").touch()
            time.sleep(.03)
assert watch.supervise(times,hung) is False
assert (island.old.LOCK.parent/"saw-stop").exists()
with island.old.LOCK.open("rb") as f:
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
"""
    p = subprocess.run(
        [sys.executable, "-B", "-c", script, json.dumps(relative()), str(tmp_path / "lock")],
        capture_output=True,
        timeout=15,
        env=dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1"),
        check=True,
    )
    assert b"stalled coordinator" in p.stdout


def test_lock_replacement_stops_monitor(tmp_path, monkeypatch):
    other = tmp_path / "local"
    monkeypatch.setattr(island.old, "LOCK", other)
    with other.open("xb") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        ident = [other.stat().st_dev, other.stat().st_ino]
        watch._locked(ident)
        fcntl.flock(f, fcntl.LOCK_UN)
        with pytest.raises(RuntimeError):
            watch._locked(ident)
        with pytest.raises(ValueError):
            watch._locked([0, 0])


def test_evidence_thresholds_and_remote():
    groups = ["sources", "parity", "h2", "xr", "blind", "controls", "host", "independent"]
    g = dict(
        minimums=dict(
            cpu_cells=160,
            xr_loopbacks=17,
            prefix_pairs=64,
            baseline_cases=10,
            real_h2_fx=5,
            terminal_cases=22,
            a3_readonly=8,
            b_history=13,
            reachable_action_changes=1,
        ),
        evidence_groups=groups,
    )
    identity = dict(execution_sha="e" * 40)
    docs = {
        k: json.dumps(dict(group=k, records=[1], **identity, **{"pass": True})).encode()
        for k in groups
    }
    b = dict(identity, evidence={k: gate._sha(v) for k, v in docs.items()}, metrics=g["minimums"])
    gate._facts(g, b, identity, docs)
    for key in b["metrics"]:
        with pytest.raises(ValueError):
            gate._facts(
                g,
                dict(b, metrics=dict(b["metrics"], **{key: g["minimums"][key] - 1})),
                identity,
                docs,
            )
    for key in groups:
        with pytest.raises(ValueError):
            gate._facts(g, b, identity, dict(docs, **{key: b"{}"}))
    with pytest.raises(ValueError):
        gate._policy(b"{}")
    with pytest.raises(ValueError):
        gate._read(b'{"x":null,"x":0}')
    with pytest.raises(ValueError):
        night._grant(dict(authorization_sha="a" * 40, garbage="x" * 4096), "q" * 40)
    assert night.main([]) == 0
    for arg in ("--exec", "--resume", "--sha", "--start", "--cell", "--force"):
        with pytest.raises(SystemExit):
            night.main([arg])


def test_ci_provenance():
    sha = "a" * 40
    doc = dict(
        id=50,
        head_sha=sha,
        head_commit=dict(id=sha),
        event="push",
        head_branch=gate.BRANCH,
        name="CI",
        path=host.WORKFLOW,
        repository=dict(full_name=host.PROJECT),
        head_repository=dict(full_name=host.PROJECT),
        workflow_id=461982507,
        conclusion="success",
        status="completed",
        run_attempt=1,
        html_url=f"https://github.com/{host.PROJECT}/actions/runs/50",
    )
    assert host.ci_verdict(doc, sha, gate.BRANCH)["id"] == 50
    for key, value in dict(
        head_sha="b" * 40,
        head_branch="main",
        name="Test",
        status="pending",
        event="pull_request",
        repository=dict(full_name="other"),
        path="legacy",
        conclusion="cancelled",
        workflow_id=1,
    ).items():
        with pytest.raises(ValueError):
            host.ci_verdict(dict(doc, **{key: value}), sha, gate.BRANCH)


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("no physical capability in this test")

    g = dict(
        stage="R36-J1",
        pilot_sha256=authority.PILOT_SHA,
        environment="isolated_mujoco",
        deadline=relative(),
    )
    execution = tmp_path / "exec.json"
    execution.write_text('{"source_files":{"temporary":"f"}}')
    row = dict(
        authorization_sha="c" * 40,
        execution_sha="e" * 40,
        lock_sha256=night.digest(execution),
        test="no production authority",
    )
    spent = tmp_path / ".local/state/rua/r36-joint-consumed-v1/r36-j1-pilot32-v1.spent"
    monkeypatch.setattr(island, "SPENT", spent)
    monkeypatch.setattr(island.old, "LOCK", tmp_path / ".cache/rua/r35-physics.lock")
    monkeypatch.setattr(island.old, "_occupied", lambda: False)
    monkeypatch.setattr(island, "_fork", forbidden)
    monkeypatch.setattr(launch, "_episode", forbidden)
    monkeypatch.setattr(launch, "verify", lambda: "v")
    monkeypatch.setattr(authority, "_home", lambda: tmp_path)
    monkeypatch.setattr(gate, "_checkout", lambda _: (g, row, "a" * 40))
    monkeypatch.setattr(gate, "_remote", lambda *args: None)
    monkeypatch.setattr(
        gate, "_text", lambda *args: row["execution_sha"] if args[0] == "rev-parse" else ""
    )
    monkeypatch.setattr(host, "OUTPUT", tmp_path / "batch")
    monkeypatch.setattr(host, "EXEC", execution)
    monkeypatch.setattr(host, "files", lambda: {"temporary": "f"})
    monkeypatch.setattr(host, "capacity", lambda: dict(free_bytes=100))
    monkeypatch.setattr(night, "inspect", lambda *a: dict(joint_lock="v", ci={}))
    fake = SimpleNamespace(clock=None, ready=lambda: None, progress=lambda *args: None)
    return g, row, spent, fake


def test_expired_busy_and_preflight(synthetic, monkeypatch):
    g, _, spent, monitor = synthetic
    t = g["deadline"]["latest_batch_start"]
    g["deadline"]["latest_batch_start"] = datetime.now(UTC).replace(year=2000).isoformat()
    with pytest.raises(ValueError, match="expired"):
        night._worker(monitor)
    g["deadline"]["latest_batch_start"] = t
    with island.old.LOCK.open("rb") as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            night._worker(monitor)
    monkeypatch.setattr(
        night, "inspect", lambda *a: (_ for _ in ()).throw(ValueError("CI refused"))
    )
    with pytest.raises(ValueError, match="CI refused"):
        night._worker(monitor)
    assert not host.OUTPUT.exists() and not spent.exists()


def test_real_gate_temporary_only_first_negative_then_interrupt(synthetic, monkeypatch):
    _, row, spent, monitor = synthetic
    s = runpy.run_path(str(Path(__file__).parents[1] / "r36b/g1/test_grade.py"))
    calls = []

    def fake_island(folder, fd, grant, review, work):
        calls.append(folder.name)
        assert island.old.lock_fd(fd) == fd
        with spent.open("rb") as f:
            island._consume_proof(f.fileno(), grant, review)
        assert len(spent.read_bytes()) == night._grant(row, "a" * 40)[-1]
        if len(calls) > 1:
            raise RuntimeError("stub interrupted")
        cell = grade.allocations()[0]
        task = s["Runtime"].mobile(
            s["request_for"](cell),
            s["_OneRow"]("old_target", 4200),
            lambda _: s["_Declaration"](4200),
        )
        sup = grade.Supervisor(folder, cell, task, "synthetic")
        online = task.run()
        s["_stream"](folder, cell, "old_target")
        grade.freeze(folder, cell, exit_code=0, summary={"synthetic": True})
        grade._write(folder / "inputs.json", dict(cell=cell))
        grade._write(folder / "record.json", dict(binding=sup.binding, online=asdict(online)))
        for name in (
            "start.json",
            "dispatch.json",
            "causal.json",
            "gate_evidence.json",
            "policy.bin",
            "decisions.csv",
            "feed.bin",
            "ticks.bin",
            "receipts.sqlite",
            "disturbances.txt",
        ):
            (folder / name).write_bytes(b"synthetic")
        driver13.seal(folder)

        def reviewed(*_):
            return grade.Verified(
                folder.name,
                "synthetic",
                4200,
                [dict(cid=1, busy=False, late=False, missing_effect=False)],
                False,
                False,
            )

        result = grade.finish(folder, cell, supervisor=sup, verify=reviewed)
        assert result["row"]["at42"] is False and not result["stop_review"]
        return True

    monkeypatch.setattr(island, "isolate", fake_island)
    with pytest.raises(RuntimeError, match="stub interrupted"):
        night._worker(monitor)
    assert calls == [r["run_id"] for r in grade.allocations()[:2]]
    root = host.OUTPUT
    assert grade.load(root / "authority.json") == json.loads(spent.read_bytes())
    assert grade.load(root / "aggregate.json")["assigned"] == 160
    assert grade.load(root / "checked-001.json")["worker_ok"]
    assert not grade.load(root / "checked-002.json")["worker_ok"]
    assert (root / "batch-seal.json").exists() and not (root / "checked-003.json").exists()
    with pytest.raises(ValueError, match="already consumed"):
        night._worker(monitor)
    assert len(calls) == 2


def test_clean_refusal_is_not_an_accidental_short_or_a_success():
    flags = dict(collision=None, safety_stop=None, floor_drop=None, at42=None)
    p = dict(
        flags,
        origin_step=5750,
        end_step=21555,
        clean_end=True,
        full_window=False,
        safe=None,
        reason="short_trace",
        primary_credit=0,
        violation_step=None,
        collision_step=None,
        floor_step=None,
        stops=[],
        foot_loss_steps=0,
        table_collision_steps=0,
        self_collision_steps=0,
        max_tilt_deg=4,
        max_solve_ms=8,
        base_z_range_m=[0.3, 0.4],
    )
    out = dict(
        full_acceptance=None,
        false_public=None,
        unauthorized=False,
        unresolved=False,
        false_claim=False,
        committed=True,
        published=True,
        restart_verified=True,
        caller_received=True,
    )
    report = dict(
        physical=p,
        row=dict(flags, status="missing"),
        outcome=out,
        stop_review=True,
        exit_code=0,
        errors=[],
        execution_missing=False,
    )
    receipt = dict(
        status="unknown", reason="incomplete_evidence", claim_tick=None, effect_verified=None
    )
    record = dict(
        online=dict(receipt, reason="eof_pending_evidence"),
        policy=dict(
            aborted=True,
            final_phase="ABORTED",
            abort_reason="budget",
            claimed_success=False,
            safety_stopped=False,
            done_tick=3135,
        ),
        revocation=None,
    )
    command = dict(
        event="release",
        level="drive",
        first_drive_step=21435,
        apply_step=21435,
        sent=True,
        accepted=True,
        rx_tick=3137,
        targets=dict(propose=dict(tick=3135)),
        evidence="hold_mode_and_latched_pd",
        late=False,
        missing_effect=False,
    )
    causal = dict(
        commands=[command],
        controls=dict(status="verified", fields_verified=True),
        replay=dict(unresolved=False),
    )
    assert normal_refusal(report, record, causal, receipt)
    for d, k, v in [
        (p, "end_step", 21554),
        (p, "violation_step", 9150),
        (p, "clean_end", False),
        (p, "safety_stop", True),
        (p, "floor_step", 20000),
        (p, "foot_loss_steps", 1),
        (command, "late", True),
        (command, "level", "inferred"),
        (out, "caller_received", False),
        (out, "unresolved", True),
        (out, "unauthorized", True),
        (receipt, "status", "verified"),
    ]:
        old = d[k]
        d[k] = v
        assert not normal_refusal(report, record, causal, receipt)
        d[k] = old
