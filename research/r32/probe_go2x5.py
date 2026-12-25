"""Live physical capability probes on frozen Go2-X5 (testbed32)."""

import os
import shutil
import socket
import struct
import subprocess
import time
from pathlib import Path

import numpy as np

ROOT = Path("/home/leon/projects/rua-sys0-r32-harness")
EXE = ROOT / "outputs/SYS0-R32/build/testbed32"
BENCH = Path(
    "/home/leon/projects/rua-native-sys0/outputs/SYS0/bench/20261221T121836.539464Z_696f35ec"
)
SCENE_EMPTY = BENCH / "scene.xml"
SCENE_TABLE = ROOT / "research/r32/scenes/scene_tabletop.xml"
TASK = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
URDF = Path(
    "/home/leon/projects/wbc_mujoco_minimal/install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
)
PROBE_DIR = ROOT / "outputs/SYS0-R32/probes"

CMD_STRUCT = struct.Struct("<11d")
FEED_STRUCT = struct.Struct("<38d")

# Local inverse Jacobian gain (from frozen OCS2 floating-base ratio: ~[0.18, 0.24, 0.68])
# Use conservative damped gain to map desired EE delta (m) -> OCS2 reference delta (m)
GAIN_XYZ = np.array([4.2, 3.6, 1.45])


def run_episode(
    name: str,
    scene: Path,
    duration_ticks: int,
    dist_lines: list[str],
    policy_fn,
    init_grip: float = 0.0,
    phase: int = 0,
    shift: int = 0,
):
    d = PROBE_DIR / name
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / "cache").mkdir()
    dist_file = d / "disturbances.txt"
    dist_file.write_text("\n".join(dist_lines) + "\n")

    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    token = 32001
    env = dict(
        os.environ,
        R32_ISLAND="1",
        CHANNEL=str(sock_cpp.fileno()),
        TOKEN=str(token),
        OCS2_CODEGEN_DIR=str(d / "cache"),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    cmd = [
        str(EXE),
        str(scene),
        str(TASK),
        str(d / "cache"),
        str(URDF),
        str(phase),
        str(shift),
        str(duration_ticks),
        str(dist_file),
        str(init_grip),
    ]
    t0 = time.monotonic()
    with (d / "plant.log").open("wb") as logf:
        proc = subprocess.Popen(
            cmd, cwd=d, env=env, pass_fds=[sock_cpp.fileno()], stdout=logf, stderr=logf
        )
        sock_cpp.close()
        sock_py.settimeout(30.0)
        state = {}
        try:
            while True:
                data = sock_py.recv(FEED_STRUCT.size)
                if not data:
                    break
                row = FEED_STRUCT.unpack(data)
                if row[29] > 0.5:  # safety stop
                    break
                reply = policy_fn(row, state, token)
                sock_py.sendall(CMD_STRUCT.pack(*reply))
        except (EOFError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            sock_py.close()
        rc = proc.wait()
    wall = time.monotonic() - t0
    st = np.fromfile(d / "states.bin", dtype="<f8").reshape(-1, 64)
    print(
        f"[{name}] rc={rc} wall={wall:.2f}s steps={len(st)} max_solve_ms={st[:, 63].max():.2f} "
        f"min_feet={int(st[st[:, 2] >= 2, 4].min()) if (st[:, 2] >= 2).any() else -1} "
        f"max_selfcol={int(st[:, 5].max())} max_tblcol={int(st[:, 6].max())}"
    )
    if rc != 0:
        print("  plant.log tail:", (d / "plant.log").read_text(errors="replace")[-300:])
        print("  markers tail:", (d / "markers.csv").read_text().splitlines()[-5:])
    return rc, st, d


def noop(token):
    return (0, 0, 0, 0, 0, 0, 0, 0, token, 0, 0)


def move_step_to(ee_obs, target_xyz, max_ref_step=0.14):
    err = np.asarray(target_xyz) - np.asarray(ee_obs)
    ref = err * GAIN_XYZ
    n = np.linalg.norm(ref)
    if n > max_ref_step:
        ref = ref * (max_ref_step / n)
    return ref


# Probe A: 3D multi-waypoint closed-loop convergence
def policy_probe_a(row, s, tok):
    tick = int(row[0])
    epoch = int(row[5])
    active = row[7] > 0.5
    ee = np.array(row[8:11])
    if tick == 0:
        s["orig"] = ee.copy()
        s["cid"] = 1
        s["w1"] = ee + np.array([0.055, 0.035, -0.045])
        s["w2"] = ee + np.array([0.045, -0.045, 0.030])
        s["stage"] = 0
        s["settled"] = 0
    if tick == 1350:
        return (4, 999, epoch, 0, 0, 0, 0, 0, tok, 0, 0)
    if active or tick < 5:
        return noop(tok)
    if s["stage"] == 0:
        err = np.linalg.norm(s["w1"] - ee) * 1000
        if err < 3.0:
            s["settled"] += 1
            if s["settled"] >= 50:
                print(f"  ProbeA reached W1 at tick={tick} err={err:.2f}mm ee={np.round(ee, 4)}")
                s["stage"] = 1
                s["settled"] = 0
            return noop(tok)
        s["settled"] = 0
        ref = move_step_to(ee, s["w1"], 0.14)
        dur = float(np.clip(np.linalg.norm(ref) / 0.10, 0.6, 1.6))
        cid = s["cid"]
        s["cid"] += 1
        return (1, cid, epoch, ref[0], ref[1], ref[2], dur, 0, tok, 0, 0)
    elif s["stage"] == 1:
        err = np.linalg.norm(s["w2"] - ee) * 1000
        if err < 3.0:
            s["settled"] += 1
            if s["settled"] >= 50:
                print(f"  ProbeA reached W2 at tick={tick} err={err:.2f}mm ee={np.round(ee, 4)}")
                s["stage"] = 2
            return noop(tok)
        s["settled"] = 0
        ref = move_step_to(ee, s["w2"], 0.14)
        dur = float(np.clip(np.linalg.norm(ref) / 0.10, 0.6, 1.6))
        cid = s["cid"]
        s["cid"] += 1
        return (1, cid, epoch, ref[0], ref[1], ref[2], dur, 0, tok, 0, 0)
    return noop(tok)


# Probe B: Base push + arm wrench disturbance response (hold still, observe physics)
def policy_probe_b(row, s, tok):
    tick = int(row[0])
    epoch = int(row[5])
    if tick == 0:
        s["orig"] = np.array(row[8:11])
        s["b0"] = np.array(row[15:18])
    if tick in (0, 120, 200, 300, 400, 550, 700):
        ee_d = (np.array(row[8:11]) - s["orig"]) * 1000
        b_d = (np.array(row[15:18]) - s["b0"]) * 1000
        print(
            f"  ProbeB tick={tick:3d}: d_base(mm)={np.round(b_d, 1)} d_ee(mm)={np.round(ee_d, 1)} norm={np.linalg.norm(ee_d):.1f}mm"
        )
    if tick == 780:
        return (4, 999, epoch, 0, 0, 0, 0, 0, tok, 0, 0)
    return noop(tok)


# Probe C: Active cancel mid-flight + stale-epoch fence + redirect
def policy_probe_c(row, s, tok):
    tick = int(row[0])
    epoch = int(row[5])
    active = row[7] > 0.5
    ee = np.array(row[8:11])
    if tick == 0:
        s["orig"] = ee.copy()
        s["w_old"] = ee + np.array([0.0, 0.050, 0.0])
        s["w_new"] = ee + np.array([0.0, -0.040, 0.030])
        s["cid"] = 1
        s["cancelled"] = False
        s["sent_stale"] = False
    if tick == 10:
        ref = move_step_to(ee, s["w_old"], 0.16)
        cid = s["cid"]
        s["cid"] += 1
        return (1, cid, epoch, ref[0], ref[1], ref[2], 1.8, 0, tok, 0, 0)
    if tick == 75 and not s["cancelled"]:
        s["cancelled"] = True
        s["old_epoch"] = epoch
        cid = s["cid"]
        s["cid"] += 1
        return (2, cid, epoch, 0, 0, 0, 0, 0, tok, 0, 0)  # OP_CANCEL!
    if tick == 77 and not s["sent_stale"]:
        s["sent_stale"] = True
        cid = s["cid"]
        s["cid"] += 1
        # Deliberately send stale-epoch command to verify plant rejects it!
        return (1, cid, s["old_epoch"], 0.0, 0.05, 0.0, 0.8, 0, tok, 0, 0)
    if tick >= 85 and tick < 700 and not active:
        err = np.linalg.norm(s["w_new"] - ee) * 1000
        if err > 2.5 and tick % 5 == 0:
            ref = move_step_to(ee, s["w_new"], 0.14)
            dur = float(np.clip(np.linalg.norm(ref) / 0.10, 0.6, 1.4))
            cid = s["cid"]
            s["cid"] += 1
            return (1, cid, epoch, ref[0], ref[1], ref[2], dur, 0, tok, 0, 0)
    if tick == 750:
        err = np.linalg.norm(s["w_new"] - ee) * 1000
        print(f"  ProbeC final err to W_new={err:.2f}mm epoch={epoch}")
        return (4, 999, epoch, 0, 0, 0, 0, 0, tok, 0, 0)
    return noop(tok)


# Probe D: Full Physical Tabletop Pick-Lift-Transport-Place on Go2-X5!
def policy_probe_d(row, s, tok):
    tick = int(row[0])
    epoch = int(row[5])
    active = row[7] > 0.5
    ee = np.array(row[8:11])
    grip_q = np.array(row[24:26])
    obj = np.array(row[30:33])
    pad_c = int(row[36])
    obj_sup = int(row[37])
    if tick == 0:
        s["cid"] = 1
        s["phase"] = "pregrasp"
        s["wait"] = 0
        s["place_xy"] = np.array([obj[0], obj[1] + 0.070])
        print(
            f"  ProbeD init: ee={np.round(ee, 4)} obj={np.round(obj, 4)} grip={np.round(grip_q, 4)} place_xy={np.round(s['place_xy'], 4)}"
        )
    if tick >= 1950:
        return (4, 999, epoch, 0, 0, 0, 0, 0, tok, 0, 0)
    if active:
        return noop(tok)
    if s["wait"] > 0:
        s["wait"] -= 1
        return noop(tok)

    def send_move(target, tol_mm=4.0, max_step=0.14):
        err = np.linalg.norm(target - ee) * 1000
        if err <= tol_mm:
            return None
        ref = move_step_to(ee, target, max_step)
        dur = float(np.clip(np.linalg.norm(ref) / 0.11, 0.5, 1.5))
        cid = s["cid"]
        s["cid"] += 1
        return (1, cid, epoch, ref[0], ref[1], ref[2], dur, 0, tok, 0, 0)

    def send_grip(w):
        cid = s["cid"]
        s["cid"] += 1
        return (3, cid, epoch, 0, 0, 0, 0, w, tok, 0, 0)

    ph = s["phase"]
    if ph == "pregrasp":
        tgt = np.array([obj[0] - 0.005, obj[1], obj[2] + 0.055])
        cmd = send_move(tgt, tol_mm=5.0)
        if cmd:
            return cmd
        print(f"  ProbeD [t={tick}] reached pregrasp ee={np.round(ee, 4)}")
        s["phase"] = "descend"
    elif ph == "descend":
        tgt = np.array([obj[0], obj[1], obj[2] + 0.002])
        cmd = send_move(tgt, tol_mm=3.5, max_step=0.10)
        if cmd:
            return cmd
        print(f"  ProbeD [t={tick}] descended to grasp ee={np.round(ee, 4)} obj={np.round(obj, 4)}")
        s["phase"] = "close"
        s["wait"] = 45
        return send_grip(0.010)
    elif ph == "close":
        print(
            f"  ProbeD [t={tick}] closed grip={np.round(grip_q, 4)} pad_c={pad_c} obj={np.round(obj, 4)}"
        )
        s["phase"] = "lift"
    elif ph == "lift":
        tgt = np.array([obj[0], obj[1], 0.585])
        cmd = send_move(tgt, tol_mm=5.0, max_step=0.12)
        if cmd:
            return cmd
        print(
            f"  ProbeD [t={tick}] lifted! ee={np.round(ee, 4)} obj={np.round(obj, 4)} pad_c={pad_c} sup={obj_sup}"
        )
        s["phase"] = "transport"
    elif ph == "transport":
        tgt = np.array([s["place_xy"][0], s["place_xy"][1], 0.585])
        cmd = send_move(tgt, tol_mm=5.0, max_step=0.12)
        if cmd:
            return cmd
        print(
            f"  ProbeD [t={tick}] transported! ee={np.round(ee, 4)} obj={np.round(obj, 4)} pad_c={pad_c} sup={obj_sup}"
        )
        s["phase"] = "lower"
    elif ph == "lower":
        tgt = np.array([s["place_xy"][0], s["place_xy"][1], 0.528])
        cmd = send_move(tgt, tol_mm=4.0, max_step=0.10)
        if cmd:
            return cmd
        print(
            f"  ProbeD [t={tick}] lowered! ee={np.round(ee, 4)} obj={np.round(obj, 4)} sup={obj_sup}"
        )
        s["phase"] = "open"
        s["wait"] = 40
        return send_grip(0.042)
    elif ph == "open":
        print(f"  ProbeD [t={tick}] opened! obj={np.round(obj, 4)} sup={obj_sup}")
        s["phase"] = "retract"
    elif ph == "retract":
        tgt = np.array([s["place_xy"][0] - 0.02, s["place_xy"][1], 0.585])
        cmd = send_move(tgt, tol_mm=8.0, max_step=0.12)
        if cmd:
            return cmd
        place_err = np.linalg.norm(obj[:2] - s["place_xy"]) * 1000
        print(
            f"  ProbeD [t={tick}] DONE! obj={np.round(obj, 4)} place_xy_err={place_err:.2f}mm sup={obj_sup}"
        )
        s["phase"] = "done"
        return (4, 999, epoch, 0, 0, 0, 0, 0, tok, 0, 0)
    return noop(tok)


if __name__ == "__main__":
    print("=== PROBE A: 3D Multi-Waypoint Reach ===")
    run_episode("probeA_3d", SCENE_EMPTY, 1400, [], policy_probe_a)

    print("\n=== PROBE B: Base Push (35N x 200ms) + Arm Payload Wrench (-2.5N) ===")
    dist_b = [
        "WRENCH 500 600 base_link 0.0 35.0 0.0 0.0 0.0 0.0",
        "WRENCH 1500 3500 x5_link6 0.8 -0.6 -2.5 0.0 0.0 0.0",
    ]
    run_episode("probeB_dist", SCENE_EMPTY, 800, dist_b, policy_probe_b)

    print("\n=== PROBE C: Mid-Flight Active Cancel + Generation Fence + Redirect ===")
    rc_c, _, dc = run_episode("probeC_cancel", SCENE_EMPTY, 800, [], policy_probe_c)
    print("  events.csv:")
    print((dc / "events.csv").read_text())

    print("\n=== PROBE D: Physical Tabletop Pick-Lift-Transport-Place ===")
    rc_d, st_d, dd = run_episode(
        "probeD_pickplace", SCENE_TABLE, 2000, [], policy_probe_d, init_grip=0.042
    )
    act_d = st_d[st_d[:, 2] == 2]
    if len(act_d):
        both_pad = int((act_d[:, 59] == 3).sum())
        airborne = int(((act_d[:, 61] == 0) & (act_d[:, 51] > 0.545)).sum())
        max_z = float(act_d[:, 51].max())
        max_f = float(act_d[:, 60].max())
        print(
            f"  ProbeD physics audit: both_pad_steps={both_pad} airborne_high_steps={airborne} "
            f"max_cube_z={max_z:.4f}m (table=0.500, rest=0.522) max_pad_force={max_f:.2f}N"
        )
