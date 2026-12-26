"""Stage 2 Physical Probes on testbed34:
1. Tumbled Sideways Cube Lift & Hold across 0 deg (longY), 90 deg (longX), and 45 deg yaw:
   G0 (fixed 0.530 m) vs G1_z (adaptive z only) vs G1_zyaw (adaptive z + EE yaw alignment).
2. Held-Out 90-deg L-Station Yaw-Turn Carry Smoke:
   Pick@A (+X) -> step back -> real +90 deg RL yaw turn carrying cube -> walk +Y -> Place@B!
"""

from __future__ import annotations

import json
import math
from concurrent.futures import ProcessPoolExecutor
from typing import Any

import numpy as np
from common34 import (
    OUT_ROOT,
    SCENE_L_STATION,
    SCENE_TWO_STATION,
    cancel_pkt,
    compute_ref_step,
    cube_pose_features,
    ensure_cache_template,
    grip_pkt,
    move_pkt,
    noop_pkt,
    run_cold_episode,
    unpack_feed,
    verify_frozen_integrity,
    walk_pkt,
    wrap_angle,
)


class TumbledGraspProbe34:
    """Clean sideways lift-and-hold probe testing G0 vs G1_z vs G1_zyaw on testbed34."""

    def __init__(self, cfg: dict[str, Any], token: int) -> None:
        self.token = token
        self.mode = cfg["grasp_mode"]  # G0_fixed, G1_z, G1_zyaw
        self.dz = float(cfg.get("dz", 0.002))
        self.cid = 100
        self.phase = "OPEN"
        self.enter_tick = 0
        self.cmd_sent = False
        self.last_cmd_tick = -999
        self.sub = 0
        self.grasp_xyz = np.array([0.435, 0.0, 0.530])
        self.target_dyaw = 0.0
        self.yaw_applied = False
        self.stopped = False
        self.hold_pad3_ticks = 0
        self.max_lift_z = 0.0
        self.init_feat: dict[str, Any] = {}
        self.trace: list[str] = []

    def _go(self, p: str, t: int) -> None:
        if p != self.phase:
            self.trace.append(f"{t}:{self.phase}->{p}")
            self.phase = p
            self.enter_tick = t
            self.cmd_sent = False
            self.sub = 0

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        self.stopped = True

    def _move(
        self, f: dict[str, Any], tgt: np.ndarray, tol: float, max_it: int = 7, dyaw: float = 0.0
    ) -> tuple[bool, tuple[float, ...]]:
        if not f["arm_busy"] and (f["tick"] - self.last_cmd_tick) >= 7:
            if float(np.linalg.norm(f["ee"] - tgt)) <= tol and abs(dyaw) < 1e-4:
                return True, noop_pkt(self.token)
            if self.sub >= max_it:
                return True, noop_pkt(self.token)
            ref, dur = compute_ref_step(f["ee"], tgt, max_ref_norm=0.14)
            self.cid += 1
            self.last_cmd_tick = f["tick"]
            self.sub += 1
            return False, move_pkt(
                self.cid,
                f["epoch"],
                ref,
                max(dur, 0.7 if abs(dyaw) > 0.1 else dur),
                self.token,
                dyaw_rad=dyaw,
            )
        return False, noop_pkt(self.token)

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        obj = f["obj_pos"]

        if self.phase == "OPEN":
            if not self.init_feat:
                feat = cube_pose_features(obj, f["obj_quat_wxyz"])
                self.init_feat = {
                    k: (round(v, 4) if isinstance(v, float) else v) for k, v in feat.items()
                }
                gz = 0.530 if self.mode == "G0_fixed" else max(0.517, float(obj[2]) + self.dz)
                self.grasp_xyz = np.array([float(obj[0]), float(obj[1]), gz], dtype=np.float64)
                if self.mode == "G1_zyaw" and feat["is_sideways"]:
                    # Parallel gripper closes along local Y -> align gripper local X with cube's long 44 mm axis!
                    # So fingers pinch cleanly across the narrower 36 mm width!
                    # Fold angle into [-pi/2, +pi/2]
                    dy = wrap_angle(float(feat["long_axis_yaw"]) - f["base_yaw"])
                    if dy > 0.5 * math.pi:
                        dy -= math.pi
                    elif dy < -0.5 * math.pi:
                        dy += math.pi
                    self.target_dyaw = float(np.clip(dy, -1.55, 1.55))
            if not self.cmd_sent:
                self.cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], 0.044, self.token)
            if f["grip_q"].mean() >= 0.040 or (t - self.enter_tick) >= 35:
                self._go("PREGRASP", t)
            return noop_pkt(self.token)

        if self.phase == "PREGRASP":
            tgt = np.array([self.grasp_xyz[0], self.grasp_xyz[1], 0.610])
            dy = self.target_dyaw if not self.yaw_applied else 0.0
            done, pkt = self._move(f, tgt, tol=0.007, max_it=6, dyaw=dy)
            if pkt[0] == 1.0 and abs(dy) > 1e-4:
                self.yaw_applied = True
            if done:
                self._go("DESCEND", t)
            return pkt

        if self.phase == "DESCEND":
            done, pkt = self._move(f, self.grasp_xyz, tol=0.005, max_it=7)
            if done:
                self._go("CLOSE", t)
            return pkt

        if self.phase == "CLOSE":
            if not self.cmd_sent:
                self.cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], 0.000, self.token)
            if (t - self.enter_tick) >= 45:
                self._go("LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "LIFT":
            tgt = np.array([self.grasp_xyz[0], self.grasp_xyz[1], 0.625])
            done, pkt = self._move(f, tgt, tol=0.012, max_it=5)
            if done:
                self._go("HOLD_VERIFY", t)
            return pkt

        if self.phase == "HOLD_VERIFY":
            self.max_lift_z = max(self.max_lift_z, float(obj[2]))
            if f["pad_contacts"] == 3 and obj[2] >= 0.580 and f["obj_support"] == 0:
                self.hold_pad3_ticks += 1
            if (t - self.enter_tick) >= 150:
                self._go("DONE", t)
            return noop_pkt(self.token)

        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "dz": self.dz,
            "init_feat": self.init_feat,
            "grasp_xyz": [round(float(x), 5) for x in self.grasp_xyz],
            "target_dyaw_deg": round(math.degrees(self.target_dyaw), 1),
            "final_phase": self.phase,
            "max_lift_z": round(self.max_lift_z, 4),
            "hold_pad3_ticks": self.hold_pad3_ticks,
            "lifted_and_held_ok": bool(self.hold_pad3_ticks >= 120 and not self.stopped),
            "stopped": self.stopped,
        }


class LStationCarryProbe34:
    """Smoke probe for held-out 90-deg L-station: Pick@A (+X) -> Back -> +90 deg Yaw Turn -> Dock@B (+Y) -> Place."""

    def __init__(self, cfg: dict[str, Any], token: int) -> None:
        self.token = token
        self.slot_b = np.array(cfg["slot_b_xy"], dtype=np.float64)
        self.cid = 200
        self.phase = "OPEN"
        self.enter_tick = 0
        self.cmd_sent = False
        self.last_cmd_tick = -999
        self.sub = 0
        self.stopped = False
        self.trace: list[str] = []
        self.carry_pad_min = 3
        self.max_yaw_deg = 0.0

    def _go(self, p: str, t: int) -> None:
        if p != self.phase:
            self.trace.append(f"{t}:{self.phase}->{p}")
            self.phase = p
            self.enter_tick = t
            self.cmd_sent = False
            self.sub = 0

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        self.stopped = True

    def _move(
        self, f: dict[str, Any], tgt: np.ndarray, tol: float, max_it: int = 6
    ) -> tuple[bool, tuple[float, ...]]:
        if not f["arm_busy"] and (f["tick"] - self.last_cmd_tick) >= 7:
            if float(np.linalg.norm(f["ee"] - tgt)) <= tol or self.sub >= max_it:
                return True, noop_pkt(self.token)
            ref, dur = compute_ref_step(f["ee"], tgt, max_ref_norm=0.14)
            self.cid += 1
            self.last_cmd_tick = f["tick"]
            self.sub += 1
            return False, move_pkt(self.cid, f["epoch"], ref, dur, self.token)
        return False, noop_pkt(self.token)

    def _walk_pose(
        self,
        f: dict[str, Any],
        target_xy: np.ndarray,
        target_yaw: float,
        tol_xy: float = 0.032,
        tol_yaw: float = 0.07,
    ) -> tuple[bool, tuple[float, ...]]:
        dx = float(target_xy[0] - f["base_pos"][0])
        dy = float(target_xy[1] - f["base_pos"][1])
        dist = math.hypot(dx, dy)
        eyaw = wrap_angle(target_yaw - f["base_yaw"])
        if dist <= tol_xy and abs(eyaw) <= tol_yaw:
            if f["walk_busy"]:
                self.cid += 1
                return False, cancel_pkt(self.cid, f["epoch"], self.token)
            return f["loco_settled_steps"] >= 55, noop_pkt(self.token)
        if (f["tick"] - self.last_cmd_tick) >= 10:
            cy, sy = math.cos(f["base_yaw"]), math.sin(f["base_yaw"])
            ex_b = cy * dx + sy * dy
            ey_b = -sy * dx + cy * dy
            if dist > tol_xy:
                spd = float(np.clip(1.6 * dist, 0.145, 0.25))
                vx = float(np.clip(spd * (ex_b / dist), -0.22, 0.22))
                vy = float(np.clip(spd * (ey_b / dist), -0.24, 0.24))
            else:
                vx, vy = 0.0, 0.0
            wy = float(np.clip(1.5 * eyaw, -0.50, 0.50))
            if abs(eyaw) > tol_yaw and abs(wy) < 0.24:
                wy = float(math.copysign(0.24, wy))
            self.last_cmd_tick = f["tick"]
            self.cid += 1
            return False, walk_pkt(self.cid, f["epoch"], vx, vy, wy, 0.28, self.token)
        return False, noop_pkt(self.token)

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        obj = f["obj_pos"]
        self.max_yaw_deg = max(self.max_yaw_deg, math.degrees(f["base_yaw"]))

        if self.phase == "OPEN":
            if not self.cmd_sent:
                self.cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], 0.044, self.token)
            if f["grip_q"].mean() >= 0.040 or (t - self.enter_tick) >= 35:
                self._go("PREGRASP", t)
            return noop_pkt(self.token)
        if self.phase == "PREGRASP":
            done, pkt = self._move(f, np.array([obj[0], obj[1], 0.610]), 0.008)
            if done:
                self._go("DESCEND", t)
            return pkt
        if self.phase == "DESCEND":
            done, pkt = self._move(f, np.array([obj[0], obj[1], 0.530]), 0.006)
            if done:
                self._go("CLOSE", t)
            return pkt
        if self.phase == "CLOSE":
            if not self.cmd_sent:
                self.cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], 0.000, self.token)
            if (t - self.enter_tick) >= 42:
                self._go("LIFT", t)
            return noop_pkt(self.token)
        if self.phase == "LIFT":
            done, pkt = self._move(f, np.array([obj[0], obj[1], 0.625]), 0.014)
            if done:
                self._go("STEP_BACK", t)
            return pkt
        if self.phase == "STEP_BACK":
            self.carry_pad_min = min(self.carry_pad_min, f["pad_contacts"])
            done, pkt = self._walk_pose(
                f, np.array([-0.150, 0.000]), 0.0, tol_xy=0.045, tol_yaw=0.10
            )
            if done:
                self._go("TURN_90", t)
            return pkt
        if self.phase == "TURN_90":
            self.carry_pad_min = min(self.carry_pad_min, f["pad_contacts"])
            done, pkt = self._walk_pose(
                f, np.array([-0.150, 0.000]), 0.5 * math.pi, tol_xy=0.060, tol_yaw=0.07
            )
            if done:
                self._go("APPROACH_B", t)
            return pkt
        if self.phase == "APPROACH_B":
            self.carry_pad_min = min(self.carry_pad_min, f["pad_contacts"])
            dock_b = np.array([self.slot_b[0], self.slot_b[1] - 0.415])
            done, pkt = self._walk_pose(f, dock_b, 0.5 * math.pi, tol_xy=0.028, tol_yaw=0.06)
            if done:
                self._go("PREPLACE", t)
            return pkt
        if self.phase == "PREPLACE":
            done, pkt = self._move(f, np.array([self.slot_b[0], self.slot_b[1], 0.610]), 0.008)
            if done:
                self._go("DESCEND_PLACE", t)
            return pkt
        if self.phase == "DESCEND_PLACE":
            obj_err = float(np.linalg.norm(obj[:2] - self.slot_b) * 1000.0)
            if not f["arm_busy"] and (t - self.last_cmd_tick) >= 7:
                if (obj_err <= 8.0 and abs(f["ee"][2] - 0.530) < 0.007) or self.sub >= 7:
                    self._go("RELEASE", t)
                    return noop_pkt(self.token)
                dxy = self.slot_b - obj[:2]
                tgt = np.array([f["ee"][0] + dxy[0], f["ee"][1] + dxy[1], 0.530])
                ref, dur = compute_ref_step(f["ee"], tgt, max_ref_norm=0.14)
                self.cid += 1
                self.last_cmd_tick = t
                self.sub += 1
                return move_pkt(self.cid, f["epoch"], ref, dur, self.token)
            return noop_pkt(self.token)
        if self.phase == "RELEASE":
            if not self.cmd_sent:
                self.cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], 0.044, self.token)
            if (t - self.enter_tick) >= 35:
                self._go("RETRACT", t)
            return noop_pkt(self.token)
        if self.phase == "RETRACT":
            done, pkt = self._move(
                f, np.array([self.slot_b[0], self.slot_b[1] - 0.05, 0.620]), 0.015, 4
            )
            if done:
                self._go("DONE", t)
            return pkt
        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return {
            "final_phase": self.phase,
            "carry_pad_min": self.carry_pad_min,
            "max_yaw_deg": round(self.max_yaw_deg, 1),
            "stopped": self.stopped,
            "trace": self.trace,
        }


def _run_tumbled(args: tuple[str, str, str, float]) -> tuple[str, dict[str, Any]]:
    ori_name, quat_str, mode_name, dz = args
    pid = f"g1_{ori_name}_{mode_name}"
    sc = {
        "id": pid,
        "arm": mode_name,
        "phase": 0,
        "shift": 0,
        "duration_ticks": 1200,
        "init_grip": 0.044,
        "disturbances": [f"CUBE_INIT_QUAT 0.435 0.000 0.518 {quat_str}"],
        "public_task": {"grasp_mode": mode_name.split("_dz")[0], "dz": dz},
    }
    rep = run_cold_episode(OUT_ROOT / "probes_g1" / pid, sc, SCENE_TWO_STATION, TumbledGraspProbe34)
    return pid, rep


def main() -> None:
    verify_frozen_integrity()
    ensure_cache_template()
    # Exact sideways quaternions (w x y z):
    #   longY (rot_x 90 deg -> long 44mm axis along Y, fingers close across 44mm unless yaw-aligned!): (0.7071, 0.7071, 0, 0)
    #   longX (rot_y 90 deg -> long 44mm axis along X, fingers close across 36mm!): (0.7071, 0, 0.7071, 0)
    #   diag45 (rot_z 45 * rot_y 90 -> long 44mm at 45 deg diagonal!): (0.6533, 0.2706, 0.6533, 0.2706)
    orientations = [
        ("longY_0deg", "0.7071068 0.7071068 0.0 0.0"),
        ("longX_90deg", "0.7071068 0.0 0.7071068 0.0"),
        ("diag_45deg", "0.6532815 0.2705981 0.6532815 0.2705981"),
    ]
    modes = [
        ("G0_fixed", 0.0),
        ("G1_z_dz002", 0.002),
        ("G1_zyaw_dz002", 0.002),
    ]
    tasks = [(on, qs, mn, dz) for on, qs in orientations for mn, dz in modes]
    print(f"Running {len(tasks)} tumbled-cube lift-and-hold probes (3 workers)...", flush=True)
    with ProcessPoolExecutor(max_workers=3) as ex:
        results = dict(ex.map(_run_tumbled, tasks))

    print(
        f"\n{'Probe':<30} {'Sideways':<8} {'gz':>6} {'dyaw':>6} {'maxZ':>6} {'hold':>5} {'OK':>3} {'Stop':>4}"
    )
    print("-" * 76)
    for pid, r in sorted(results.items()):
        print(
            f"{pid:<30} {str(r['init_feat'].get('is_sideways')):<8} {r['grasp_xyz'][2]:6.4f} "
            f"{r['target_dyaw_deg']:6.1f} {r['max_lift_z']:6.4f} {r['hold_pad3_ticks']:5d} "
            f"{int(r['lifted_and_held_ok']):3d} {int(r['stopped']):4d}"
        )

    # Also test held-out 90-degree L-station carry-turn end-to-end!
    print("\n=== PROBE 3: HELD-OUT 90-DEGREE L-STATION CARRY-TURN SMOKE ===", flush=True)
    sc_l = {
        "id": "probe_l_station_90deg",
        "arm": "probe_l",
        "phase": 0,
        "shift": 0,
        "duration_ticks": 4200,
        "init_grip": 0.044,
        "disturbances": ["CUBE_INIT 0.435 0.000 0.522"],
        "public_task": {"slot_b_xy": [-0.150, 0.675]},
    }
    l_dir = OUT_ROOT / "probes_g1/probe_l_station_90deg"
    l_rep = run_cold_episode(l_dir, sc_l, SCENE_L_STATION, LStationCarryProbe34)
    raw = np.fromfile(l_dir / "states.bin", dtype=np.float64).reshape(-1, 64)
    marks = (l_dir / "markers.csv").read_text().splitlines()
    orig = next(
        int(ln.split(",")[0])
        for ln in marks[1:]
        if len(ln.split(",")) >= 3 and ln.split(",")[2] == "origin"
    )
    post = raw[raw[:, 0] >= orig]
    err_mm = float(np.linalg.norm(post[-1, 49:51] - np.array([-0.150, 0.675])) * 1000.0)
    l_truth = {
        "final_base": [round(float(x), 4) for x in post[-1, 8:11]],
        "final_obj": [round(float(x), 4) for x in post[-1, 49:52]],
        "slot_b_err_mm": round(err_mm, 2),
        "obj_sup_final": int(round(post[-1, 61])),
        "pad_final": int(round(post[-1, 59])),
        "self_col": int(np.sum(post[:, 5] > 0.5)),
        "table_col": int(np.sum(post[:, 6] > 0.5)),
        "max_tilt_deg": round(float(np.max(post[:, 62])), 2),
        "max_solve_ms": round(float(np.max(post[:, 63])), 2),
        "stop_markers": [ln for ln in marks if "SAFETY_STOP" in ln],
    }
    print("L-station report:", json.dumps(l_rep, indent=2))
    print("L-station truth:", json.dumps(l_truth, indent=2))
    (OUT_ROOT / "probes_g1/summary.json").write_text(
        json.dumps({"tumbled": results, "l_station": {"report": l_rep, "truth": l_truth}}, indent=2)
    )


if __name__ == "__main__":
    main()
