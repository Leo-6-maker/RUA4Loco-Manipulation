"""Synthetic rejections only. No task success data."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from rua.evaluation.native_grasp import Truth, evaluate
from rua.skills.native_grasp import STAGES, Observation, OracleGrasp


def example():
    events = []
    for stage in STAGES[1:]:
        n = {"VERIFY": 24, "LOADED_WAIT": 102, "RETRACT": 105}.get(stage, 5)
        contact = stage in ("CLOSE", "VERIFY", "LIFT", "LOADED_WAIT", "LOWER")
        raised = stage in ("LIFT", "LOADED_WAIT")
        for _ in range(n):
            events.append(
                Truth(
                    len(events) * 0.01,
                    stage,
                    (0, 0, 0.03 if raised else 0),
                    (0, 0, -0.04 if stage == "RETRACT" else 0),
                    0.4 if contact else 0,
                    0.4 if contact else 0,
                    0 if raised else 0.49,
                    0.039 if contact else 0.081,
                    0,
                    0,
                    0,
                    False,
                    True,
                    False,
                    (contact, contact),
                )
            )
    return events


@pytest.mark.parametrize(
    ("stage", "change", "reason"),
    [
        ("VERIFY", dict(pad_pairs=(False, True)), "bilateral"),
        ("VERIFY", dict(left_N=0, right_N=0), "bilateral"),
        ("VERIFY", dict(gap_m=0.007), "bilateral"),
        ("APPROACH", dict(other_contact=True), "safety"),
        ("LIFT", dict(right_N=0), "bilateral"),
        ("LOADED_WAIT", dict(xyz=(0, 0, 0)), "lost lift"),
        ("LOADED_WAIT", dict(relative=(0, 0.003, 0)), "slip"),
        ("LOADED_WAIT", dict(support_N=0.49), "lost lift"),
        ("VERIFY", dict(penetration_m=0.003), "safety"),
        ("LOADED_WAIT", dict(rotation_rad=0.04), "safety"),
        ("LOADED_WAIT", dict(stable_base=False), "safety"),
        ("LOWER", dict(protected=True), "safety"),
        ("RETRACT", dict(pad_pairs=(True, True)), "sticky"),
        ("RETRACT", dict(xyz=(0, 0, 0.03)), "unsupported release"),
        ("LIFT", dict(left_N=float("nan")), "invalid"),
    ],
)
def test_reject(stage, change, reason):
    frames = example()
    k = next(i for i, f in enumerate(frames) if f.phase == stage) + 2
    frames[k] = replace(frames[k], **change)
    result = evaluate(frames)
    assert result.reason == reason and not result.placed and not result.retracted


def test_continuity():
    frames = example()
    assert evaluate(frames).retracted
    assert evaluate(frames[:96]).lift and not evaluate(frames[:96]).held
    assert evaluate(frames[:70] + frames[69:]).reason == "clock"
    assert evaluate(frames[:70] + frames[73:]).reason == "clock"
    assert not evaluate(frames[:-51]).placed
    assert not evaluate([]).held
    assert not evaluate([replace(f, phase="LIFT") for f in frames]).lift


CONFIG = json.loads(Path("configs/experiments/SYS0_R4_D.json").read_text())["feedback"]
GOAL = (0.0, 0.0, 0.02, 0.0, 0.0, 0.0, 1.0)
ORIGIN = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0)
OBS = Observation(
    0.0, 0.0, ORIGIN, ORIGIN, 0.0, 0.0, 0.081, False, True, True, True, 0, 0.0, True, 0.0
)


def test_interlock():
    fsm = OracleGrasp({}, CONFIG)
    assert fsm.decide(OBS).reason == "admission"
    assert fsm.decide(OBS).action == "ABORT"
    fsm = OracleGrasp({}, CONFIG, True)
    fsm.decide(OBS)
    assert fsm.decide(OBS).reason == "guard"


def test_measured_actions():
    fsm = OracleGrasp({"PREGRASP": GOAL}, CONFIG, True)
    for i in range(45):
        fsm.decide(replace(OBS, t=i / 100, receipt=fsm.seq))
    assert fsm.actions == 1
    next_pose = (0.0003, 0.0, 0.004, *ORIGIN[3:])
    decision = fsm.decide(
        replace(
            OBS, t=0.45, receipt=fsm.seq, consumed_m=0.005, measured=next_pose, reference=next_pose
        )
    )
    assert decision.action == "PREVIEW_ONLY" and fsm.actions == 2
    assert decision.proposal.desired[-1][0] < next_pose[0]
    assert fsm.decide(replace(OBS, t=0.46, receipt=fsm.seq, consumed_m=0.451)).action == "ABORT"


def test_historical_budget():
    import sys

    sys.path.insert(0, str(Path("scripts").resolve()))
    from grasp_cancel import counterexamples

    cases = {v["case"]: v for v in counterexamples()}
    assert cases["same_plus"]["old"] and not cases["same_minus"]["old"]
    assert not cases["ideal"]["old"] and cases["ideal"]["draft_geometry"]
    assert not any(v["online"] for v in cases.values())


def test_closed_online_slots():
    import sys

    sys.path.insert(0, str(Path("scripts").resolve()))
    from run_grasp import STAGES, status

    assert all(status(s)[0] == "BLOCKED" for s in STAGES)
    with pytest.raises(KeyError):
        status("track")


@pytest.mark.parametrize("failure", ["none", "slip", "unsupported", "contact", "stale"])
def test_supervisor_phases(failure):
    # Synthetic protocol exercise, without a native connection or truth channel.
    targets = {"PREGRASP": GOAL, "APPROACH": ORIGIN, "LIFT": GOAL, "LOWER": ORIGIN, "RETRACT": GOAL}
    fsm = OracleGrasp(targets, CONFIG, True)
    pose = ORIGIN
    length = 0.0
    phases = set()
    for i in range(650):
        phase = STAGES[fsm.i]
        phases.add(phase)
        loaded = phase in ("CLOSE", "VERIFY", "LIFT", "LOADED_WAIT", "LOWER")
        obs = replace(
            OBS,
            t=i * 0.01,
            measured=pose,
            reference=pose,
            squeeze=loaded,
            gap=0.038 if loaded else 0.081,
            unloaded=not loaded,
            supported=phase not in ("LIFT", "LOADED_WAIT"),
            receipt=fsm.seq,
            consumed_m=length,
        )
        if phase == "LOADED_WAIT" and failure == "slip":
            obs = replace(obs, observed_slip_m=0.003)
        if phase == "RELEASE" and failure == "unsupported":
            obs = replace(obs, supported=False)
        if phase == "APPROACH" and failure == "contact":
            obs = replace(obs, unloaded=False)
        if phase == "VERIFY" and failure == "stale":
            obs = replace(obs, age=0.2)
        d = fsm.decide(obs)
        if d.action == "PREVIEW_ONLY":
            pose = d.proposal.desired[-1]
            length += d.proposal.step
        if fsm.stop:
            break
    assert fsm.stop
    if failure == "none":
        assert phases == set(STAGES) and fsm.stop.action == "END_UNSCORED"
    else:
        assert fsm.stop.action == "ABORT"
