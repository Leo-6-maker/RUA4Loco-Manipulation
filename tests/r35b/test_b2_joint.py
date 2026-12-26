"""B2 CPU probes only. All packet fixtures are synthetic and have no launch authority."""

import csv
import json
import struct
import subprocess
import sys

import pytest

from research.r35b.b2 import audit, check, intake, parity
from research.r35b.b2.provider import provider
from rua.harness.mobile import MobileRequest


def run_checker(*args):
    p = subprocess.run(
        [sys.executable, "-I", "-B", "research/r35b/b2/check.py", *args],
        cwd=intake.ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    data = json.loads(p.stdout)
    assert not data["launch_allowed"] and not data["approved"] and not data["physics_started"]
    return p.returncode, data


def test_preflight_never_starts_a_plant():
    code, data = run_checker()
    assert code == 0 and data["pairs"] == 12 and data["preflight"] == "CPU_OK"
    assert {k: v["allocated"] for k, v in data["counts"].items()} == dict(
        all=12, public=8, reference=4, direct=4, xr=4, delivery=6, time_refusal=3, floor_refusal=3
    )
    assert run_checker("--launch")[0] != 0


def test_reject_incomplete_or_reordered():
    plan = intake.allocation()
    index = [
        dict(run_id=c["run_id"], cold_start=True, start_ns=i * 3, end_ns=i * 3 + 1)
        for i, c in enumerate(plan["cells"])
    ]
    assert len(set(map(tuple, plan["pairs"]))) == 12
    check.chronology(index)
    for i in range(12):
        with pytest.raises(ValueError):
            check.chronology(index[:i] + index[i + 1 :])
    with pytest.raises(ValueError):
        check.chronology(index[::-1])
    index[7]["start_ns"] = index[6]["end_ns"]
    with pytest.raises(ValueError):
        check.chronology(index)


def synthetic_bundle(path):
    # Stub layout for testing the B projection. Never sourced from A.
    identifier = "sample_004"
    public = dict(
        opaque_id=identifier,
        goal_xy=list(intake.GOAL),
        arm="H1",
        phase=0,
        shift=0,
        layout="parallel",
        obs_mode="oracle",
        seed=0,
        script=intake.SCRIPTS["F7"],
        scene_sha256=intake.digest(intake.ROOT / "research/r34/scenes/scene_two_station.xml"),
    )
    truth = dict(
        judge_id=identifier,
        reason=intake.F7_REASON,
        origin_step=5750,
        tick=3137,
        step=21435,
        hold_steps=120,
        remaining=10.63,
        estimate=10.8,
    )
    for name, obj in zip(intake.A_FILES[:3], ({"version": 2}, public, truth), strict=True):
        (path / name).write_text(json.dumps(obj))
    fields = "id stream start end columns count order sha256".split()
    with (path / intake.A_FILES[3]).open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(fields)
        for label, segment in intake.SLICES.items():
            writer.writerow([identifier, *segment, "<f8", intake.sha(label.encode())])
    review = dict(
        a_sha="a" * 40,
        b_sha="b" * 40,
        integration_sha="c" * 40,
        files={name: intake.digest(path / name) for name in intake.A_FILES},
        matrix_sha256=intake.digest(intake.MATRIX),
        selectors={name: [name] for name in ("version", *public, *truth)},
        trace_columns={k: k for k in fields},
    )
    return review


def test_simulated_projection_has_no_authority(tmp_path):
    review = synthetic_bundle(tmp_path)
    assert set(intake.inspect_bundle(tmp_path, review)) == set(intake.SLICES)
    stub = tmp_path / "map.json"
    stub.write_text(json.dumps(review))
    code, data = run_checker("--review", stub, "--bundle", tmp_path)
    assert code == 0 and data["bundle"] == "diagnostic_only"
    (tmp_path / "judge.json").write_text("{}")
    with pytest.raises(ValueError, match="digest"):
        intake.inspect_bundle(tmp_path, review)


@pytest.mark.parametrize(
    "name,key,value",
    [
        ("contract.json", "version", 1),
        ("inputs.json", "opaque_id", "C34_F7_s0_H1"),
        ("inputs.json", "script", ["v1 commands"]),
        ("inputs.json", "obs_mode", "noisy"),
        ("inputs.json", "layout", "L"),
        ("inputs.json", "arm", "BASE"),
        ("inputs.json", "phase", False),
        ("inputs.json", "goal_xy", [0.425, 0.91]),
        ("judge.json", "tick", 3138),
        ("judge.json", "hold_steps", 900),
        ("judge.json", "judge_id", "different"),
    ],
)
def test_semantic_failure_even_after_refreshing_stub_hash(tmp_path, name, key, value):
    stub = synthetic_bundle(tmp_path)
    path = tmp_path / name
    record = json.loads(path.read_text())
    record[key] = value
    path.write_text(json.dumps(record))
    stub["files"][name] = intake.digest(path)
    with pytest.raises(ValueError):
        intake.inspect_bundle(tmp_path, stub)


def test_duplicate_key_or_truncated_segment(tmp_path):
    stub = synthetic_bundle(tmp_path)
    path = tmp_path / "trace_hashes.csv"
    path.write_text("\n".join(path.read_text().splitlines()[:-1]) + "\n")
    stub["files"][path.name] = intake.digest(path)
    with pytest.raises(ValueError, match="missing"):
        intake.inspect_bundle(tmp_path, stub)
    path.write_text('{"version":1,"version":2}')
    with pytest.raises(ValueError, match="duplicate"):
        intake.load(path)


def state(k, support=4):
    row = [0.0] * 64
    row[0] = k
    row[2] = 3
    row[4] = 15
    row[49:52] = [0.425, 0.9, 0.522]
    row[61] = support
    return row


def frozen_decision(floor=False):
    request = MobileRequest("sample-003")
    policy = provider(request)
    assert policy.arm == "H1" and policy.skill == "G1"
    # A local FSM boundary test, no physical state and no scripted action.
    policy.phase = "RECOVER_WAIT_DROP" if floor else "VERIFY_TERMINAL"
    row = [0.0] * 52
    row[0] = 3137
    row[1] = row[2] = 31.37
    row[5] = 1
    row[14] = row[48] = 1
    row[15:18] = (0.01, 0.9, 0.32)
    row[30:33] = (0.425, 1.01, 0.522)
    row[37] = 2 if floor else 4
    row[28], row[45] = 15, 55
    packet = policy.step(tuple(row))
    assert packet[0] == 4 and packet[8] == 0
    return policy.summary()


def test_provider_excludes_unsupported_task_and_references():
    with pytest.raises(ValueError):
        provider(MobileRequest("a", goal_xy=(0.42, 0.91)))
    with pytest.raises(ValueError):
        provider(MobileRequest("b", max_retries=2))
    policy = provider(MobileRequest("private-888"))
    assert "private-888" not in repr(vars(policy))
    assert not (
        {"v2", "script", "family", "expect_refusal", "fixture", "states"} & vars(policy).keys()
    )


@pytest.mark.parametrize("case", ["F7", "F8"])
def test_frozen_refusal_types_are_disjoint(case):
    floor = case == "F8"
    agent = frozen_decision(floor=floor)
    states = [state(0, 1)] * intake.FORK + [
        state(k, 2 if floor else 4) for k in range(intake.FORK, intake.HOLD_END)
    ]
    if floor:
        states[intake.FORK - 1] = state(intake.FORK - 1, 2)
        states[intake.FORK][61] = 2
    score = dict(
        origin_step=5750,
        hold_step=21435,
        hold_frames=120,
        clean_end=True,
        safe=True,
        control_ok=True,
        safety_stop=False,
    )
    result = audit.classify(case, states, score, agent)
    assert result["accepted"] and result["category"] == intake.CASES[case]
    assert result["at42"] is None and result["claim_window"] is None
    assert not audit.classify("F7" if floor else "F8", states, score, agent)["accepted"]
    for override in (dict(safety_stop=True), dict(hold_frames=121), dict(clean_end=False)):
        assert not audit.classify(case, states, {**score, **override}, agent)["accepted"]
    states[-1][59] = 3
    assert not audit.classify(case, states, score, agent)["accepted"]


def test_f7_d3_horizon_and_floor_history():
    agent = frozen_decision()
    score = dict(
        origin_step=5750,
        hold_step=21435,
        hold_frames=120,
        clean_end=True,
        safe=True,
        control_ok=True,
        safety_stop=False,
    )
    states = [state(0, 1)] * intake.FORK + [state(k) for k in range(intake.FORK, intake.HOLD_END)]
    states[6001] = state(6001, 2)
    assert not audit.classify("F7", states, score, agent)["accepted"]
    states[6001] = state(6001, 1)
    agent["decisions"][-1]["t_need"] = 10.61
    assert not audit.classify("F7", states, score, agent)["accepted"]


def test_early_claim_does_not_borrow_terminal_samples():
    states = [state(0)] * audit.CUTOFF
    states[5800] = state(5800, 0)
    states[5800][59], states[5800][51] = 3, 0.58
    for k in range(audit.CUTOFF - 101, audit.CUTOFF):
        states[k] = state(k)
    states[audit.CUTOFF - 101][56] = 0.015
    assert audit.window(states, audit.CUTOFF)
    assert not audit.window(states, audit.CUTOFF - 1)
    assert audit.window(states[:-1], audit.CUTOFF) is None
    states[5800][59] = 0
    assert not audit.window(states, audit.CUTOFF)


def test_all_cutoff_clocks_are_checked():
    for i in range(4):
        raw = [4199, 4199, audit.CUTOFF - 1, audit.CUTOFF - 1]
        raw[i] += 1
        assert list(audit.deadline(*raw).values()) == [j == i for j in range(4)]
    with pytest.raises(ValueError):
        audit.deadline(4199, 4199, audit.CUTOFF - 1, None)


def test_parity_tracks_clock_signed_zero_payload_phase_and_truncation(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for i, d in enumerate((a, b)):
        d.mkdir()
        feed = [0.0] * 52
        feed[3] = i
        (d / "feed.bin").write_bytes(struct.pack("<52dQ", *feed, i))
        (d / "policy.bin").write_bytes(struct.pack("<12d", *([0.0] * 12)))
        (d / "decisions.csv").write_text(f"tick,arrival_ns,decision_ns,phase\n0,{i},{i},OPEN\n")
    for file in ("feed.bin", "policy.bin", "decisions.csv"):
        assert parity.difference(a, b, file)["equal"]
    feed[8] = -0.0
    (b / "feed.bin").write_bytes(struct.pack("<52dQ", *feed, 1))
    delta = parity.difference(a, b, "feed.bin")
    assert not delta["equal"] and delta["max_abs"] == 0 and delta["first"]["column"] == 8
    assert delta["first"]["step"] == 5750
    (b / "decisions.csv").write_text("tick,arrival_ns,decision_ns,phase\n0,1,1,CLOSE\n")
    assert parity.difference(a, b, "decisions.csv")["first"]["column"] == "phase"
    (b / "policy.bin").write_bytes(struct.pack("<12d", 1, 2, 3, *([0.0] * 9)))
    assert parity.difference(a, b, "policy.bin")["max_abs"] == 3
    (b / "policy.bin").write_bytes(bytes(93))
    with pytest.raises(ValueError):
        parity.difference(a, b, "policy.bin")


def test_no_secret_allowed_in_proposals(tmp_path):
    (tmp_path / "policy.bin").write_bytes(struct.pack("<12d", *([0.0] * 8), 1, 0, 0, 0))
    with pytest.raises(ValueError, match="credential"):
        list(parity.records(tmp_path, "policy.bin"))


def test_joint_rollup_keeps_every_failed_pair_and_assignment(tmp_path, monkeypatch):
    plan = intake.allocation()
    index = []
    for i, c in enumerate(plan["cells"]):
        folder = tmp_path / c["run_id"]
        folder.mkdir()
        path = folder / "hashes.json"
        path.write_text("{}")
        index.append(
            dict(
                run_id=c["run_id"],
                cold_start=True,
                start_ns=3 * i,
                end_ns=3 * i + 1,
                seal=intake.digest(path),
            )
        )
    (tmp_path / "runs.json").write_text(json.dumps(index))
    failed = plan["cells"][-1]["run_id"]

    def observe(folder, cell, review, reference):
        return dict(accepted=folder.name != failed, session=folder.name)

    monkeypatch.setattr(check, "audit", observe)
    monkeypatch.setattr(check, "compare", lambda a, b: dict(equal=failed not in (a.name, b.name)))
    result = check.inspect_runs(tmp_path, {}, {})
    assert not result["diagnostic_checks_passed"]
    assert result["failed_runs"] == [failed] and len(result["failed_pairs"]) == 2
    assert result["counts"]["time_refusal"] == dict(allocated=3, passed=2)
    assert len(result["comparisons"]) == 12


def test_receipt_digest_uses_numeric_key_order_and_binds_session():
    ledger = dict(
        session="x",
        request=9,
        owner="direct",
        epoch=1,
        op="walk",
        digest="stub",
        tick=0,
        pending_ns=1,
        terminal_ns=2,
        state="sent",
    )
    data = dict(
        ledger=[{**ledger, "received": True}],
        sent={"9": 1, "10": 2},
        revocation={},
        xr={},
        score={"applications": []},
    )
    expected = audit.canonical([[ledger], {9: 1, 10: 2}, {}, {}, []])
    assert audit.receipt_hash(data) == expected
    data["ledger"][0]["session"] = "other"
    assert audit.receipt_hash(data) != expected


def test_all_streams_wall_fields_and_control_delta(tmp_path, monkeypatch):
    monkeypatch.setattr(parity, "ORIGIN", 0)
    a, b = tmp_path / "a", tmp_path / "b"
    for offset, d in enumerate((a, b)):
        d.mkdir()
        for name, fmt in parity.BINARY.items():
            row = [0] * (fmt.size // 8)
            for col in parity.MASKED[name]:
                if name != "policy.bin":
                    row[col] = offset
            (d / name).write_bytes(fmt.pack(*row))
        for name, columns in parity.HEADER.items():
            with (d / name).open("w", newline="") as stream:
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(columns)
                writer.writerow(
                    [offset if c in parity.MASKED.get(name, ()) else 0 for c in columns]
                )
    matched = parity.compare(a, b)
    assert matched["equal"] and len(matched["streams"]) == 7
    for name in ("ticks.bin", "states.bin", "events.csv", "feed.bin", "decisions.csv"):
        hashes = matched["streams"][name]
        assert len(set(hashes["raw_sha256"])) == 2
        assert len(set(hashes["normalized_sha256"])) == 1
    q = [0] * 24
    q[12] = 0.007
    (b / "ticks.bin").write_bytes(parity.BINARY["ticks.bin"].pack(*q))
    delta = parity.compare(a, b)
    assert not delta["equal"]
    assert delta["streams"]["ticks.bin"]["first"] == dict(step=0, row=0, column=12)
    assert delta["streams"]["ticks.bin"]["max_abs"] == 0.007


def test_release_evidence_and_legacy_tick_bindings(tmp_path, monkeypatch):
    # One synthetic decision and its release. No hardware, import of a runner or plant.
    monkeypatch.setattr(audit, "ORIGIN", 0)
    packet = (4.0, 101.0, 1.0) + (0.0,) * 9
    feed = [0] * 53
    feed[4], feed[5], feed[52] = 2, 1, 4
    feed[28], feed[45] = 15, 55
    (tmp_path / "feed.bin").write_bytes(parity.BINARY["feed.bin"].pack(*feed))
    (tmp_path / "policy.bin").write_bytes(parity.BINARY["policy.bin"].pack(*packet))
    (tmp_path / "decisions.csv").write_text("tick,arrival_ns,decision_ns,phase\n0,4,5,ABORTED\n")
    (tmp_path / "events.csv").write_text(
        ",".join(parity.HEADER["events.csv"]) + "\n0,0,0,8,release,101,2,0,0,0,0,0\n"
    )
    app = dict(
        accepted=True,
        id=101,
        tick=0,
        epoch=2,
        event="release",
        mono_ns=8,
        level="drive",
        step=0,
        apply_step=0,
    )
    receipt = dict(
        epoch=1,
        tick=0,
        request=101,
        state="sent",
        owner="direct",
        op="release",
        session="fixture",
        received=True,
        application=app,
        pending_ns=5,
        terminal_ns=9,
        digest=intake.sha(json.dumps(list(packet)).encode()),
    )
    data = dict(
        feed=1,
        decisions=1,
        ledger=[receipt],
        revocation={},
        extra=[],
        xr={},
        sent={"101": dict(latest_tick=0, send_ns=6, end_ns=7)},
        agent=dict(claimed_success=False, done_tick=0),
    )

    def verify():
        return audit.command_evidence(
            tmp_path,
            data,
            dict(applications=[app]),
            "direct",
            "fixture",
            [(0,) * 4 + (15,) + (0,) * 59],
        )

    assert verify()[0]["op"] == 4
    for idx, value in ((45, 54), (43, 0.035), (41, 0.08)):
        bad = list(feed)
        bad[idx] = value
        (tmp_path / "feed.bin").write_bytes(parity.BINARY["feed.bin"].pack(*bad))
        with pytest.raises(ValueError, match="stance gate"):
            verify()
    (tmp_path / "feed.bin").write_bytes(parity.BINARY["feed.bin"].pack(*feed))
    for key, bad in (
        ("epoch", 2),
        ("digest", "changed"),
        ("owner", "old"),
        ("session", "foreign"),
        ("pending_ns", 7),
        ("state", "unknown"),
    ):
        data["ledger"] = [{**receipt, key: bad}]
        with pytest.raises(ValueError):
            verify()


def test_reviewed_provider_accepted_by_supervisor():
    from research.r35b import settle

    req = MobileRequest("anonymous")
    assert settle.policy_digest(provider(req), req) == settle.POLICY


def test_b1_schedule_binding():
    binding = dict(owner="xr-owner", scheduler="R0", async_rt=False)
    g = dict(
        owner="xr-owner",
        proposal_tick=2,
        latest_tick=2,
        epoch=1,
        frame_advance_ms=0,
        sensor_age_ms=0,
        latest_wall_age_ms=0.7,
        wait_start_ns=4,
        wait_end_ns=5,
        gate_ns=6,
    )
    final = dict(admission={"1001": g}, withdrawals={}, fence_evidence={})
    data = dict(
        revocation={},
        sent={"1001": dict(latest_tick=2, send_ns=7)},
        ledger=[dict(request=1001, epoch=1)],
    )
    audit.synchronous_gate(binding, final, data)
    for obj, key, value in (
        (g, "epoch", 2),
        (g, "owner", "old"),
        (binding, "scheduler", "R1"),
        (final, "withdrawals", {"1002": "busy"}),
        (g, "gate_ns", 8),
        (g, "sensor_age_ms", 1),
    ):
        old = obj[key]
        obj[key] = value
        with pytest.raises(ValueError):
            audit.synchronous_gate(binding, final, data)
        obj[key] = old
