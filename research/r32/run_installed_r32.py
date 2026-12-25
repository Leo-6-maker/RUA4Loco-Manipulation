"""Study I (SYS0-R32): Installed ROS Reference Manager Paired P x S Confirmation.

Runs strictly SOLO on the exact installed ROS 2 Jazzy EETrajectoryManager +
go2_x5_ocs2_node + isolated MuJoCo consumer (ros29.py), with ALL 10.00 mm ball guards
and frozen controller binaries 100% unmodified.

Part I-A (Planning P): P0_r31_arc vs P1_fixed_ori_qp vs P3_joint_R
Part I-B (Information S on P3): P3_joint_K vs P3_joint_T vs P3_joint_R
Prefixes (disjoint from R31 (2,20) and (3,-24)):
  I1=(0,-12), I2=(1,-28), I3=(3,36), I4=(2,4)
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

R = Path("/home/leon/projects/rua-sys0-r32-harness")
P = R.parent
OUT_DIR = R / "outputs/SYS0-R32/installed_r32"
os.environ.update(
    R=str(R),
    P=str(P),
    Y=str(R / "research/r31"),
    O=str(OUT_DIR),
    B=str(P / "rua-sys0-r27-session/outputs/SYS0-R27/c01"),
    P28=str(P / "rua-sys0-r28-owner/outputs/SYS0-R28/c01"),
    P29=str(P / "rua-sys0-r29-goal/outputs/SYS0-R29/c01"),
    P30=str(P / "rua-sys0-r30-stop/outputs/SYS0-R30/c01"),
    W=str(P / "wbc_mujoco_minimal"),
    OMP_NUM_THREADS="1",
    OPENBLAS_NUM_THREADS="1",
)
for sub in [
    "scripts",
    "src",
    "research/r31",
    "research/r30",
    "research/r29",
    "research/r28",
    "research/r27",
    "research/r26",
    "research/r23",
]:
    sys.path.insert(0, str(R / sub))

import numpy as np  # noqa: E402
import series29 as bench  # noqa: E402
from measure31 import peak  # noqa: E402
from paired import load, norm  # noqa: E402
from quant28 import markers  # noqa: E402

BASE_ROS = Path(os.environ["P29"]) / "line/Vpost/ros29.py"

PREFIXES = [
    ("I1", 0, -12),
    ("I2", 1, -28),
    ("I3", 3, 36),
    ("I4", 2, 4),
]

POLICIES = [
    ("P0_r31_arc", 1520, False),
    ("P1_fixed_ori_qp", 1520, False),
    ("P3_joint_R", 2280, True),
    ("P3_joint_K", 2280, True),
    ("P3_joint_T", 2280, True),
]

HELPER_CODE = """
import numpy as _np

_INVJ = _np.array([
    [5.629165374797893, 0.12013295705131542, -0.17399177557737816],
    [0.20444289246281355, 4.09650199573876, 0.01424056534859043],
    [-0.30040945074997055, 0.003113263107696571, 1.4726615301284798],
])
_J = _np.linalg.inv(_INVJ)
_JTJ = _J.T @ _J
_DRIFT = _np.array([-0.5849043931767661, 0.3548583591982471, -0.021621700439511393])
_JORI = _np.array([[-77.2, -17.1], [0.7, 91.7], [-29.5, -22.5]])
_J_RELIEF_X = 0.425
_J_RELIEF_Y = 0.344
_J_Z_EFF = 0.679
_J_ZX = 0.036

def rot_rpy(q, dr, dp, dy):
    ang = math.hypot(dr, dp, dy)
    if ang < 1e-12:
        return list(q)
    if not math.isfinite(ang) or ang > 0.0260001:
        raise ValueError("rotation outside 1.49 deg probe")
    ax, ay, az = dr / ang, dp / ang, dy / ang
    s, c = math.sin(ang / 2), math.cos(ang / 2)
    rx, ry, rz, rw = ax * s, ay * s, az * s, c
    x, y, z, w = q
    return [
        rw * x + rx * w + ry * z - rz * y,
        rw * y - rx * z + ry * w + rz * x,
        rw * z + rx * y - ry * x + rz * w,
        rw * w - rx * x - ry * y - rz * z,
    ]

def step_asym(delta_mm, dp, dy, stage, use_drift=True):
    ori_mm = _JORI @ _np.array([dp, dy], dtype=float)
    bias = _np.array([0.34, -0.02, 0.25]) if stage == 1 else _np.array([0.29, -0.05, 0.05])
    drift_term = _DRIFT if use_drift else _np.zeros(3)
    req0 = _np.array(delta_mm, dtype=float) - drift_term - bias
    if stage == 1:
        base_step = _INVJ @ req0
        rem = -ori_mm
        dst_x = rem[0] / (_J_RELIEF_X if rem[0] < 0 else (1.0 / _INVJ[0, 0]))
        dst_y = rem[1] / (_J_RELIEF_Y if rem[1] > 0 else (1.0 / _INVJ[1, 1]))
        dst_z = (rem[2] - _J_ZX * dst_x) / _J_Z_EFF
        return (base_step + _np.array([dst_x, dst_y, dst_z])).tolist()
    req = req0 - ori_mm
    st = _np.zeros(3)
    st[0] = req[0] / (_J_RELIEF_X if req[0] < 0 else 0.36)
    st[1] = req[1] / (_J_RELIEF_Y if req[1] > 0 else 0.30)
    st[2] = (req[2] - _J_ZX * st[0]) / _J_Z_EFF
    return st.tolist()

def project_jac_qp(d_rel_mm, step_mm, radius=9.85):
    d_rel = _np.array(d_rel_mm, dtype=float)
    end_ideal = d_rel + _np.array(step_mm, dtype=float)
    if float(_np.linalg.norm(end_ideal)) <= radius:
        return list(step_mm)
    rhs = _JTJ @ end_ideal
    lo, hi = 0.0, 200.0
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        u = _np.linalg.solve(_JTJ + mid * _np.eye(3), rhs)
        if float(_np.linalg.norm(u)) > radius:
            lo = mid
        else:
            hi = mid
    u = _np.linalg.solve(_JTJ + hi * _np.eye(3), rhs)
    return (u - d_rel).tolist()
"""


def make_ros_source(policy: str) -> str:
    a = BASE_ROS.read_text()
    a = a.replace("def yaw(q, angle):", HELPER_CODE + "\ndef yaw(q, angle):")
    a = a.replace(
        "    def offer(n, row, reverse=False):",
        "    origin31=[]\n    def offer(n, row, reverse=False):",
    )
    prefix = a.index("        end[2] += amount * 0.001")
    suffix = a.index("        gap = math.dist(old[:3],xyz)", prefix)
    is_p3 = policy.startswith("P3_")
    snippet = f"""        dp_cur, dy_cur = 0.0, 0.0
        d_mm = [(old[i] - xyz[i]) * 1000.0 for i in range(3)]
        # Filtered TCP pose (250 ms rolling mean of recent 50 samples) to reject instantaneous RL bounce
        if len(samples) >= 50:
            xyz_filt = [sum(v[6 + j] for v in samples[-50:]) / 50.0 for j in range(3)]
        else:
            xyz_filt = list(xyz)
        if n == 1000:
            assert not origin31
            origin31.extend(xyz)
            if "{policy}" == "P0_r31_arc":
                target = [origin31[0], origin31[1], origin31[2] + 0.005]
                req = _np.array([1000 * (target[i] - xyz[i]) for i in range(3)]) - _DRIFT - _np.array([0.34, -0.02, 0.25])
                step = (_INVJ @ req).tolist()
            elif "{policy}" == "P1_fixed_ori_qp":
                target = [origin31[0] + 0.00018, origin31[1] - 0.00010, origin31[2] + 0.00478]
                req = _np.array([1000 * (target[i] - xyz[i]) for i in range(3)]) - _DRIFT - _np.array([0.34, -0.02, 0.25])
                step = (_INVJ @ req).tolist()
            else:
                # P3_joint_* (identical Stage 1 across R, K, T: dp=-0.020, dy=-0.008 rad -> 1.23 deg <= 1.49 deg!)
                dp_cur, dy_cur = -0.020, -0.008
                target = [origin31[0], origin31[1], origin31[2] + 0.00506]
                tgt_d = [1000 * (target[i] - xyz[i]) for i in range(3)]
                step = step_asym(tgt_d, dp_cur, dy_cur, 1, use_drift=True)
            record("plan_s1", n, "{policy}", dp_cur, dy_cur, d_mm, step)
        elif n == 1760:
            final = [v[6:9] for v in samples[-241:]]
            peak31 = max(math.dist(x, [*origin31[:2], origin31[2] + 0.005]) for x in final)
            record("predecessor", n, peak31)
            if len(final) != 241 or peak31 > 0.0005:
                return
            if "{policy}" == "P0_r31_arc":
                target = [origin31[0], origin31[1], origin31[2] + 0.002]
                req = _np.array([1000 * (target[i] - xyz[i]) for i in range(3)]) - _DRIFT - _np.array([0.58, -0.10, 0.10])
                step = (_INVJ @ req).tolist()
                end_rel = [d_mm[i] + step[i] for i in range(3)]
                en = math.hypot(*end_rel)
                if en > 9.80:
                    sc = 9.80 / en
                    step = [end_rel[i] * sc - d_mm[i] for i in range(3)]
            elif "{policy}" == "P1_fixed_ori_qp":
                target = [origin31[0], origin31[1], origin31[2] + 0.002]
                req = _np.array([1000 * (target[i] - xyz_filt[i]) for i in range(3)]) - _DRIFT - _np.array([0.58, -0.10, 0.10])
                step = project_jac_qp(d_mm, (_INVJ @ req).tolist(), radius=9.85)
            else:
                dp_cur, dy_cur = 0.0, -0.003
                target = [origin31[0], origin31[1], origin31[2] + 0.00350]
                if "{policy}" == "P3_joint_R":
                    tgt_d = [1000 * (target[i] - xyz_filt[i]) for i in range(3)]
                    step = step_asym(tgt_d, dp_cur, dy_cur, 3, use_drift=True)
                elif "{policy}" == "P3_joint_T":
                    # Wait-time-only: ignores measured xyz_filt, uses nominal -1.50 mm + drift schedule
                    step = step_asym([0.0, 0.0, -1.50], dp_cur, dy_cur, 3, use_drift=True)
                else:
                    # P3_joint_K: fixed non-adaptive nominal step without drift or live state
                    step = step_asym([0.0, 0.0, -1.50], dp_cur, dy_cur, 3, use_drift=False)
                end_rel = [d_mm[i] + step[i] for i in range(3)]
                en = math.hypot(*end_rel)
                if en > 9.85:
                    sc = 9.85 / en
                    step = [end_rel[i] * sc - d_mm[i] for i in range(3)]
            record("plan_s2", n, "{policy}", dp_cur, dy_cur, d_mm, step)
        elif n == 2520 and {is_p3}:
            dp_cur, dy_cur = 0.0, -0.003
            target = [origin31[0], origin31[1], origin31[2] + 0.00200]
            if "{policy}" == "P3_joint_R":
                tgt_d = [1000 * (target[i] - xyz_filt[i]) for i in range(3)]
                step = step_asym(tgt_d, dp_cur, dy_cur, 3, use_drift=True)
            elif "{policy}" == "P3_joint_T":
                step = step_asym([0.0, 0.0, -1.50], dp_cur, dy_cur, 3, use_drift=True)
            else:
                step = step_asym([0.0, 0.0, -1.50], dp_cur, dy_cur, 3, use_drift=False)
            end_rel = [d_mm[i] + step[i] for i in range(3)]
            en = math.hypot(*end_rel)
            if en > 9.85:
                sc = 9.85 / en
                step = [end_rel[i] * sc - d_mm[i] for i in range(3)]
            record("plan_s2b", n, "{policy}", dp_cur, dy_cur, d_mm, step)
        else:
            return
        record("r32", n, list(xyz), target, step, dp_cur, dy_cur)
        if math.dist(target, xyz) > 0.006001 or math.hypot(*step) > 10:
            record("outside", n)
            return
        end[:3] = [x + 0.001 * v for x, v in zip(old, step)]
        end[3:7] = rot_rpy(old[3:7], 0.0, dp_cur, dy_cur)
        amount = step[2]
        twist = 0.0
"""
    a = a[:prefix] + snippet + a[suffix:]
    old_loop = "            if twist:\n                v[3:7] = yaw(old[3:7], twist * u**3 * (10 - 15 * u + 6 * u * u))"
    new_loop = "            s_poly = u**3 * (10 - 15 * u + 6 * u * u)\n            if dp_cur != 0.0 or dy_cur != 0.0:\n                v[3:7] = rot_rpy(old[3:7], 0.0, dp_cur * s_poly, dy_cur * s_poly)"
    assert old_loop in a
    a = a.replace(old_loop, new_loop, 1)
    return a


def evaluate_run(d: Path, prefix_id: str, ph: int, shift: int, policy: str, two_hop: bool) -> dict:
    rec: dict = dict(
        id=d.name,
        prefix=prefix_id,
        phase=ph,
        shift=shift,
        policy=policy,
        two_hop=two_hop,
        done=False,
        clean=False,
        n_paths=0,
        first_mm=-1.0,
        handoff_mm=-1.0,
        second_mm=-1.0,
        max_ori_deg=-1.0,
        admissions=[],
        B_pass=0,
        B_total=0,
        max_cmd_age_ms=-1.0,
        error="",
    )
    if not (d / "events.json").exists() or not (d / "paths.json").exists():
        rec["error"] = "incomplete_island_run"
        return rec
    try:
        a, b = load(d)
        st = markers(d)
        resets = [kk for nn, kk, _ in st if nn == "reset_OCS2"]
        k = resets[-1] + 2500
        xyz = a[k:, 91:94]
        pos = 1000.0 * (xyz - xyz[0])
        f = norm(pos - [0, 0, 5])
        g = norm(pos - [0, 0, 2])
        paths = json.loads((d / "paths.json").read_text())
        ev = json.loads((d / "events.json").read_text())
        evi = (
            json.loads((d / "evidence.json").read_text()) if (d / "evidence.json").exists() else []
        )
        cmd = np.array(json.loads((d / "commands.json").read_text()))
        adm = [
            [e[2], round(e[3] * 1000, 2), round(e[4] * 1000, 2), e[5]]
            for e in ev
            if e[1] == "admission"
        ]
        pred = [round(e[3] * 1000, 4) for e in ev if e[1] == "predecessor"]
        s2_end = 5600 if two_hop else 3700
        R0 = a[k, 94:103].reshape(3, 3)
        ang_max = 0.0
        for si in range(k, min(len(a), k + s2_end + 1), 10):
            R1 = a[si, 94:103].reshape(3, 3)
            tr = float(np.clip((np.trace(R0.T @ R1) - 1.0) * 0.5, -1.0, 1.0))
            ang_max = max(ang_max, math.degrees(math.acos(tr)))
        bb = b[(b[:, 0] >= k) & (b[:, 17] > 0)]
        max_age_ms = float(np.max(cmd[bb[:, 17].astype(int) - 1, 3]) * 1e3) if len(bb) else -1.0
        # Independent 10.00 mm ball verification directly on all waypoints of every path!
        ball_ok = True
        max_wp_ball_mm = 0.0
        for i, (_t, _n, _, _old, doc, _goal) in enumerate(paths):
            pts = np.asarray([x["position"] for x in doc["ee"]["waypoints"]])
            q = k + i * 1900
            d_ball = float(norm(pts - a[q, 91:94]).max() * 1000.0)
            max_wp_ball_mm = max(max_wp_ball_mm, d_ball)
            if d_ball > 10.001 or float(norm(pts[-1] - pts[0]) * 1000.0) > 10.001:
                ball_ok = False
        first_mm = round(float(peak(f, 1800)), 4)
        handoff_mm = round(float(peak(f, 1900)), 4)
        second_mm = round(float(peak(g, s2_end)), 4) if len(g) > s2_end else -1.0
        expected_paths = 3 if two_hop else 2
        clean = bool(
            len(paths) == expected_paths
            and ball_ok
            and first_mm <= 0.5
            and handoff_mm <= 0.5
            and 0.0 <= second_mm <= 0.5
        )
        rec.update(
            done=True,
            clean=clean,
            n_paths=len(paths),
            expected_paths=expected_paths,
            first_mm=first_mm,
            handoff_mm=handoff_mm,
            second_mm=second_mm,
            first_vec=np.round(pos[1800] - [0, 0, 5], 3).tolist(),
            second_vec=np.round(pos[s2_end] - [0, 0, 2], 3).tolist() if len(pos) > s2_end else [],
            max_ori_deg=round(ang_max, 3),
            max_wp_ball_mm=round(max_wp_ball_mm, 3),
            ball_guard_intact=ball_ok,
            admissions=adm,
            predecessor_mm=pred,
            B_pass=int(sum(evi)),
            B_total=len(evi),
            max_cmd_age_ms=round(max_age_ms, 2),
        )
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"
    return rec


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t_all = time.monotonic()
    results = []
    total = len(PREFIXES) * len(POLICIES)
    idx = 0
    for pid, ph, shift in PREFIXES:
        for policy, ext, two_hop in POLICIES:
            idx += 1
            name = f"{pid}_{policy}"
            d = OUT_DIR / name
            if d.exists():
                shutil.rmtree(d)
            bench.root = OUT_DIR
            src = make_ros_source(policy)
            bench.source = lambda s=src: s
            orig_write, orig_island = bench.write, bench.island

            def w(path, x, _ext=ext, _ow=orig_write):
                if path.name == "scenario.json":
                    x["env"]["EXTEND"] = str(_ext)
                _ow(path, x)

            def isl(dd, script, slot, program, params, _ext=ext, _oi=orig_island):
                params["EXTEND"] = str(_ext)
                return _oi(dd, script, slot, program, params)

            bench.write, bench.island = w, isl
            t0 = time.monotonic()
            err = ""
            try:
                bench.run(name, "A", ph, shift)
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
            finally:
                bench.write, bench.island = orig_write, orig_island
            rec = evaluate_run(d, pid, ph, shift, policy, two_hop)
            if err and not rec["error"]:
                rec["error"] = err
            rec["wall_s"] = round(time.monotonic() - t0, 2)
            results.append(rec)
            (OUT_DIR / "installed_results.json").write_text(json.dumps(results, indent=2))
            print(
                f"[{idx:2d}/{total}] {name:20s} done={rec['done']} clean={rec['clean']} "
                f"paths={rec['n_paths']} s1={rec['first_mm']:.3f} ho={rec['handoff_mm']:.3f} "
                f"s2={rec['second_mm']:.3f} ori={rec['max_ori_deg']:.2f}deg "
                f"ball={rec.get('max_wp_ball_mm', -1):.2f}mm err={rec['error'][:40]}",
                flush=True,
            )

    print(f"\n=== STUDY I SUMMARY ({time.monotonic() - t_all:.1f}s) ===", flush=True)
    for policy, _, _ in POLICIES:
        sub = [r for r in results if r["policy"] == policy]
        n_clean = sum(1 for r in sub if r["clean"])
        n_done = sum(1 for r in sub if r["done"])
        s2s = [r["second_mm"] for r in sub if r["done"] and r["second_mm"] >= 0]
        oris = [r["max_ori_deg"] for r in sub if r["done"] and r["max_ori_deg"] >= 0]
        print(
            f"  {policy:18s}: clean={n_clean}/{len(sub)} done={n_done}/{len(sub)} "
            f"s2_mm={[round(x, 3) for x in s2s]} max_ori={[round(x, 2) for x in oris]}",
            flush=True,
        )


if __name__ == "__main__":
    main()
