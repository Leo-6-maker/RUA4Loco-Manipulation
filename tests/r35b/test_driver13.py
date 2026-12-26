"""CPU boundary from a framed peer through durable receipts and a separate reread.
Synthetic physical witnesses only. No plant, SDK, or physical success.
"""

import hashlib
import json
import socket
import struct
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from research.r35b import driver13 as driver
from research.r35b import matrix13 as orchestration
from research.r35b import settle
from research.r35b.b2.provider import provider
from research.r35b.b13_evidence import verify_public
from rua.backends.system0 import System0Session
from rua.harness.mobile import MobileRequest, MobileTask

from .test_sync_replay import frame


@pytest.mark.parametrize(
    "fault",
    [
        "clean",
        "foreign_final",
        "moved_gate",
        "late_ledger",
        "lost_export",
        "foreign_pid",
        "foreign_online",
    ],
)
def test_control_path_on_memory_peer(tmp_path, monkeypatch, fault):
    name = tmp_path.name
    req = MobileRequest(name)
    sock, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    session = System0Session(sock, 7, tmp_path)
    task = MobileTask(req, session, provider)
    child = NS(pid=45, poll=lambda: 0, returncode=0)

    # Only process identity and physical files are synthetic.
    def binding(t, p):
        return dict(
            task_id=name,
            run_id=name,
            session_id=session.session_id,
            transport_id=session.session_id,
            transport="direct",
            owner="direct",
            pid=p.pid,
            request_sha256=settle.digest(settle.canonical(asdict(req))),
            goal_sha256=hashlib.sha256(struct.pack("<2d", *req.goal_xy)).hexdigest(),
            origin_step=5750,
            policy="H1+G1",
            policy_sha256=settle.policy_digest(t.policy, req),
            initial_sha256=settle.initial_digest(t.policy, req),
            common_sha256=settle.COMMON,
            plant_sha256=settle.PLANT,
            protocol="B1.3-v1/R34",
            judge_sha256=settle.checksum(Path(settle.judge.__file__)),
            scheduler="R0",
            async_rt=False,
            delay_ms=0,
        )

    monkeypatch.setattr(settle, "binding", binding)
    guard = settle.SupervisedRun(task, child)
    with peer:
        for k in range(6):
            peer.send(frame(k)[:-8])
        peer.shutdown(socket.SHUT_WR)
        assert task.run().reason == "eof_pending_evidence"
        for _ in range(6):
            assert len(peer.recv(96)) == 96
    assert session.sent
    states = [(0.0,) * 64] * (5750 + 6 * 5)
    for row, _ in session.rows:
        k = 5750 + 5 * int(row[0])
        x = list(states[k])
        x[1] = row[1]
        x[49:52] = row[30:33]
        x[52:56] = row[48:52]
        x[59], x[61] = row[36], row[37]
        x[8:11] = row[15:18]
        states[k] = tuple(x)
    events = []
    apps = []
    for k, _, _, _, p in session.decisions:
        if not p[0]:
            continue
        cid = int(p[1])
        e = settle.OPS[int(p[0])]
        events.append(dict(id=str(cid), event=e, dx=p[3], dy=p[4], dz=p[5], dur=p[6], grip=p[7]))
        apps.append(
            dict(
                id=cid,
                tick=k,
                step=5750 + 5 * k,
                apply_step=5750 + 5 * k,
                epoch=1,
                event=e,
                accepted=True,
                level="drive",
                mono_ns=session.sent[cid]["end_ns"],
            )
        )
    physical = dict(
        clean_end=True,
        control_ok=True,
        safe=True,
        post_cutoff_actions=0,
        safety_stop=False,
        applications=apps,
        hold_step=None,
        at42=False,
        origin_step=5750,
        goal_sha256=json.loads(guard._binding)["goal_sha256"],
    )
    for n in (*settle.RAW, "inputs.json", "disturbances.txt"):
        (tmp_path / n).write_bytes(b"CPU")
    monkeypatch.setattr(settle.judge, "_markers", lambda *_: (None, None, [], True, []))
    monkeypatch.setattr(settle.judge, "_records", lambda *_: (states, [], events))
    monkeypatch.setattr(settle.judge, "score", lambda *_: physical)
    data = driver.collect(
        tmp_path, session, None, guard, 0, ["export"] if fault == "lost_export" else []
    )
    session.close()
    if fault == "lost_export":
        assert data["task"]["status"] == "unknown" and not data["receipts_ok"]
        return
    assert data["task"]["status"] == "failed", data["task"]
    assert not data["errors"] and data["receipts_ok"]
    if fault == "foreign_final":
        f = tmp_path / "settlement.json"
        d = json.loads(f.read_bytes())
        d["task_id"] = "elsewhere"
        f.write_text(json.dumps(d))
    elif fault == "moved_gate":
        f = tmp_path / "gate_evidence.json"
        d = json.loads(f.read_bytes())
        next(iter(d["checks"].values()))["gate_ns"] += 1
        f.write_text(json.dumps(d))
    elif fault == "late_ledger":
        data["ledger"][0]["terminal_ns"] += 1
    elif fault == "foreign_online":
        data["online"]["task_id"] = "other"
    driver.store(
        tmp_path / "start.json",
        dict(run_id=name, pid=child.pid + int(fault == "foreign_pid"), ns=1),
    )
    driver.store(tmp_path / "result.json", data)
    driver.seal(tmp_path)

    def verify():
        return verify_public(
            tmp_path,
            json.loads((tmp_path / "result.json").read_bytes()),
            physical,
            dict(run_id=name, transport="direct"),
        )

    if fault == "clean":
        s, terminal = verify()
        assert (
            s.session_id == session.session_id
            and terminal["runtime"]["policy"]["first_diff"] is None
        )
    else:
        with pytest.raises(ValueError):
            verify()


def test_first_divergence_no_replacement(tmp_path):
    cells = [dict(run_id=f"test{i}") for i in range(4)]

    def dispatch(name):
        d = tmp_path / name
        d.mkdir()
        driver.store(d / "result.json", dict(started=False))
        driver.seal(d)
        return 1

    report = orchestration.batch(
        dict(cells=cells, config={}, review={}),
        dispatch,
        lambda *_: dict(red_lines=["mismatch"]),
        lambda *_: {},
        tmp_path,
    )
    assert report["attempted"] == 1 and report["cold_starts"] == 0 and report["first_fault"]
    assert report["reruns"] == 0 and not (tmp_path / "test1").exists()


def test_approval_is_specific_to_sha_review_stage_and_count():
    ctx = dict(
        stage="G3", config_sha256="0" * 64, config=dict(matrix_sha256="1" * 64), cells=[{}] * 12
    )
    version = "a" * 40
    grant = orchestration.expected("G3", version, {}, ctx)
    orchestration.check_decision(ctx, {}, version, grant)
    for k, v in (
        ("stage", "B3"),
        ("count", 24),
        ("execution_sha", "b" * 40),
        ("config_sha256", "3" * 64),
        ("review_sha256", "3" * 64),
        ("decision", "CPU_OK"),
        ("reruns", 1),
    ):
        with pytest.raises(ValueError):
            orchestration.check_decision(ctx, {}, version, {**grant, k: v})
