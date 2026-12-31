# 独立复核者 joint_readonly 原始脚本

复算命令与证据范围见 [首差核验](PREFIX.md)。下方原件按原字节收录。

~~~python
"""joint_readonly, no SDK, no simulation, no grant."""

import csv
import hashlib
import json
import struct
import tempfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from research.r36a.g1 import selector_h2_v2 as a
from research.r36b.allocation import active_goal, goal_version
from research.r36b.g1 import grade
from research.r36b.g1.provider import Common, Descent
from research.r36b.policy import H2Plugin
from rua.harness.mobile import MobileRequest
from rua.harness.receipts import Unresolved


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


plugin = H2Plugin(a.select, sha(a.__file__), 18, False)
A = Path("reports/r36a/g1")
cases = json.loads((A / "inputs.json").read_text())["fixtures"]
out = dict(
    actor="joint_readonly",
    new_starts=0,
    scope="independent CPU, synthetic fixtures and A2CF geometry; no SDK, ACK or grant",
    source={
        str(p): sha(p)
        for p in [
            A / "inputs.json",
            A / "expected.json",
            "independent.csv",
            "research/r34/policies34.py",
            "research/r36b/g1/provider.py",
            "research/r36a/g1/selector_h2_v2.py",
            "research/r36b/g1/grade.py",
        ]
    },
)


def model(k, goal, phase, t, it=0, n=0, epoch=1):
    m = Common(MobileRequest("ind", goal_xy=goal), k, h2=plugin if k == "H2" else None)
    c = m._model
    c._go(phase, t)
    c.sub_iters = it
    c.last_cmd_tick = t - 60
    c.recovery_attempts = n
    m._last = (t - 35, 0.0, epoch)
    m._selected_at = t - 35
    return m


def frame(m, r, t, s, v=1, select=True, goal=(0.425, 0.9)):
    z = list(r)
    z[0] = t
    z[1] = z[2] = (5750 + 5 * t) * 0.002
    z[3] = int(1e9 + 1e7 * t)
    f = SimpleNamespace(
        tick=t,
        source_tick=s,
        dropped=t != s + 3,
        missing=False,
        row=tuple(z),
        gap=0,
        protected=False,
        arrival_ns=int(z[3]),
        vision_age_ms=(t - s) * 10.0,
    )
    m.ingest(f, v)
    if select:
        return m.propose(
            f.row, goal_xy=goal, goal_version=v, vision_tick=s, vision_age_ms=f.vision_age_ms
        )


def accept(m, p):
    m.commit(p)
    if p.cid:
        ns = m.current.arrival_ns
        m.sent(p, dict(send_ns=ns + 5, end_ns=ns + 8, latest_tick=p.tick))


def fx(case, k):
    z = case["initial_state"]
    frames = case["frames"]
    m = model(
        k, tuple(case["goal_xy"]), z["phase"], z["phase_enter_tick"], z["sub_iters"], z["attempts"]
    )
    ctrl = m._model
    ctrl.cid = z["cid"]
    ctrl.last_cmd_tick = z["last_cmd_tick"]
    m._last = (ctrl.last_cmd_tick, 0.0, z["epoch"])
    m._selected_at = ctrl.last_cmd_tick
    m._selected = tuple(z["last_observed_active"])
    m.scope = (z["epoch"], 1, 0)
    m._previous = (ctrl.cid, 1, z["epoch"], "sent")
    if d := z["last_applied_descent"]:
        m.descent = m.last_active_descent = Descent(
            ctrl.cid,
            z["epoch"],
            1,
            ctrl.last_cmd_tick,
            (None, None, d["start_ee_z_m"]),
            (None, None, d["target_ref_dz_m"]),
            active_tick=m._selected[-1],
        )
        m.sent_bound = (ctrl.last_cmd_tick, None)
    for h in z["initial_d2_history"]:
        rr = [0.0] * 52
        rr[33:36] = h["obj_vel_ms"]
        rr[37] = h["obj_support_est"]
        m.sources.push(
            SimpleNamespace(
                tick=h["tick"],
                row=rr,
                source_tick=h["vision_source_tick"],
                dropped=False,
                missing=False,
                gap=0,
            ),
            m.scope,
        )
    m.samples = tuple(z["initial_d2_history"])
    if not m.samples and not frames[0]["vision_usable"]:
        m.sources._last, m.sources._published = (
            frames[0]["vision_source_tick"],
            frames[0]["vision_last_update_tick"],
        )
    reference = deepcopy(ctrl)
    result = []
    for f in frames:
        row = f["row"]
        assert abs((5750 + 5 * f["tick"]) * 0.002 - row[1]) < 1e-12
        p = frame(m, row, f["tick"], f["vision_source_tick"])
        result.append((p.tick, p.phase, p.epoch, p.cid, list(p.packet)))
        if k != "H2":
            expected = reference.step(tuple(row))
            assert (
                struct.pack("<12d", *expected) == struct.pack("<12d", *p.packet)
                and p.phase == reference.phase
            )
        if p.cid:
            break
        m.commit(p)
    return result


traces = {c["fixture_id"]: {k: fx(c, k) for k in ("B1", "H1", "H2")} for c in cases}
for e in json.loads((A / "expected.json").read_text())["cases"]:
    for k, seq in traces[e["fixture_id"]].items():
        ref = e["by_policy"]["H2_full" if k == "H2" else k]["trace"]
        for (tick, phase, epoch, cid, pkt), row in zip(seq, ref, strict=True):
            assert (tick, phase, epoch, cid) == (
                row["tick"],
                row["phase_after"],
                row["epoch"],
                row["cid"],
            )
            assert [round(x, 12) for x in pkt] == row["packet_12d"]
out["fx"] = {key: {k: seq[-1] for k, seq in v.items()} for key, v in traces.items()}


def new_descent(t=2600, goal=(0.425, 0.9)):
    m = model("H2", goal, "DESCEND_PLACE", t - 70, it=3)
    row = cases[0]["frames"][0]["row"][:]
    row[6] = 0
    row[9] = goal[1]
    row[31] = goal[1] + 0.001
    for j in range(t - 7, t):
        frame(m, row, j, j - 3, select=False)
    p = frame(m, row, t, t - 3, goal=goal)
    assert p.packet[0] == 1
    return m, row, p


def test_wait(dz):
    m, r, p = new_descent()
    accept(m, p)
    start = r[10]
    for i in range(1, 47):
        r[7] = int(i <= 45)
        r[6] = p.cid
        r[10] = start - dz * min(i, 45) / 45000
        q = frame(m, r, 2600 + i, 2597 + i)
        if i <= 45:
            assert not q.cid and m.descent.start_xyz_m[2] == start
            accept(m, q)
    if not q.cid:
        accept(m, q)
        q = frame(m, r, 2647, 2644)
    assert (q.tick, q.packet[0]) == ((2647, 3) if dz < 2 else (2646, 1))
    return dict(start=start, end=r[10], dz_mm=dz, op=q.packet[0], tick=q.tick)


out["busy"] = [test_wait(d) for d in (0.7, 3.1, -2.7)]
m, r, p = new_descent()
m.withdraw(p, "arm_busy")
r[5] = 2
q = frame(m, r, 2601, 2598)
assert q.epoch == 2 and q.cid == p.cid + 1
try:
    m.commit(p)
except Unresolved as e:
    out["retired"] = str(e)
else:
    raise AssertionError
accept(m, q)
assert m.descent.cid == q.cid


def f4(switch):
    m, r, p = new_descent(1058, (0.425, 1.18))
    accept(m, p)
    r[6:8] = [p.cid, 1]
    q = frame(m, r, 1059, 1056, goal=(0.425, 1.18))
    accept(m, q)
    t = 1060 if switch else 1059
    w = frame(m, r, 1060, 1057, goal_version("F4", t), goal=active_goal("F4", t))
    return [p.packet, q.packet, w.packet]


out["F4"] = [f4(False), f4(True)]
left, right = out["F4"]
assert left[:2] == right[:2] and left[2][0] == 0 and right[2][0] == 2
print(out["busy"])
out["geometry"] = {}
for row in csv.DictReader(open("independent.csv")):
    key = row["candidate_id"]
    out["geometry"][key] = []
    t = int(row["fork_tick"])
    goal = tuple(json.loads(row["effective_slot_b_xy"]))
    obs = cases[3]["frames"][0]["row"][:]
    obs[15], obs[16], obs[42], obs[30], obs[31], obs[32] = [
        float(row["world_" + x])
        for x in ("base_x", "base_y", "base_yaw_rad", "obj_x", "obj_y", "obj_z")
    ]
    for extra in [0, 1, 2, 5]:
        m = model(
            "H2", goal, "VERIFY_TERMINAL", t - 70, n=int(row["recovery_attempts_before"]), epoch=2
        )
        for tt in range(t - extra - 2, t):
            frame(m, obs, tt, min(tt, t - extra) - 3, select=False)
        q = frame(m, obs, t, t - extra - 3, goal=goal)
        dx = float(row["body_dx_m"])
        dy = float(row["body_dy_m_signed"])
        arm = (
            abs(obs[42]) <= 0.35
            and 0.36 + 0.002 * extra <= dx <= 0.46 - 0.002 * extra
            and abs(dy) <= 0.165 - 0.004 * extra
            and 4200 - t >= 1020 + 10 * extra
        )
        xx, yy = map(float, (row["feasible_base_dock_x"], row["feasible_base_dock_y"]))
        need = 1500 if abs(yy - obs[16]) > 0.08 or obs[15] > 0.03 else 1120
        if abs(yy - goal[1]) > 0.165 or not 0.36 <= goal[0] - xx <= 0.46:
            need += 250
        base = 4200 - t >= need + 10 * extra and -0.25 <= xx <= 0.015 and 0.25 <= yy <= 1.35
        predicted = "ARM" if arm else "BASE" if base else "HOLD"
        actual = m.choices[-1]["action"]
        if not q.cid:
            accept(m, q)
            q = frame(m, obs, t + 1, t - 2, goal=goal)
        assert predicted == actual and q.packet[0] == {"ARM": 3, "HOLD": 4, "BASE": 5}[predicted], (
            key,
            predicted,
            actual,
        )
        out["geometry"][key].append(actual)
print("geometry", out["geometry"])
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    design = grade.allocations()
    grade.assign(path, design)
    c = design[2]
    folder = grade.begin(path, c)
    grade.freeze(folder, c, exit_code=None, summary={"case": "independent absent"})
    g = grade.finish(folder, c)
    sums = grade.aggregate([g["row"]])["arms"][c["arm"]]
    assert (
        g["row"]["at42"] is None
        and sums["assigned"] == 32
        and sums["successes"] == 0
        and g["stop_review"] is True
    )
    out["missing"] = [None, sums["assigned"], sums["successes"], g["stop_review"]]
out["script_sha256"] = sha(__file__)
out["geometry_source"] = (
    "18a96c3b30bb6414b680cab144f81f42b4324f35:reports/r35a/a2_cf/prelaunch_7state_table.csv"
)
out["execution_sha"] = "72916f103516e8b4bcb3913d1faa8d3416e48c9d"
out["command"] = (
    "PYTHONPATH=.:src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -B independent.py"
)
Path("independent.json").write_text(json.dumps(out, sort_keys=True, indent=2) + "\n")
~~~
