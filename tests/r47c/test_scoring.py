"""CPU fixtures for the anonymous reader and the separate synthetic host."""

import hashlib
import json

import numpy as np
import pytest

from research.r47c import scoring
from rua.agents.mobile_tools import Assignment, _terminal
from rua.harness.mobile import MobileRequest, TaskResult

ORIGIN = 5750
END = ORIGIN + 21000
BINDING = hashlib.sha256(b"opaque-attempt").hexdigest()


def _write(folder, case):
    """Synthetic records, never a simulated episode. The final 300 rows are drain."""
    n = END + 300
    release = case == "held"
    if release or case == "lost_drain":
        n = END
    data = np.zeros((n, 64), dtype="<f8")
    data[:, 0] = np.arange(n)
    data[:, 1] = data[:, 0] / 500
    data[:, [4, 10]] = (15, 0.30)
    data[:, 15:18] = (0.425, 0.74, 0.53)
    data[:, 18:27] = np.eye(3).ravel()
    data[:, 49:52] = (0.425, 0.74, 0.522)
    post = data[ORIGIN:]
    post[:19720, 61] = 1
    post[19710:20001, 59] = 3
    post[19720:19970, 51] = 0.60
    post[19970:, 61] = 4
    if case != "no_exit":
        post[20060:, 17] = 0.68
    if case == "no_lift":
        post[:, 51] = 0.522
    elif case == "pad":
        post[20900, 59] = 1
    elif case == "speed":
        post[20999, 56] = 0.015
    elif case == "old_goal":
        post[:, 50] = 1.18
    elif case == "interrupted":
        post[20899, 61] = 0
    elif case == "unsafe":
        post[21001, 5] = 1
    elif case == "malformed":
        post[20999, 62] = np.nan
    elif case == "guard":
        data = data[: ORIGIN + 150]
    elif release:
        post[20500:, 2] = 3
    data.tofile(folder / "states.bin")
    if case == "torn":
        with (folder / "states.bin").open("ab") as stream:
            stream.write(b"x")
    events = ["tick,step,sim_time,event,grip,dz,dur,id"]
    marks = [f"step,cycle,event\n{ORIGIN},2300,origin", "5800,2320,secret_policy"]
    if case == "guard":
        k = ORIGIN + 150
        events.append(f"30,{k},{k / 500},safety_stop:self_collision,0,0,0,0")
        marks.append(f"{k},{k * 2 // 5},SAFETY_STOP:self_collision")
    else:
        cmds = [(3940, "grip", 0, 0), (4000, "grip", 0.044, 0), (4010, "submit", 0.044, 0.1)]
        if release:
            cmds.append((4100, "release", 0.044, 0))
            marks.append(f"{ORIGIN + 20500},10500,HOLD")
        for t, event, jaw, dz in cmds:
            k = ORIGIN + 5 * t
            events.append(f"{t},{k},{k / 500},{event},{jaw},{dz},0.2,{t}")
    if case != "no_end":
        marks.append(f"END,{len(data) * 2 // 5},simulation_end")
    if case == "after_end":
        marks.append(f"{n},{n * 2 // 5},intent")
    (folder / "markers.csv").write_text("\n".join(marks) + "\n")
    (folder / "events.csv").write_text("\n".join(events) + "\n")
    (folder / "record.json").write_text("unreadable policy and forged verified result")
    return {
        name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in scoring.blind.FILES
    }


def _score(tmp_path, case, code=0):
    sources = _write(tmp_path, case)
    params = dict(binding=BINDING, evidence_kind="synthetic", sources=sources)
    dest = tmp_path / "score.json"
    sha = scoring.seal_raw(
        tmp_path, dest, template="F4", origin_step=ORIGIN, exit_code=code, **params
    )
    assert "secret_policy" not in dest.read_text()
    return scoring.read_raw(dest, sha, **params)


@pytest.mark.parametrize("case,timing", [("clean", 40202), ("held", 40202), ("interrupted", 42000)])
def test_final_stable_window_and_actual_retreat(tmp_path, case, timing):
    score = _score(tmp_path, case)
    assert score["integrity_fault"] is False
    assert score["at42"] is score["measured_exit42"] is score["delivered_exit42"] is True
    assert score["stable_delivery_ms"] == timing
    assert score["facts"]["first_window_ms"] == 40202
    assert score["primary"]["tail_steps"] == [END - 100, END]
    assert score["goals"] == [[0, [0.425, 1.18]], [1060, [0.425, 0.74]]]
    assert "receipt" not in score and "full_acceptance" not in score and "J" not in score


@pytest.mark.parametrize("case", ["pad", "speed", "old_goal", "no_lift", "unsafe"])
def test_delivery_requires_each_end_condition(tmp_path, case):
    score = _score(tmp_path, case)
    assert score["integrity_fault"] is False
    assert score["at42"] is score["delivered_exit42"] is False
    assert score["collision"] is (case == "unsafe")
    assert score["stable_delivery_ms"] is None


def test_exit_and_delivery_are_independent(tmp_path):
    score = _score(tmp_path, "no_exit")
    assert score["at42"] is True
    assert score["measured_exit42"] is score["delivered_exit42"] is False


@pytest.mark.parametrize(
    "case,code",
    [
        ("no_end", 0),
        ("after_end", 0),
        ("lost_drain", 0),
        ("malformed", 0),
        ("torn", 0),
        ("clean", None),
        ("clean", 1),
        ("clean", False),
    ],
)
def test_unscorable_denominator(tmp_path, case, code):
    score = _score(tmp_path, case, code)
    assert score["integrity_fault"] is True
    assert score["at42"] is score["measured_exit42"] is None


def test_guard_does_not_disappear_on_short_stream(tmp_path):
    score = _score(tmp_path, "guard", 2)
    assert score["safety_stop"] is score["collision"] is True
    assert score["at42"] is False
    assert score["integrity_fault"] is False


def test_no_relabel_or_replacement(tmp_path):
    sources = _write(tmp_path, "clean")
    (tmp_path / "states.bin").write_bytes(b"")
    args = dict(binding=BINDING, sources=sources, evidence_kind="synthetic")
    dest = tmp_path / "anonymous.json"
    kwargs = dict(template="F4", origin_step=ORIGIN, exit_code=0, **args)
    sha = scoring.seal_raw(tmp_path, dest, **kwargs)
    assert json.loads(dest.read_bytes())["reason"] == "sources"
    with pytest.raises(FileExistsError):
        scoring.seal_raw(tmp_path, dest, **kwargs)
    with pytest.raises(ValueError, match="source index"):
        scoring.read_raw(dest, sha, **args)
    with pytest.raises(ValueError, match="foreign"):
        scoring.read_raw(dest, sha, **{**args, "evidence_kind": "R47-P"})


@pytest.mark.parametrize(
    "case",
    [
        "complete",
        "no_exit",
        "foreign_attempt",
        "foreign_task",
        "missing",
        "late",
        "early",
        "untrusted",
        "changed",
        "missing_score",
        "wrong_kind",
        "wrong_binding",
    ],
)
def test_synthetic_settlement_is_attempt_scoped(tmp_path, case):
    assignment = Assignment(MobileRequest("trial", goal_xy=(0.425, 1.18)))
    dest = tmp_path / "sealed.json"
    args = dict(at42=True, measured_exit42=case != "no_exit")
    sha = scoring.seal_synthetic(dest, assignment, **args)
    with pytest.raises(FileExistsError):
        scoring.seal_synthetic(dest, assignment, **args)
    assert assignment.attempt_id not in dest.read_text()
    if case == "foreign_attempt":
        assignment = Assignment(assignment.request)
    elif case == "changed":
        dest.write_text("{}")
    elif case == "missing_score":
        dest.unlink()
    elif case in ("wrong_kind", "wrong_binding"):
        obj = json.loads(dest.read_bytes())
        obj.update(
            {"evidence_kind": "historical"} if case == "wrong_kind" else {"binding": BINDING}
        )
        dest.write_text(json.dumps(obj))
        sha = hashlib.sha256(dest.read_bytes()).hexdigest()
    tick = {"late": 4201, "early": 1079}.get(case, 4100)
    task = "not_this_one" if case == "foreign_task" else "trial"
    current = TaskResult(task, "verified", "delivery", tick, True)
    evidence = scoring.settle_synthetic(
        dest,
        sha,
        assignment,
        None if case == "missing" else scoring.AttemptReceipt(assignment, current),
        full_acceptance=case != "untrusted",
    )
    public = _terminal(assignment, current, evidence)
    assert public["complete"] is (case == "complete")
    assert public["status"] == ("verified" if case in {"complete", "no_exit"} else "unknown")
