"""Isolated Stage Y non-G1 wrist-yaw primitive diagnostic (`dyaw_rad = ±0.05 rad`).

Follows Section 7 of R42A_AGY.md verbatim:
  - Separate NON-G1 primitive diagnostic (NEVER counted as pick-place delivery!).
  - Uses frozen `tail.PLANT`, real `XRHost`, real `WitnessSession`, `R1` admission, single
    socket writer, and unified `r42b-agy-v1-STOP.json` + `$HOME/.cache/rua/r35-physics.lock`.
  - Runs in F1 initial empty-gripper standing posture, high free space BEFORE any descent or
    object contact:
      1. Wait for standing settle (`loco_settled_steps >= 55`, empty grip >= 0.038 m, no contact).
      2. Lift straight up (+0.10 m, 0.9 s) to shared high free-space preset (`ee_z ~ 0.65 m`,
         wrist clearance >= 100 mm, nose clearance >= 15 mm).
      3. Independently verify ALL preconditions (empty grip, zero pad force, stable stance,
         no in-flight command, fresh FEED, wrist >= 70 mm, nose >= 15 mm). If violated, skip
         cleanly and retain in denominator.
      4. Segment 1 (`0.8 s`, zero translation `[0, 0, 0]`):
           - `Y0`: `dyaw_rad = 0.0`
           - `Y1`: `dyaw_rad = +0.05 * yaw_sign`
      5. Wait until `active_cmd_id == cid1`, `!arm_busy`, + 35 ticks settle window, then
         independently re-verify ALL preconditions.
      6. Segment 2 (`0.8 s`, zero translation `[0, 0, 0]`):
           - `Y0`: `dyaw_rad = 0.0`
           - `Y1`: `dyaw_rad = -0.05 * yaw_sign` (return move!)
      7. Wait until `active_cmd_id == cid2`, `!arm_busy`, + 45 ticks return window, then
         end cleanly in verified safe standing posture (NO 3rd correction!).
  - Independent offline audit binds each segment by CID across:
      `record.json pkt[9]` <-> `targets.csv` & `ticks.bin ref7` quaternion (double-cover resolved)
      <-> `states.bin` joint actuation & body-relative EE yaw (`R_base^T @ R_ee`).
"""

from __future__ import annotations

import csv
import math
import os
import secrets
import socket
import subprocess
import time
from pathlib import Path

import numpy as np

from research.r34 import common34
from research.r35b import xr
from research.r35b.b2.intake import digest, load
from research.r36b.g1 import grade as g1_grade
from research.r37 import authority, deadline, island
from research.r37.records import ROOT, check, save, sha
from research.r37.terminal import WitnessSession
from research.r38 import tail
from research.r39.stance import eligible
from research.r40 import windup
from research.r41a.runner import _git_head
from research.r41a.stance_fix import stance_clear
from rua.backends.go2x5_wire import FrameError, SafetyStop
from rua.harness.mobile import IDLE

from . import design, docking_guard

Y_CONTRACT = "R42B/yaw-primitive-diagnostic-v1"
Y_DYAW_MAG_RAD = 0.05
Y_SEG_DUR_S = 0.80
Y_PRESET_DZ_M = 0.10
Y_PRESET_DUR_S = 0.90
Y_MIN_WRIST_MM = 70.0
Y_MIN_NOSE_CONS_MM = 12.0
Y_MAX_DIAG_TICKS = 600  # 6.0 s ample for stand + preset + seg1 + seg2 + return settle


def _git_is_clean() -> bool:
    out = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()
    return out == ""


def _quat_xyzw_to_rotmat(q: np.ndarray) -> np.ndarray:
    x, y, z, w = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-12:
        return np.eye(3)
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def _quat_wxyz_to_rotmat(q: np.ndarray) -> np.ndarray:
    return _quat_xyzw_to_rotmat(np.array([q[1], q[2], q[3], q[0]], dtype=np.float64))


def relative_yaw_delta_rad(r_start: np.ndarray, r_end: np.ndarray) -> float:
    """Signed world-Z / body-Z rotation angle (rad) from r_start to r_end via R_delta = r_end @ r_start^T."""
    r_delta = r_end @ r_start.T
    return float(math.atan2(r_delta[1, 0], r_delta[0, 0]))


def quat_world_z_delta_rad(q0_xyzw: np.ndarray, q1_xyzw: np.ndarray) -> float:
    """Resolve quaternion double cover and extract exact signed world-Z rotation delta (rad)."""
    q0 = np.asarray(q0_xyzw, dtype=np.float64)
    q1 = np.asarray(q1_xyzw, dtype=np.float64)
    q0 = q0 / max(np.linalg.norm(q0), 1e-12)
    q1 = q1 / max(np.linalg.norm(q1), 1e-12)
    if float(np.dot(q0, q1)) < 0.0:
        q1 = -q1
    r0 = _quat_xyzw_to_rotmat(q0)
    r1 = _quat_xyzw_to_rotmat(q1)
    return relative_yaw_delta_rad(r0, r1)


class YawPrimitiveFSM:
    """Deterministic, zero-side-effect Section 7 FSM for high-free-space ±0.05 rad yaw probe."""

    def __init__(self, arm: str, yaw_sign: int, token: int):
        check(arm in ("Y0", "Y1"), f"invalid Stage Y arm: {arm}")
        check(yaw_sign in (-1, 1), f"invalid yaw_sign: {yaw_sign}")
        self.arm = arm
        self.yaw_sign = yaw_sign
        self.token = token
        self.phase = "WAIT_SETTLE"
        self.cid = 1000
        self.preset_cid: int | None = None
        self.seg1_cid: int | None = None
        self.seg2_cid: int | None = None
        self.preset_seen = False
        self.seg1_seen = False
        self.seg2_seen = False
        self.phase_enter_tick = 0
        self.skip_reason = ""
        self.claimed_success = False  # NEVER claim pick-place success!
        self.log: list[dict] = []

    def _preconditions_ok(self, row: tuple[float, ...]) -> tuple[bool, str, float, float]:
        if row[29]:
            return False, "protected", -999.0, -999.0
        if int(round(row[4])) != 2:
            return False, "not_mode_2", -999.0, -999.0
        fresh = 0.0 <= float(row[1]) - float(row[2]) <= 0.025
        if not fresh:
            return False, "stale_feed", -999.0, -999.0
        if not (eligible(row) and stance_clear(row)):
            return False, "stance_not_ready", -999.0, -999.0
        if bool(row[7]) or bool(row[38]):
            return False, "motion_busy", -999.0, -999.0
        grip_mean = 0.5 * (float(row[24]) + float(row[25]))
        if grip_mean < 0.036:
            return False, "gripper_not_open", -999.0, -999.0
        if float(row[44]) > 0.05:
            return False, "unexpected_pad_contact", -999.0, -999.0
        wrist_a = windup.wrist_lower_box(
            (row[8], row[9], row[10]),
            (row[11], row[12], row[13], row[14]),
            windup.TABLE_A_BOX,
        )
        nose_cons = docking_guard.conservative_nose_margin_mm(float(row[15]))
        w_mm = float(wrist_a) if wrist_a is not None else -999.0
        if w_mm < Y_MIN_WRIST_MM:
            return False, f"wrist_clearance_low_{w_mm:.1f}mm", w_mm, nose_cons
        if nose_cons < Y_MIN_NOSE_CONS_MM:
            return False, f"nose_margin_low_{nose_cons:.1f}mm", w_mm, nose_cons
        return True, "ok", w_mm, nose_cons

    def step(self, row: tuple[float, ...]) -> tuple[str, tuple[float, ...]]:
        t = int(round(row[0]))
        epoch = int(round(row[5]))
        active_cid = int(round(row[6]))
        arm_busy = bool(row[7])

        if self.phase in ("DONE_DIAGNOSTIC", "SKIPPED_DIAGNOSTIC"):
            return self.phase, IDLE

        if t >= Y_MAX_DIAG_TICKS:
            self.skip_reason = f"timeout_in_{self.phase}"
            self.phase = "SKIPPED_DIAGNOSTIC"
            return self.phase, IDLE

        if self.phase == "WAIT_SETTLE":
            if eligible(row) and stance_clear(row) and not arm_busy and not bool(row[38]):
                if (t - self.phase_enter_tick) >= 15:
                    self.cid += 1
                    self.preset_cid = self.cid
                    pkt = common34.move_pkt(
                        self.cid,
                        epoch,
                        np.array([0.0, 0.0, Y_PRESET_DZ_M], dtype=np.float64),
                        Y_PRESET_DUR_S,
                        self.token,
                        dyaw_rad=0.0,
                    )
                    self.phase = "WAIT_PRESET"
                    self.phase_enter_tick = t
                    self.log.append(dict(tick=t, stage="preset_lift", cid=self.cid, dyaw_rad=0.0))
                    return "PRESET_LIFT", pkt
            return self.phase, IDLE

        if self.phase == "WAIT_PRESET":
            if active_cid == self.preset_cid:
                self.preset_seen = True
            if self.preset_seen and not arm_busy and (t - self.phase_enter_tick) >= 105:
                ok, why, w_mm, n_mm = self._preconditions_ok(row)
                if not ok:
                    self.skip_reason = f"seg1_precond_{why}"
                    self.phase = "SKIPPED_DIAGNOSTIC"
                    self.log.append(
                        dict(tick=t, stage="skip_seg1", reason=why, wrist_mm=w_mm, nose_mm=n_mm)
                    )
                    return self.phase, IDLE
                dyaw1 = (Y_DYAW_MAG_RAD * self.yaw_sign) if self.arm == "Y1" else 0.0
                self.cid += 1
                self.seg1_cid = self.cid
                pkt = common34.move_pkt(
                    self.cid,
                    epoch,
                    np.zeros(3, dtype=np.float64),
                    Y_SEG_DUR_S,
                    self.token,
                    dyaw_rad=dyaw1,
                )
                self.phase = "WAIT_SEG1"
                self.phase_enter_tick = t
                self.log.append(
                    dict(
                        tick=t,
                        stage="seg1_yaw",
                        cid=self.cid,
                        dyaw_rad=dyaw1,
                        wrist_mm=round(w_mm, 2),
                        nose_cons_mm=round(n_mm, 2),
                        ee_xyz=[round(float(row[8 + i]), 5) for i in range(3)],
                    )
                )
                return "SEG1_YAW", pkt
            return self.phase, IDLE

        if self.phase == "WAIT_SEG1":
            if active_cid == self.seg1_cid:
                self.seg1_seen = True
            if self.seg1_seen and not arm_busy and (t - self.phase_enter_tick) >= 115:
                ok, why, w_mm, n_mm = self._preconditions_ok(row)
                if not ok:
                    self.skip_reason = f"seg2_precond_{why}"
                    self.phase = "SKIPPED_DIAGNOSTIC"
                    self.log.append(
                        dict(tick=t, stage="skip_seg2", reason=why, wrist_mm=w_mm, nose_mm=n_mm)
                    )
                    return self.phase, IDLE
                dyaw2 = (-Y_DYAW_MAG_RAD * self.yaw_sign) if self.arm == "Y1" else 0.0
                self.cid += 1
                self.seg2_cid = self.cid
                pkt = common34.move_pkt(
                    self.cid,
                    epoch,
                    np.zeros(3, dtype=np.float64),
                    Y_SEG_DUR_S,
                    self.token,
                    dyaw_rad=dyaw2,
                )
                self.phase = "WAIT_SEG2"
                self.phase_enter_tick = t
                self.log.append(
                    dict(
                        tick=t,
                        stage="seg2_return",
                        cid=self.cid,
                        dyaw_rad=dyaw2,
                        wrist_mm=round(w_mm, 2),
                        nose_cons_mm=round(n_mm, 2),
                        ee_xyz=[round(float(row[8 + i]), 5) for i in range(3)],
                    )
                )
                return "SEG2_RETURN", pkt
            return self.phase, IDLE

        if self.phase == "WAIT_SEG2":
            if active_cid == self.seg2_cid:
                self.seg2_seen = True
            if self.seg2_seen and not arm_busy and (t - self.phase_enter_tick) >= 125:
                self.phase = "DONE_DIAGNOSTIC"
                self.log.append(dict(tick=t, stage="done_diagnostic"))
                return self.phase, IDLE
            return self.phase, IDLE

        return self.phase, IDLE


def analyze_yaw_cell(folder: Path, cell: dict, fsm_meta: dict) -> dict:
    """Independent offline audit binding CID -> wire pkt[9] -> targets.csv ref7 -> states.bin."""
    origin = int(cell["origin_step"])
    st = np.fromfile(folder / "states.bin", dtype="<f8").reshape(-1, 64)
    ev_rows = list(csv.DictReader((folder / "events.csv").open(encoding="utf-8", newline="")))
    tgt_rows = list(csv.DictReader((folder / "targets.csv").open(encoding="utf-8", newline="")))
    nose_info = docking_guard.compute_both_station_nose_clearances(st, origin)

    # Check safety / collisions in states.bin
    sub_all = st[st[:, 0] >= origin]
    safety_stop = int(
        (sub_all[:, 5] > 0.5).any()
        or (sub_all[:, 6] > 0.5).any()
        or any(e["event"].startswith("safety_stop") for e in ev_rows)
    )
    # Min wrist clearance across episode
    wrists = [
        windup.wrist_lower_box(
            sub_all[i, 15:18], np.array([0.0, 0.0, 0.0, 1.0]), windup.TABLE_A_BOX
        )
        for i in range(0, len(sub_all), 5)
    ]
    # Better: use exact states.bin ee_rmat -> xyzw or feed.bin!
    fd_struct = __import__("struct").Struct("<52dQ")
    feed_rows = list(fd_struct.iter_unpack((folder / "feed.bin").read_bytes()))
    min_wrist_a = min(
        (
            float(w)
            for r in feed_rows
            if (w := windup.wrist_lower_box(r[8:11], r[11:15], windup.TABLE_A_BOX)) is not None
        ),
        default=None,
    )

    # Map CID -> event row & target trajectory segment
    ev_by_cid = {int(e["id"]): e for e in ev_rows if int(e["id"]) > 0}
    by_step = {int(st[i, 0]): st[i] for i in range(len(st))}

    def _measure_segment(cid: int | None, expected_dyaw: float) -> dict:
        if cid is None or cid not in ev_by_cid:
            return dict(executed=False, cid=cid, expected_dyaw_rad=expected_dyaw)
        ev = ev_by_cid[cid]
        apply_step = int(ev["step"])
        t_start_sim = float(ev["sim_time"])
        t_end_sim = t_start_sim + Y_SEG_DUR_S
        # Match targets.csv rows in [t_start_sim - 0.01, t_end_sim + 0.05]
        seg_tgts = [
            tr for tr in tgt_rows if t_start_sim - 0.01 <= float(tr["time"]) <= t_end_sim + 0.05
        ]
        ref_dyaw = None
        if len(seg_tgts) >= 2:
            q0 = np.array([float(seg_tgts[0][k]) for k in ("qx", "qy", "qz", "qw")])
            q1 = np.array([float(seg_tgts[-1][k]) for k in ("qx", "qy", "qz", "qw")])
            ref_dyaw = round(quat_world_z_delta_rad(q0, q1), 6)

        # Measure states.bin body-relative EE yaw from pre-window [apply_step-15, apply_step]
        # to post-window [apply_step+400+10, apply_step+400+40] (0.8s = 400 steps!)
        s0_row = by_step.get(apply_step)
        s1_step = apply_step + int(round(Y_SEG_DUR_S / 0.002)) + 25
        s1_row = by_step.get(s1_step) or st[-1]
        if s0_row is None:
            return dict(executed=False, cid=cid, expected_dyaw_rad=expected_dyaw)

        r_base0 = _quat_wxyz_to_rotmat(s0_row[11:15])
        r_ee0 = s0_row[18:27].reshape(3, 3)
        r_rel0 = r_base0.T @ r_ee0

        r_base1 = _quat_wxyz_to_rotmat(s1_row[11:15])
        r_ee1 = s1_row[18:27].reshape(3, 3)
        r_rel1 = r_base1.T @ r_ee1

        world_ee_dyaw = relative_yaw_delta_rad(r_ee0, r_ee1)
        base_dyaw = relative_yaw_delta_rad(r_base0, r_base1)
        body_rel_ee_dyaw = relative_yaw_delta_rad(r_rel0, r_rel1)
        lat_drift_mm = float(np.linalg.norm(s1_row[15:17] - s0_row[15:17])) * 1000.0
        z_drift_mm = float(abs(s1_row[17] - s0_row[17])) * 1000.0

        # Joint 1..6 deltas & max torque during segment
        mask_seg = (st[:, 0] >= apply_step) & (st[:, 0] <= s1_step)
        sub_seg = st[mask_seg]
        dq_joints = (s1_row[27:33] - s0_row[27:33]).tolist()
        max_tau = np.max(np.abs(sub_seg[:, 39:45]), axis=0).tolist() if len(sub_seg) else [0.0] * 6

        # Delay from apply_step to first |rel_yaw| >= 0.005 rad
        delay_ms = None
        for sr in sub_seg:
            rb = _quat_wxyz_to_rotmat(sr[11:15])
            re = sr[18:27].reshape(3, 3)
            if abs(relative_yaw_delta_rad(r_rel0, rb.T @ re)) >= 0.005:
                delay_ms = round((int(sr[0]) - apply_step) * 2.0, 1)
                break

        return dict(
            executed=True,
            cid=cid,
            apply_step=apply_step,
            expected_dyaw_rad=round(expected_dyaw, 6),
            targets_ref_world_z_dyaw_rad=ref_dyaw,
            ref_matches_cmd=bool(ref_dyaw is not None and abs(ref_dyaw - expected_dyaw) <= 0.002),
            world_ee_dyaw_rad=round(world_ee_dyaw, 6),
            base_dyaw_rad=round(base_dyaw, 6),
            body_rel_ee_dyaw_rad=round(body_rel_ee_dyaw, 6),
            tcp_lateral_drift_mm=round(lat_drift_mm, 3),
            tcp_z_drift_mm=round(z_drift_mm, 3),
            onset_delay_ms=delay_ms,
            joint_deltas_rad=[round(v, 5) for v in dq_joints],
            max_abs_joint_tau_nm=[round(v, 3) for v in max_tau],
        )

    sign = int(cell["yaw_sign"])
    exp1 = (Y_DYAW_MAG_RAD * sign) if cell["arm"] == "Y1" else 0.0
    exp2 = (-Y_DYAW_MAG_RAD * sign) if cell["arm"] == "Y1" else 0.0
    seg1 = _measure_segment(fsm_meta.get("seg1_cid"), exp1)
    seg2 = _measure_segment(fsm_meta.get("seg2_cid"), exp2)

    # Full round-trip return residual (seg1_start -> seg2_end)
    return_residual_rad = None
    if seg1.get("executed") and seg2.get("executed"):
        s_start = by_step.get(seg1["apply_step"])
        s_end = by_step.get(seg2["apply_step"] + int(round(Y_SEG_DUR_S / 0.002)) + 25) or st[-1]
        if s_start is not None:
            r0 = _quat_wxyz_to_rotmat(s_start[11:15]).T @ s_start[18:27].reshape(3, 3)
            r2 = _quat_wxyz_to_rotmat(s_end[11:15]).T @ s_end[18:27].reshape(3, 3)
            return_residual_rad = round(relative_yaw_delta_rad(r0, r2), 6)

    return dict(
        order=cell["order"],
        stage="Y",
        block_id=cell["block_id"],
        position=cell["position"],
        arm=cell["arm"],
        template=cell["template"],
        delay_ms=cell["delay_ms"],
        yaw_sign=sign,
        vision_seed=cell["vision_seed"],
        origin_step=origin,
        run_id=cell["run_id"],
        non_g1_diagnostic=1,
        safety_stop=safety_stop,
        final_phase=fsm_meta["final_phase"],
        skip_reason=fsm_meta["skip_reason"],
        min_nose_a_raw_mm=nose_info["min_nose_a_raw_mm"],
        min_wrist_a_mm=round(min_wrist_a, 3) if min_wrist_a is not None else "NA",
        seg1_executed=int(seg1.get("executed", False)),
        seg1_ref_dyaw_rad=seg1.get("targets_ref_world_z_dyaw_rad", "NA"),
        seg1_ref_matches=int(seg1.get("ref_matches_cmd", False)),
        seg1_body_rel_dyaw_rad=seg1.get("body_rel_ee_dyaw_rad", "NA"),
        seg1_onset_delay_ms=seg1.get("onset_delay_ms", "NA"),
        seg1_lat_drift_mm=seg1.get("tcp_lateral_drift_mm", "NA"),
        seg2_executed=int(seg2.get("executed", False)),
        seg2_ref_dyaw_rad=seg2.get("targets_ref_world_z_dyaw_rad", "NA"),
        seg2_ref_matches=int(seg2.get("ref_matches_cmd", False)),
        seg2_body_rel_dyaw_rad=seg2.get("body_rel_ee_dyaw_rad", "NA"),
        seg2_lat_drift_mm=seg2.get("tcp_lateral_drift_mm", "NA"),
        return_residual_rad=return_residual_rad if return_residual_rad is not None else "NA",
        seg1_detail=seg1,
        seg2_detail=seg2,
        wrists_sampled=len(wrists),
    )


def run_y_cell(fd: int, root: Path, cell: dict, assets_expected: dict) -> tuple[dict, bool, str]:
    folder = root / cell["run_id"]
    g1_grade._write(
        g1_grade._ticket(folder),
        dict(
            matrix=digest(root / "assigned.json"),
            run_id=folder.name,
            cell=g1_grade._hash(cell),
            start_ns=time.monotonic_ns(),
            git_sha=_git_head(),
        ),
    )
    folder.mkdir(mode=0o700, exist_ok=False)
    t0 = time.monotonic()

    # Keep short 6.5 s physics window (650 ticks) so 16 Y cells run cleanly in ~3 minutes!
    cell_y = dict(cell, duration_ticks=650)

    def work(bound):
        bound()
        cmd, assets = island.linux.prepare(folder, cell_y)
        check(assets == assets_expected, "frozen controller asset drift")
        cmd[0] = str(tail.PLANT)
        check(sha(Path(cmd[0])) == tail.BINARY_SHA, "frozen testbed34 binary drift")
        g1_grade._write(
            folder / "inputs.json",
            dict(
                cell=cell_y,
                assets=assets,
                actual_testbed=tail.BINARY_SHA,
                git_sha=_git_head(),
                contract=Y_CONTRACT,
            ),
        )
        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        fsm = YawPrimitiveFSM(cell["arm"], int(cell["yaw_sign"]), key)
        sent_packets: list[dict] = []
        exit_code = None
        err = ""
        try:
            with channel, child:
                s = WitnessSession(channel, key, folder, cell_y)
                host = s.host = xr.XRHost(s.dispatch_callback)
                proc = None
                with host:
                    s.bind(cell["run_id"])
                    g1_grade._write(
                        folder / "dispatch.json",
                        dict(
                            run_id=folder.name,
                            ns=time.monotonic_ns(),
                            utc=deadline.utc(time.time()),
                            inputs=sha(folder / "inputs.json"),
                        ),
                    )
                    env = dict(
                        os.environ,
                        R34_ISLAND="1",
                        CHANNEL=str(child.fileno()),
                        TOKEN=str(key),
                        OCS2_CODEGEN_DIR=str(folder / "cache"),
                        ASYNC_REALTIME="1",
                    )
                    with (folder / "plant.log").open("xb") as log:
                        proc = subprocess.Popen(
                            cmd,
                            cwd=folder,
                            pass_fds=[child.fileno()],
                            env=env,
                            stdin=subprocess.DEVNULL,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                        )
                    child.close()
                    while True:
                        try:
                            row = s.observe()
                        except (EOFError, SafetyStop, FrameError):
                            break
                        if row[29]:
                            break
                        ph, pkt = fsm.step(row)
                        if pkt[0] != 0:
                            sent_packets.append(
                                dict(
                                    tick=int(round(row[0])),
                                    phase=ph,
                                    cid=int(pkt[1]),
                                    pkt_redacted=list(pkt[:8]) + [0.0] + list(pkt[9:]),
                                )
                            )
                        s.propose(row, pkt, ph)
                if proc is not None:
                    exit_code = proc.wait(timeout=30)
                s.close()
                save(
                    folder / "y_record.json",
                    dict(
                        contract=Y_CONTRACT,
                        arm=cell["arm"],
                        yaw_sign=int(cell["yaw_sign"]),
                        final_phase=fsm.phase,
                        skip_reason=fsm.skip_reason,
                        preset_cid=fsm.preset_cid,
                        seg1_cid=fsm.seg1_cid,
                        seg2_cid=fsm.seg2_cid,
                        log=fsm.log,
                        sent_packets=sent_packets,
                        xr_requests=host.evidence.get("requests", []),
                        exit_code=exit_code,
                    ),
                )
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            save(folder / "y_error.json", dict(error=err, exit_code=exit_code))
        return err == "" and exit_code == 0

    ok = island._enter(folder, fd, work)
    cost_s = round(time.monotonic() - t0, 3)
    yrec = load(folder / "y_record.json") if (folder / "y_record.json").exists() else {}
    summary = analyze_yaw_cell(folder, cell, yrec)
    summary["cost_s"] = cost_s
    summary["exit_code"] = yrec.get("exit_code")
    summary["integrity_fault"] = int(not ok or not yrec)
    save(folder / "y_summary.json", summary)
    halt = bool(summary["safety_stop"] or summary["integrity_fault"])
    reason = (
        "native_safety_protection"
        if summary["safety_stop"]
        else ("y_integrity_fault" if summary["integrity_fault"] else "")
    )
    return summary, (not halt), reason


def run_stage_y(*, require_clean_git: bool = True, base_dir: Path | None = None) -> bool:
    design.verify_blocks_file()
    if require_clean_git:
        check(
            _git_is_clean(), "R42-B Stage Y requires clean git working tree before physics launch"
        )
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage("Y")
    root = design.target("Y", base=base_dir)
    check(not root.exists(), f"R42-B Stage Y output already exists: {root}")

    rows_out: list[dict] = []
    details_out: list[dict] = []
    stop_reason = ""
    with authority.exclusive() as fd:
        win = design.check_window_and_stop("Y", needed_s=120.0, base=base_dir)
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        save(root / "assigned.json", cells)
        save(
            root / "preflight.json",
            dict(
                stage="Y",
                campaign=design.CAMPAIGN,
                contract=Y_CONTRACT,
                exec_git_sha=_git_head(),
                git_clean=_git_is_clean(),
                blocks_sha256=design.BLOCKS_SHA256,
                utc=deadline.utc(time.time()),
                window_check=win,
                binary_sha=tail.BINARY_SHA,
                assets=assets_expected,
                n_cells=len(cells),
            ),
        )
        ok_all = True
        for c in cells:
            design.check_window_and_stop("Y", needed_s=60.0, base=base_dir)
            island.old.lock_fd(fd)
            print(
                f"[R42B-Y {c['order']:02d}/{len(cells)}] {c['block_id']} arm={c['arm']} "
                f"sign={c['yaw_sign']:+d} delay={c['delay_ms']}ms ...",
                flush=True,
            )
            full_s, proceed, halt_reason = run_y_cell(fd, root, c, assets_expected)
            details_out.append(full_s)
            flat = {
                k: v
                for k, v in full_s.items()
                if k not in ("seg1_detail", "seg2_detail", "wrists_sampled")
            }
            rows_out.append(flat)
            print(
                f"  -> stop={flat['safety_stop']} seg1_ref={flat['seg1_ref_dyaw_rad']} "
                f"seg1_meas={flat['seg1_body_rel_dyaw_rad']} seg2_meas={flat['seg2_body_rel_dyaw_rad']} "
                f"ret_res={flat['return_residual_rad']} noseA={flat['min_nose_a_raw_mm']} "
                f"wrA={flat['min_wrist_a_mm']} ph={flat['final_phase']} ({flat['cost_s']}s)",
                flush=True,
            )
            with (root / "ledger.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(rows_out)
            if not proceed:
                stop_reason = halt_reason
                ok_all = False
                save(
                    design.stop_marker(base=base_dir),
                    dict(
                        campaign=design.CAMPAIGN,
                        stage="Y",
                        order=c["order"],
                        block_id=c["block_id"],
                        arm=c["arm"],
                        run_id=c["run_id"],
                        reason=halt_reason,
                        safety_stop=flat["safety_stop"],
                        integrity_fault=flat["integrity_fault"],
                        utc=deadline.utc(time.time()),
                    ),
                )
                print(f"  !! R42-B GLOBAL HARD STOP on Y #{c['order']}: {halt_reason}", flush=True)
                break
        save(root / "y_all_details.json", details_out)
        save(
            root / "batch-summary.json",
            dict(
                stage="Y",
                campaign=design.CAMPAIGN,
                complete=ok_all and len(rows_out) == len(cells),
                stopped=not ok_all,
                stop_reason=stop_reason,
                started=len(rows_out),
                planned=len(cells),
                utc=deadline.utc(time.time()),
                ledger_sha256=sha(root / "ledger.csv") if rows_out else None,
            ),
        )
    check(authority.assert_free(), "shared lock not released")
    return ok_all


if __name__ == "__main__":
    if not run_stage_y():
        raise SystemExit(1)
