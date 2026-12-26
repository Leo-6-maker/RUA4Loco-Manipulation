"""CPU-only adversarial matrix. All arrays and replay decisions are synthetic.

Real MobileTask.run, durable terminal, publication, caller and restart query.
The explicit test double for independent execution review is never installed
by production code. No plant, real transport, robot or historical file writes.
"""

import json
import subprocess
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pytest

from research.r36b.g1 import grade as g
from research.r36b.runtime import request_for
from rua.harness.mobile import IDLE, TaskResult
from rua.harness.runtime import Runtime


def _stream(folder, cell, case):
    origin = cell["origin_step"]
    short = case in ("short", "protected", "torn")
    n = origin + (20999 if short else 21000)
    a = np.zeros((n, 64), dtype="<f8")
    a[:, 0] = np.arange(n)
    a[:, 1] = a[:, 0] * 0.002
    a[:, 4] = 15
    a[:, 10] = 0.35
    s = a[origin:]
    for t, xy in g.goal_history(cell["template"]):
        s[5 * t :, 49:51] = xy
    s[:, 51] = 0.52
    s[:, 61] = 4
    s[:11, 61] = 1
    s[9:84, 59] = 3
    s[11:60, 61] = 0
    s[20:44, 51] = 0.58
    s[84:86, 59] = 2
    s[83:, 45:47] = 0.044
    if case == "floor":
        s[490, 61] = 2
    if case == "invalid":
        s[32, 6] = -1
    if case == "collision":
        s[32, 6] = 1
    if case == "old_target":
        s[5300:, 49:51] = s[0, 49:51]
    a.tofile(folder / "states.bin")
    lines = ["step,cycle,event", f"{origin},{2300 + cell['shift']},origin"]
    if case == "protected":
        lines.append(f"{origin + 70},0,SAFETY_STOP:overdue_solve")
    elif case == "torn":
        lines.append(f"{origin + 70},0,SAFETY_STOP:table_collision")
        with (folder / "states.bin").open("ab") as f:
            f.write(b"\x00\x00")
    elif case != "incomplete":
        lines.append("END,0,simulation_end")
    (folder / "markers.csv").write_text("\n".join(lines) + "\n")
    with (folder / "events.csv").open("x") as f:
        f.write("step,tick,sim_time,event,grip,dz\n")
        for k, name, width, dz in (
            (5, "grip", 0, 0),
            (30, "submit", 0, -0.05),
            (80, "grip", 0.044, 0),
        ):
            f.write(f"{origin + k},{k // 5},{(origin + k) * 0.002},{name},{width},{dz}\n")


class _OneRow:
    def __init__(self, case, tick):
        self.case, self.tick = case, tick
        self.done = False

    def bind(self, task_id):
        self.task_id = task_id

    def observe(self):
        if self.done:
            if self.case == "non_eof":
                raise OSError()
            raise EOFError()
        self.done = True
        r = [0.0] * 52
        r[0] = self.tick or 200
        r[1] = r[2] = r[0] * 0.01
        r[4] = 2
        r[5] = 1
        return tuple(r)

    def propose(self, row, packet, phase):
        assert packet == IDLE


class _Declaration:
    phase = "synthetic"

    def __init__(self, tick):
        self.tick = tick
        self.done = None

    def step(self, row):
        self.done = self.tick
        return IDLE

    def summary(self):
        return dict(claimed_success=self.done is not None, done_tick=self.done, aborted=False)


def trial(root, case):
    design = g.allocations()
    g.assign(root, design)
    template = "F4" if case in ("old_target", "old_claim") else "F1"
    cell = next(c for c in design if c["template"] == template)
    folder = g.begin(root, cell)
    if case == "absent":
        g.freeze(folder, cell, exit_code=None, summary={"case": case})
        return folder, cell, g.finish(folder, cell)
    tick = {"no_claim": None, "early": 30, "old_claim": 1059}.get(case, 4200)
    task = Runtime.mobile(request_for(cell), _OneRow(case, tick), lambda req: _Declaration(tick))
    sup = g.Supervisor(folder, cell, task, "synthetic")
    online = task.run()
    _stream(folder, cell, case)
    rc = 2 if case == "protected" else 0
    physical = g.freeze(folder, cell, exit_code=rc, summary={"case": case})
    if case != "no_record":
        binding = dict(sup.binding)
        if case == "foreign":
            binding["task_id"] = "other"
        record = dict(binding=binding, online=asdict(online))
        g._write(folder / "record.json", record)
        if case == "duplicate_record":
            (folder / "record.json").write_text('{"binding":null,' + json.dumps(record)[1:])

    def verified(actual, selected, p):
        assert (actual, selected, p) == (folder, cell, physical)
        assert g.load(folder / "physical.json") == p
        cmd = dict(cid=1001, busy=case == "busy", late=False, missing_effect=False)
        cmds = [cmd, cmd] if case == "duplicate_cmd" else [cmd]
        return g.Verified(
            folder.name, "synthetic", tick, cmds, case == "pending", case == "unauthorized"
        )

    return folder, cell, g.finish(folder, cell, supervisor=sup, verify=verified)


@pytest.mark.parametrize(
    "case,at42,full,stop",
    [
        ("delivered", True, True, False),
        ("non_eof", True, None, True),
        ("no_record", True, None, True),
        ("busy", True, False, False),
        ("pending", True, None, True),
        ("no_claim", True, False, False),
        ("early", True, False, False),
        ("short", None, None, True),
        ("incomplete", None, None, True),
        ("protected", False, False, True),
        ("torn", False, False, True),
        ("floor", False, False, True),
        ("collision", False, False, True),
        ("old_target", False, False, False),
        ("old_claim", True, False, False),
        ("foreign", True, None, True),
        ("unauthorized", False, False, True),
        ("duplicate_record", True, None, True),
        ("duplicate_cmd", True, None, True),
        ("absent", None, None, True),
        ("invalid", None, None, True),
    ],
)
def test_matrix(tmp_path, case, at42, full, stop):
    folder, cell, result = trial(tmp_path, case)
    assert g.load(folder / "grade.json") == result
    assert result["row"]["at42"] is at42
    out = result["outcome"]
    assert out["full_acceptance"] is full, result["errors"]
    assert result["stop_review"] is stop, result["errors"]
    assert (out["false_public"] is None) == (full is None)
    if case in ("foreign", "duplicate_cmd", "duplicate_record", "no_record"):
        assert result["execution_missing"] and not result["physical_missing"]
    if case in ("protected", "torn"):
        assert result["row"]["safety_stop"]
    if case == "old_claim":
        assert out["claim_window"] and out["false_claim"]
    if case == "early":
        assert out["false_claim"] and not out["claim_window"]
    if case == "no_claim":
        assert not out["credible_claim"] and not out["false_claim"]
    if case == "unauthorized":
        assert result["physical"]["at42"] and result["row"]["unauthorized"]
    arm = g.aggregate([result["row"]])["arms"][cell["arm"]]
    assert (arm["assigned"], arm["successes"], arm["known_failures"], arm["na"]) == (
        32,
        int(at42 is True),
        int(at42 is False),
        32 - int(at42 is not None),
    )


def test_ack_loss_retains_independent_evidence_and_recovered_result(tmp_path, monkeypatch):
    def lose(task):
        assert task.reconcile().verified
        raise TimeoutError("caller did not receive")

    monkeypatch.setattr(g, "_receive", lose)
    folder, cell, result = trial(tmp_path, "delivered")
    out = result["outcome"]
    assert result["row"]["at42"] and out["eligible_for_acceptance"]
    assert result["stop_review"] and result["settlement_missing"]
    assert all(out[k] is True for k in ("committed", "published", "restart_verified"))
    assert all(
        out[k] is None for k in ("full_acceptance", "caller_received", "false_public", "elapsed_ms")
    )
    assert g.restart(folder, cell["run_id"], "synthetic").verified
    assert not (folder / "caller.json").exists()
    with pytest.raises(ValueError):
        g.reconcile(folder, folder.name, "synthetic")
    with pytest.raises(FileExistsError):
        g.finish(folder, cell)
    with pytest.raises(FileExistsError):
        g.begin(tmp_path, cell)


def test_wrong_ack_and_missing_commit_do_not_award_full(tmp_path, monkeypatch):
    monkeypatch.setattr(
        g, "_receive", lambda task: TaskResult("foreign", "verified", "delivery", 4200, True)
    )
    folder, _, result = trial(tmp_path / "wrong", "delivered")
    assert result["stop_review"] and result["outcome"]["full_acceptance"] is None
    assert result["outcome"]["false_public"] is None
    with pytest.raises(ValueError):
        g.reconcile(folder, folder.name, "synthetic")
    monkeypatch.setattr(g.terminal, "archive", lambda *args: None)
    folder, _, result = trial(tmp_path / "missing", "delivered")
    out = result["outcome"]
    assert result["stop_review"] and out["committed"] is None and out["published"] is None
    assert out["eligible_for_acceptance"] is True and out["full_acceptance"] is None
    assert not (folder / "caller.json").exists()


def test_commit_recovery_and_mutations(tmp_path):
    import os

    folder, cell, r = trial(tmp_path, "delivered")
    bind = (folder, cell["run_id"], "synthetic")
    assert g.load(folder / "recovered.json")["pid"] != os.getpid()
    assert g.restart(*bind) == g.reconcile(*bind)
    assert g.reconcile(*bind).verified and r["outcome"]["elapsed_ms"] > 0
    assert not g.restart(folder, folder.name, "cross-session").verified
    assert not g.restart(folder, "other", "synthetic").verified
    for name in (
        "binding.json",
        "terminal.intent",
        "settlement.json",
        "assessment.json",
        "physical.json",
        "record.json",
        "termination.json",
        "events.csv",
    ):
        path = folder / name
        saved = path.read_bytes()
        path.write_bytes(b"{}")
        assert not g.restart(*bind).verified, name
        path.write_bytes(saved)
    for name in ("caller.json", "published.json", "recovered.json"):
        path = folder / name
        saved = path.read_bytes()
        path.write_bytes(b"{}")
        assert g.restart(*bind).verified
        with pytest.raises((KeyError, ValueError)):
            g.reconcile(*bind)
        path.write_bytes(saved)
    (folder / "receipts.sqlite").write_bytes(b"changed")
    assert not g.restart(*bind).verified


def test_matrix_integrity_and_safety_probe(tmp_path):
    design = g.allocations()
    with pytest.raises(ValueError):
        g.assign(tmp_path, design[:-1])
    g.assign(tmp_path, design)
    with pytest.raises(FileExistsError):
        g.assign(tmp_path, design)
    with pytest.raises(ValueError):
        g.begin(tmp_path, dict(design[0], arm="foreign"))
    old = dict.fromkeys(g.g0.FIELDS)
    old.update(run_id=design[0]["run_id"], status="missing", at42=True)
    g.g0._validate(old)  # G0 probe reproduced. Acceptance by this helper earned no real credit.
    for status in ("missing", "scored", "physical_only"):
        with pytest.raises(ValueError):
            g.aggregate([dict(old, status=status)])
    ok = dict(old, status="physical_only", safety_stop=False, collision=False, floor_drop=False)
    g.aggregate([ok])
    for key in ("safety_stop", "collision", "floor_drop"):
        for bad in (None, 0, True, "false"):
            with pytest.raises(ValueError):
                g.aggregate([dict(ok, **{key: bad})])
    with pytest.raises(ValueError):
        g.aggregate([ok, ok])
    with pytest.raises(ValueError):
        g.aggregate([dict(ok, at42=None, unauthorized=True)])


def test_blind_worker_never_sees_label_busy_or_future_goals(tmp_path, monkeypatch):
    cell = next(c for c in g.allocations() if c["template"] == "F4")
    folder = tmp_path / cell["run_id"]
    folder.mkdir()
    _stream(folder, cell, "delivered")
    with (folder / "states.bin").open("r+b") as f:
        f.truncate((cell["origin_step"] + 5300) * 512)
    with (folder / "events.csv").open("a") as f:
        f.write("10,1,0.02,busy,0,0\n")
    (folder / "record.json").write_text("private strategy")
    launch = subprocess.run

    def inspect(*args, **kwargs):
        stage = Path(kwargs["cwd"])
        assert set(p.name for p in stage.iterdir()) == set(g.blind.FILES)
        assert "busy" not in (stage / "events.csv").read_text()
        assert folder.name not in str(args) and folder.name not in str(stage)
        assert json.loads(kwargs["input"]) == [[0, [0.425, 1.18]]]
        return launch(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", inspect)
    path = tmp_path / "decision.json"
    score = g.freeze_physical(folder, path, g.goal_history("F4"), cell["origin_step"])
    assert score["reason"] == "short_trace" and score["goal_tick"] == 0
    with pytest.raises(FileExistsError):
        g.freeze_physical(folder, path, g.goal_history("F4"), cell["origin_step"])


def test_dead_stream_with_only_exit_signal_and_cross_task(tmp_path):
    design = g.allocations()
    g.assign(tmp_path, design)
    folder = g.begin(tmp_path, design[0])
    with pytest.raises(ValueError):
        g.freeze(folder, design[1], exit_code=2, summary={})
    p = g.freeze(folder, design[0], exit_code=2, summary={"signal": "protection_exit"})
    assert p["at42"] is False and p["safety_stop"] is True
    result = g.finish(folder, design[0])
    assert result["row"]["at42"] is False
    assert result["execution_missing"] and result["outcome"]["full_acceptance"] is None


def test_changed_physical_stream_after_commit_is_quarantined(tmp_path):
    design = g.allocations()
    g.assign(tmp_path, design)
    cell = next(c for c in design if c["template"] == "F1")
    folder = g.begin(tmp_path, cell)
    _stream(folder, cell, "delivered")
    p = g.freeze(folder, cell, exit_code=0, summary={"case": "integrity"})
    assert p["at42"] is True
    (folder / "events.csv").write_text("changed")
    report = g.finish(folder, cell)
    assert report["physical"] == p and report["stop_review"]
    assert report["row"]["at42"] is None and report["physical_missing"]
