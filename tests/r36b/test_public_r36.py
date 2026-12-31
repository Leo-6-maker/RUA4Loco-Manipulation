"""No SDK or plant is launched in CI. Check the captured SDK fixture against the FSM."""

import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r35b.b2.intake import same
from research.r36b import evidence, runtime
from research.r36b.anonymous import project_events
from research.r36b.loopback import feed, placement_tape
from research.r36b.policy import borderline_frames, fixture, provider
from research.r36b.vision import VisionStream
from rua.harness.receipts import Journal

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r36b"
CELLS = runtime.allocations()


class Memory:
    """Test-only stand-in that has no receipt API or authority to certify an effect."""

    def __init__(self, callback):
        self.submit = callback
        self.owner = "unit"
        self.evidence = {"owners": ["unit"], "session": "unit-test"}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.mark.parametrize("cell", CELLS[5:10], ids=lambda c: c["arm"])
def test_runtime_sessions(monkeypatch, tmp_path, cell):
    monkeypatch.setattr(runtime.xr, "XRHost", Memory)
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    b.settimeout(2)
    h2 = fixture() if cell["policy"] == "H2" else None
    folder = tmp_path / cell["run_id"]
    folder.mkdir()
    run = runtime.public_xr(cell, a, 17, folder, h2=h2)
    try:
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(feed, run.s, b, borderline_frames())
            online = run.run()
            packets = result.result()
        assert not online.verified and online.reason == "eof_pending_evidence"
        run.s.thread.join(1)
        trace = run.audit()
        assert trace["binding"]["policy"]["kind"] == cell["policy"]
        assert packets == list(run.s.sent) == ([1001] if cell["arm"] == "S" else [1001, 1002])
        assert len(trace["vision"]) == len(trace["proposals"]) == 4
        assert trace["proposals"][-1]["source_tick"] == 0
        with pytest.raises(ValueError, match="one task"):
            run.run()
        seal = evidence.archive(run)
        evidence.durable(folder, run.s)
        with pytest.raises(ValueError, match="source missing"):
            evidence.sealed(folder, seal)
        with pytest.raises(ValueError, match="archive collision"):
            evidence.archive(run)
    finally:
        run.s.close()
        b.close()


@pytest.mark.parametrize(
    "key,bad",
    [
        ("delay_ms", 41),
        ("arm", 0),
        ("phase", 9),
        ("run_id", "bogus"),
        ("physical_authorized", 1),
        ("template", "SL"),
        ("vision_seed", 3),
        ("scheduler", "R0"),
    ],
)
def test_mutated_cell(key, bad):
    with pytest.raises(ValueError, match="unregistered"):
        runtime.request_for(dict(CELLS[0], **{key: bad}))


def test_invalid_port_and_no_inferred_h2(tmp_path):
    c = next(c for c in CELLS if c["arm"] == "11")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as a:
        with pytest.raises(ValueError, match="anonymous"):
            runtime.public_xr(c, a, 5, tmp_path)
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with a, b, pytest.raises(ValueError, match="H2 selector"):
        runtime.public_xr(c, a, 5, tmp_path)


def test_capture_matches_causal_trajectory():
    # Use a reproducible BLAS kernel in a child interpreter for the synthetic
    # fixture only. Never set CPU features or BLAS options on a live session.
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import runpy,sys; runpy.run_path(sys.argv[1])['_check_capture']('XR_portable.json')",
            str(Path(__file__).resolve()),
        ],
        cwd=ROOT,
        check=True,
        env=dict(os.environ, OPENBLAS_CORETYPE="Nehalem", OPENBLAS_NUM_THREADS="1"),
    )


def test_sealed_cpu_profiles():
    # This is an exact cross-capture comparison, not a tolerance used at runtime.
    profiles = []
    for name, sha in [
        ("XR.json", "bfac4716d7e845a9e2775ded962426b64131f5910d0ed2317bba4737bddb4530"),
        ("XR_portable.json", "8bc8b58ef7f7e4fd17b530b9c66ca758674f9f3cb9ee254f5b680c24d5929ef2"),
    ]:
        data = (REPORT / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == sha
        log = json.loads(data)
        profiles.append(log["cells"] + log["placement"] + log["race"])
    differences = []
    for native, portable in zip(*profiles, strict=True):
        for key in (
            "arm",
            "scheduler",
            "fixture",
            "policy_identity",
            "scenario",
            "delay_ms",
            "vision",
            "sink",
            "checked",
            "terminal",
        ):
            assert native[key] == portable[key]
        for a, b in zip(native["proposals"], portable["proposals"], strict=True):
            if a == b:
                continue
            x, y = a["packet"], b["packet"]
            assert a == dict(b, packet=x)
            assert x[:3] + x[6:] == y[:3] + y[6:]
            assert x[3:6] == [-0.005239891558627059, -0.13974417219876453, 0.006641526401052995]
            assert y[3:6] == [-0.005239891558627058, -0.1397441721987645, 0.006641526401052994]
            differences.append((native["scenario"], native["arm"], native["delay_ms"], a["tick"]))
            for session, packet in [(native, x), (portable, y)]:
                rpc = next(t for t in session["xr"] if t["cid"] == packet[1])
                assert (
                    hashlib.sha256(struct.pack("<12d", *packet)).hexdigest()
                    == rpc["payload_sha256"]
                )
    assert differences == [("start", arm, 0, 2) for arm in ("00", "10", "11", "01")]


def _check_capture(name):
    trace = json.loads((REPORT / name).read_bytes())
    assert trace["physical_starts"] == 0
    assert [len(trace[k]) for k in ("cells", "placement", "race")] == [10, 5, 2]
    for row in trace["cells"] + trace["placement"] + trace["race"]:
        c = next(c for c in CELLS if c["block_id"] == row["block"] and c["arm"] == row["arm"])
        policy = provider(
            runtime.request_for(c), c["policy"], h2=fixture() if c["policy"] == "H2" else None
        )
        assert policy.identity() == row["policy_identity"]
        vision = VisionStream(c["vision_seed"])
        tape = list(placement_tape()) if row["scenario"] == "D2" else list(borderline_frames())
        if row["scenario"] == "race":
            f = list(tape[-1])
            f[7] = 1.0
            tape[-1] = tuple(f)
        assert len(row["rejected_mutations"]) == 9
        assert len(row["gates"]) == len(row["xr"])
        assert all(
            g["state"] == ("sent" if x["sent"] else "withdrawn")
            and g["reason"] == g[row["scheduler"].lower()]
            for g, x in zip(row["gates"], row["xr"], strict=True)
        )
        if row["scenario"] == "race":
            g = row["gates"][-1]
            assert (g["proposal_tick"], g["latest_tick"], g["r0"], g["r1"]) == (
                2,
                3,
                "allow",
                "arm_busy",
            )
        checked = row["checked"]
        hashes = []
        proposals = []
        for i, f in enumerate(tape):
            v = vision.push(f, i)
            hashes.append(v.audit()["row_sha256"])
            p = policy.propose(
                v.row,
                goal_xy=runtime.effective(c, i)[0],
                goal_version=1,
                vision_tick=v.source_tick,
                vision_age_ms=v.vision_age_ms,
            )
            proposals.append(asdict(p))
            if p.cid in checked["rollbacks"]:
                policy.withdraw(p, "arm_busy")
            else:
                policy.commit(p)
        assert same(proposals[-len(row["proposals"]) :], row["proposals"])
        assert hashes[-len(row["vision"]) :] == row["vision"]
        assert row["durable_replay"] and row["terminal"] == "eof_pending_evidence"
        assert all(r["correlated"] and r["terminal"] == "succeeded" for r in row["xr"])
        assert row["sink"] == [r["cid"] for r in row["xr"] if r["sent"]]
        assert not checked["claim_tick"] and checked["decisions"] == len(tape)
        if row["scenario"] == "D2":
            assert checked["release_proposals"] == [54 if c["policy"] == "H2" else 53]
    assert [r["sink"] for r in trace["race"]] == [[1001, 1002], [1001]]


def test_immutable_journal(tmp_path):
    local = Journal(tmp_path / "receipts.sqlite", "a")
    local.close()
    impostor = SimpleNamespace(journal=SimpleNamespace(entries=lambda: [{"session": "b"}]))
    with pytest.raises(ValueError, match="foreign durable journal"):
        evidence.durable(tmp_path, impostor)


def test_inputs_match_physical_clock():
    states = [[0.0] * 64 for _ in range(10)]
    ticks = [[0.0] * 5 for _ in range(4)]
    ticks[3][4] = 1.0
    states[5][60] = 0.26
    row = [0.0] * 52
    row[44] = 0.26
    evidence.physical_inputs(states, ticks, [(row, 0)], 5, 3)
    with pytest.raises(ValueError, match="actor phase"):
        evidence.physical_inputs(states, ticks, [(row, 0)], 5, 2)
    row[44] = 0.0
    with pytest.raises(ValueError, match="pressure"):
        evidence.physical_inputs(states, ticks, [(row, 0)], 5, 3)


def test_no_label_or_busy_in_anon_events(tmp_path):
    src = tmp_path / "events.csv"
    dst = tmp_path / "blind.csv"
    src.write_text(
        "step,tick,event,sim_time,grip,dz,id,mono_ns\n5800,10,busy,11.6,0,0,x,108765\n5805,11,grip,11.61,0,0,y,108775\n"
    )
    project_events(src, dst)
    assert dst.read_text().splitlines() == [
        "step,tick,sim_time,event,grip,dz",
        "5805,11,11.61,grip,0,0",
    ]


def test_historical_paths_are_not_pilot_rows():
    data = json.loads((REPORT / "history.json").read_bytes())
    assert data["r36_starts"] == 0 and len(data["trials"]) == 13
    reserved = {c["run_id"] for c in CELLS}
    assert not reserved.intersection(x["run_id"] for x in data["trials"])
    first = data["trials"][:12]
    assert sum(x["summary"]["primary_credit"] for x in first) == 12
    assert sum(x["summary"]["eligible_for_acceptance"] for x in first) == 8
    assert not any(x["summary"]["false_public"] for x in first)
    last = data["trials"][-1]["physical"]
    assert [x["open_step"] for x in last["releases"]] == [16495, 22245]
    assert last["releases"][0]["recontact_step"] == 16992
    assert last["attempts"][-1]["close_step"] == 19890


def test_read_only_v1_crossing():
    from research.r36b.exchange import run

    result = run()
    assert result == json.loads((REPORT / "exchange/compare.json").read_bytes())
    rows = result["cases"]
    assert sum(f["nonmonotone"] for f in rows) == sum(f["nonidle"] for f in rows) == 13
    assert all(not f["feasible_plant_time"] and f["budget_ok"] for f in rows)
    probes = [x for f in rows for x in f["probes"].values()]
    assert sum(p["phase_same"] for p in probes) == 9
    assert sum(p["op_same"] for p in probes) == 6
    assert all(p["camera_as_body"]["stale"] for p in probes)
    assert rows[0]["probes"]["H1"]["payload_same"] is False
    assert rows[1]["probes"]["B1"]["separate_clocks"]["op"] == "MOVE_ARM"
