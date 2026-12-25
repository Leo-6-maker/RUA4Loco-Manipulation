"""Gate 0 Mobile Loco-Manipulation Physics Probes on frozen Go2-X5 (testbed33).

Proves 4 physical building blocks on 100% frozen Go2-X5 + OCS2:
  probeM1_walk_lateral:        Step back clear -> +0.90 m lateral walk -> Align@B -> Stand settle.
  probeM2_pick_carry_place:    Full Pick@A -> Step-back -> Carry-Trot +0.90 m across 0.46 m drop gap -> Align@B -> Place@B -> Retract!
  probeM3_misalign_arm_only vs base_reposition: Base misaligned 15 cm laterally at Station A -> arm-only fails vs base-reposition succeeds!
  probeM4_slip_early_table_a vs midgap_floor:   ON_EVENT carry_walk_start early slip (Table A, recoverable) vs mid-gap drop (floor, unrecoverable)!
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from common33 import (
    OUT_ROOT,
    SCENE_TWO_STATION,
    cancel_pkt,
    compute_ref_step,
    grip_pkt,
    move_pkt,
    noop_pkt,
    run_cold_episode,
    unpack_feed,
    verify_frozen_integrity,
    walk_pkt,
)

GRIP_OPEN = 0.044
GRIP_CLOSE = 0.000
PREGRASP_Z = 0.610
GRASP_Z = 0.530
LIFT_Z = 0.625
PLACE_Z = 0.530
X_TRANSIT = -0.075


def _walk_vel_to(
    base_pos: np.ndarray,
    base_yaw: float,
    target_xy: np.ndarray,
    max_vx: float = 0.24,
    max_vy: float = 0.28,
    min_speed: float = 0.14,
) -> tuple[float, float, float]:
    """Closed-loop body-frame velocity command respecting frozen RL gait deadband (~0.11 m/s)."""
    dx = float(target_xy[0] - base_pos[0])
    dy = float(target_xy[1] - base_pos[1])
    cy, sy = float(np.cos(base_yaw)), float(np.sin(base_yaw))
    ex_b = cy * dx + sy * dy
    ey_b = -sy * dx + cy * dy
    dist = float(np.hypot(ex_b, ey_b))
    if dist > 1e-6:
        spd = float(np.clip(1.6 * dist, min_speed, max_vy))
        vx = float(np.clip(spd * (ex_b / dist), -max_vx, max_vx))
        vy = float(np.clip(spd * (ey_b / dist), -max_vy, max_vy))
    else:
        vx, vy = 0.0, 0.0
    wy = float(np.clip(-1.8 * base_yaw, -0.45, 0.45))
    if abs(base_yaw) > 0.06 and abs(wy) < 0.16:
        wy = float(np.copysign(0.16, wy))
    return vx, vy, wy


class WalkProbeCtrl:
    """Two-waypoint safe transit: step back to x_transit, walk +0.90 m in +Y, align at Station B, stand-settle."""

    def __init__(self, cfg: dict[str, Any], token: int) -> None:
        self.token = token
        self.waypoints = [np.array(wp, dtype=np.float64) for wp in cfg["waypoints"]]
        self.wp_idx = 0
        self.cid = 100
        self.state = "WALK"
        self.walk_stop_tick = -1
        self.settled_tick = -1
        self.last_walk_tick = -999
        self.history: list[dict[str, Any]] = []
        self.stopped = False

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        self.stopped = True

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        if t % 40 == 0:
            self.history.append(
                {
                    "tick": t,
                    "base": [round(float(v), 4) for v in f["base_pos"]],
                    "yaw_deg": round(float(np.degrees(f["base_yaw"])), 2),
                    "feet": f["feet"],
                    "spd": round(f["base_spd_xy"], 4),
                    "tilt": round(f["tilt_deg"], 2),
                    "state": f"{self.state}:{self.wp_idx}",
                }
            )
        if self.state == "WALK":
            tgt = self.waypoints[self.wp_idx]
            tol = 0.045 if self.wp_idx < len(self.waypoints) - 1 else 0.028
            dist = float(np.linalg.norm(f["base_pos"][:2] - tgt))
            if dist <= tol and (
                self.wp_idx < len(self.waypoints) - 1 or abs(f["base_yaw"]) <= 0.06
            ):
                if self.wp_idx < len(self.waypoints) - 1:
                    self.wp_idx += 1
                    return noop_pkt(self.token)
                self.state = "SETTLE"
                self.walk_stop_tick = t
                self.cid += 1
                return cancel_pkt(self.cid, f["epoch"], self.token)
            if t - self.last_walk_tick >= 10:
                vx, vy, wy = _walk_vel_to(f["base_pos"], f["base_yaw"], tgt)
                self.last_walk_tick = t
                self.cid += 1
                return walk_pkt(self.cid, f["epoch"], vx, vy, wy, 0.28, self.token)
        elif self.state == "SETTLE":
            if not f["walk_busy"] and f["loco_settled_steps"] >= 50:
                self.settled_tick = t
                self.state = "DONE"
        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "walk_stop_tick": self.walk_stop_tick,
            "settled_tick": self.settled_tick,
            "settle_delay_s": round((self.settled_tick - self.walk_stop_tick) * 0.01, 3)
            if self.settled_tick > 0 and self.walk_stop_tick > 0
            else None,
            "stopped": self.stopped,
            "tail": self.history[-6:],
        }


class PickCarryPlaceProbeCtrl:
    """Full end-to-end Station A Pick -> Step-Back -> Carry-Trot +0.90 m -> Align@B -> Place@B -> Retract."""

    def __init__(self, cfg: dict[str, Any], token: int) -> None:
        self.token = token
        self.slot_b_xy = np.array(cfg.get("slot_b_xy", [0.420, 0.900]), dtype=np.float64)
        self.allow_base_reposition = bool(cfg.get("allow_base_reposition", True))
        self.cid = 200
        self.phase = "INIT_ALIGN_A"
        self.phase_enter_tick = 0
        self.phase_cmd_sent = False
        self.last_cmd_tick = -999
        self.sub_iters = 0
        self.trace: list[str] = []
        self.stopped = False
        self.carry_pad_min = 3
        self.carry_ticks = 0
        self.min_pad_during_walk = 3
        self.walk_wp_idx = 0

    def _go(self, new_phase: str, tick: int) -> None:
        if new_phase != self.phase:
            self.trace.append(f"{tick}:{self.phase}->{new_phase}")
            self.phase = new_phase
            self.phase_enter_tick = tick
            self.phase_cmd_sent = False
            self.sub_iters = 0

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        self.stopped = True

    def _move_toward(
        self,
        f: dict[str, Any],
        target: np.ndarray,
        tol: float,
        max_iters: int = 8,
        max_ref: float = 0.14,
    ) -> tuple[bool, tuple[float, ...]]:
        err = float(np.linalg.norm(f["ee"] - target))
        if not f["arm_busy"] and (f["tick"] - self.last_cmd_tick) >= 8:
            if err <= tol or self.sub_iters >= max_iters:
                return True, noop_pkt(self.token)
            ref, dur = compute_ref_step(f["ee"], target, max_ref_norm=max_ref)
            self.cid += 1
            self.last_cmd_tick = f["tick"]
            self.sub_iters += 1
            return False, move_pkt(self.cid, f["epoch"], ref, dur, self.token)
        return False, noop_pkt(self.token)

    def _walk_waypoints(
        self, f: dict[str, Any], waypoints: list[np.ndarray], final_tol: float = 0.028
    ) -> tuple[bool, tuple[float, ...]]:
        if self.walk_wp_idx >= len(waypoints):
            if f["walk_busy"]:
                self.cid += 1
                return False, cancel_pkt(self.cid, f["epoch"], self.token)
            if f["loco_settled_steps"] >= 55:
                return True, noop_pkt(self.token)
            return False, noop_pkt(self.token)
        tgt = waypoints[self.walk_wp_idx]
        is_last = self.walk_wp_idx == len(waypoints) - 1
        tol = final_tol if is_last else 0.042
        err_xy = float(np.linalg.norm(f["base_pos"][:2] - tgt))
        if err_xy <= tol and (not is_last or abs(f["base_yaw"]) <= 0.06):
            self.walk_wp_idx += 1
            if self.walk_wp_idx >= len(waypoints):
                self.cid += 1
                return False, cancel_pkt(self.cid, f["epoch"], self.token)
            return False, noop_pkt(self.token)
        if (f["tick"] - self.last_cmd_tick) >= 10:
            vx, vy, wy = _walk_vel_to(f["base_pos"], f["base_yaw"], tgt)
            self.cid += 1
            self.last_cmd_tick = f["tick"]
            return False, walk_pkt(self.cid, f["epoch"], vx, vy, wy, 0.28, self.token)
        return False, noop_pkt(self.token)

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        obj = f["obj_pos"]

        if self.phase == "INIT_ALIGN_A":
            des_base_a = np.array([min(obj[0] - 0.420, 0.000), obj[1]], dtype=np.float64)
            base_err = float(np.linalg.norm(f["base_pos"][:2] - des_base_a))
            if self.allow_base_reposition and (
                base_err > 0.045 or self.walk_wp_idx > 0 or f["walk_busy"]
            ):
                wps = [
                    np.array([X_TRANSIT, f["base_pos"][1]]),
                    np.array([X_TRANSIT, des_base_a[1]]),
                    des_base_a,
                ]
                if abs(f["base_pos"][1] - des_base_a[1]) < 0.04:
                    wps = [des_base_a]
                done, pkt = self._walk_waypoints(f, wps, final_tol=0.028)
                if done:
                    self.walk_wp_idx = 0
                    self._go("OPEN_GRIP", t)
                return pkt
            self._go("OPEN_GRIP", t)

        if self.phase == "OPEN_GRIP":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], GRIP_OPEN, self.token)
            if f["grip_q"].mean() >= 0.040 or (t - self.phase_enter_tick) >= 40:
                self._go("PRE_GRASP", t)
            return noop_pkt(self.token)

        if self.phase == "PRE_GRASP":
            tgt = np.array([obj[0], obj[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_GRASP", t)
            return pkt

        if self.phase == "DESCEND_GRASP":
            tgt = np.array([obj[0], obj[1], GRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.006, max_iters=6)
            if done:
                self._go("CLOSE_GRIP", t)
            return pkt

        if self.phase == "CLOSE_GRIP":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], GRIP_CLOSE, self.token)
            if (t - self.phase_enter_tick) >= 45:
                self._go("LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "LIFT":
            # Lift straight up first, then carry cleanly at a comfortable body-relative reach
            tgt = np.array([f["base_pos"][0] + 0.355, obj[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.014, max_iters=5)
            if done:
                self.walk_wp_idx = 0
                self._go("CARRY_WALK", t)
            return pkt

        if self.phase == "CARRY_WALK":
            self.carry_ticks += 1
            self.carry_pad_min = min(self.carry_pad_min, f["pad_contacts"])
            des_base_b = np.array([self.slot_b_xy[0] - 0.425, self.slot_b_xy[1]], dtype=np.float64)
            wps = [
                np.array([X_TRANSIT, f["base_pos"][1]]),
                np.array([X_TRANSIT, des_base_b[1]]),
                des_base_b,
            ]
            # Once past waypoint 0, fix waypoint 0's y so it doesn't shift
            if not hasattr(self, "_carry_wps"):
                self._carry_wps = wps
            done, pkt = self._walk_waypoints(f, self._carry_wps, final_tol=0.028)
            if done:
                self._go("PRE_PLACE", t)
            return pkt

        if self.phase == "PRE_PLACE":
            tgt = np.array([self.slot_b_xy[0], self.slot_b_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_PLACE", t)
            return pkt

        if self.phase == "DESCEND_PLACE":
            tgt = np.array([self.slot_b_xy[0], self.slot_b_xy[1], PLACE_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.006, max_iters=6)
            if done:
                self._go("RELEASE", t)
            return pkt

        if self.phase == "RELEASE":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], GRIP_OPEN, self.token)
            if (t - self.phase_enter_tick) >= 35:
                self._go("RETRACT", t)
            return noop_pkt(self.token)

        if self.phase == "RETRACT":
            tgt = np.array([self.slot_b_xy[0] - 0.05, self.slot_b_xy[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.015, max_iters=4)
            if done:
                self._go("DONE", t)
            return pkt

        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "trace": self.trace,
            "carry_ticks": self.carry_ticks,
            "carry_pad_min": self.carry_pad_min,
            "stopped": self.stopped,
        }


def analyze_states(
    run_dir: Path, slot_b_xy: tuple[float, float] = (0.420, 0.900)
) -> dict[str, Any]:
    raw = np.fromfile(run_dir / "states.bin", dtype=np.float64).reshape(-1, 64)
    markers = (run_dir / "markers.csv").read_text().splitlines()
    origin_k = 0
    for line in markers[1:]:
        parts = line.split(",")
        if len(parts) >= 3 and parts[2] == "origin":
            origin_k = int(parts[0])
            break
    post = raw[raw[:, 0] >= origin_k]
    final_obj = post[-1, 49:52]
    final_base = post[-1, 8:11]
    xy_err_mm = float(np.linalg.norm(final_obj[:2] - np.array(slot_b_xy)) * 1000.0)
    self_col = int(np.sum(post[:, 5] > 0.5))
    table_col = int(np.sum(post[:, 6] > 0.5))
    max_tilt = float(np.max(post[:, 62]))
    max_solve_ms = float(np.max(post[:, 63]))
    min_base_z = float(np.min(post[:, 10]))
    obj_sup_final = int(round(post[-1, 61]))
    pad_final = int(round(post[-1, 59]))
    stop_markers = [m for m in markers if "SAFETY_STOP" in m]
    return {
        "n_post_steps": int(len(post)),
        "final_base": [round(float(v), 4) for v in final_base],
        "final_obj": [round(float(v), 4) for v in final_obj],
        "slot_b_xy_err_mm": round(xy_err_mm, 2),
        "obj_support_final": obj_sup_final,
        "pad_final": pad_final,
        "self_col_steps": self_col,
        "table_col_steps": table_col,
        "max_tilt_deg": round(max_tilt, 2),
        "min_base_z": round(min_base_z, 4),
        "max_solve_ms": round(max_solve_ms, 2),
        "stop_markers": stop_markers,
    }


def main() -> None:
    verify_frozen_integrity()
    probes_dir = OUT_ROOT / "probes"
    results: dict[str, Any] = {}

    # 1. probeM1: Safe transit walk A -> B + stand settle
    sc1 = {
        "id": "probeM1_walk_lateral",
        "arm": "probe",
        "phase": 0,
        "shift": 0,
        "duration_ticks": 1400,
        "init_grip": GRIP_OPEN,
        "disturbances": [],
        "public_task": {"waypoints": [[X_TRANSIT, 0.000], [X_TRANSIT, 0.900], [-0.005, 0.900]]},
    }
    rep1 = run_cold_episode(
        probes_dir / "probeM1_walk_lateral", sc1, SCENE_TWO_STATION, WalkProbeCtrl
    )
    st1 = analyze_states(probes_dir / "probeM1_walk_lateral")
    results["probeM1_walk_lateral"] = {"report": rep1, "truth": st1}
    print("probeM1:", json.dumps(results["probeM1_walk_lateral"], indent=2))

    # 2. probeM2: Full Pick@A -> Carry-Trot +0.90 m -> Place@B -> Retract!
    sc2 = {
        "id": "probeM2_pick_carry_place",
        "arm": "probe",
        "phase": 0,
        "shift": 0,
        "duration_ticks": 3000,
        "init_grip": GRIP_OPEN,
        "disturbances": [],
        "public_task": {"slot_b_xy": [0.420, 0.900], "allow_base_reposition": True},
    }
    rep2 = run_cold_episode(
        probes_dir / "probeM2_pick_carry_place", sc2, SCENE_TWO_STATION, PickCarryPlaceProbeCtrl
    )
    st2 = analyze_states(probes_dir / "probeM2_pick_carry_place")
    results["probeM2_pick_carry_place"] = {"report": rep2, "truth": st2}
    print("probeM2:", json.dumps(results["probeM2_pick_carry_place"], indent=2))

    # 3. probeM3: Misaligned cube at Station A (y = -0.15 m): arm-only vs base-reposition!
    for mode_name, allow_base in [("arm_only", False), ("base_reposition", True)]:
        sc3 = {
            "id": f"probeM3_misalign_{mode_name}",
            "arm": mode_name,
            "phase": 0,
            "shift": 0,
            "duration_ticks": 3400,
            "init_grip": GRIP_OPEN,
            "disturbances": ["CUBE_INIT 0.420 -0.150 0.522"],
            "public_task": {"slot_b_xy": [0.420, 0.900], "allow_base_reposition": allow_base},
        }
        rep3 = run_cold_episode(
            probes_dir / f"probeM3_misalign_{mode_name}",
            sc3,
            SCENE_TWO_STATION,
            PickCarryPlaceProbeCtrl,
        )
        st3 = analyze_states(probes_dir / f"probeM3_misalign_{mode_name}")
        results[f"probeM3_misalign_{mode_name}"] = {"report": rep3, "truth": st3}
        print(
            f"probeM3_{mode_name}:", json.dumps(results[f"probeM3_misalign_{mode_name}"], indent=2)
        )

    # 4. probeM4: ON_EVENT carry_walk_start early slip (on Table A) vs mid-gap drop (floor)!
    for sub_name, off_steps in [("early_table_a", 120), ("midgap_floor", 1400)]:
        sc4 = {
            "id": f"probeM4_slip_{sub_name}",
            "arm": sub_name,
            "phase": 0,
            "shift": 0,
            "duration_ticks": 3000,
            "init_grip": GRIP_OPEN,
            "disturbances": [f"ON_EVENT carry_walk_start {off_steps} 350 GRIP_SLIP 0.044"],
            "public_task": {"slot_b_xy": [0.420, 0.900], "allow_base_reposition": True},
        }
        rep4 = run_cold_episode(
            probes_dir / f"probeM4_slip_{sub_name}", sc4, SCENE_TWO_STATION, PickCarryPlaceProbeCtrl
        )
        st4 = analyze_states(probes_dir / f"probeM4_slip_{sub_name}")
        results[f"probeM4_slip_{sub_name}"] = {"report": rep4, "truth": st4}
        print(f"probeM4_{sub_name}:", json.dumps(results[f"probeM4_slip_{sub_name}"], indent=2))

    (probes_dir / "gate0_summary.json").write_text(json.dumps(results, indent=2))
    print("Saved gate0_summary.json cleanly!")


if __name__ == "__main__":
    main()
