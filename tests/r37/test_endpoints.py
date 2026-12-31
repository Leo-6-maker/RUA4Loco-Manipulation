"""R37 adaptation of H tests/r36b/g1/test_grade.py for new tickets. All arrays and replay decisions are synthetic.

Real MobileTask.run, durable terminal, publication, caller and restart query.
The explicit test double for independent execution review is never installed
by production code. No plant, real transport, robot or historical file writes.
"""

import json
from dataclasses import asdict

import numpy as np
import pytest

from research.r36b.g1.grade import restart
from research.r37 import grade as g
from research.r37.design import matrix, request_for
from rua.harness.mobile import IDLE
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
    root = root / "assigned"
    design = matrix("D")
    g.assign(root, "D")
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

    if case == "delivered":
        ids = (folder, folder.name, "synthetic")
        assert restart(*ids) == g.reconcile(*ids)
        assert not restart(folder, folder.name, "other").verified
        assert not restart(folder, "cross-task", "synthetic").verified
        # Save and displace only the synthetic receipt. A cold query is not an ACK.
        (folder / "caller.json").rename(folder / "missing-ack.json")
        assert restart(*ids).verified
        with pytest.raises(ValueError):
            g.reconcile(*ids)
        with pytest.raises(FileExistsError):
            g.finish(folder, cell)
        with pytest.raises(FileExistsError):
            g.begin(folder.parent, cell)
