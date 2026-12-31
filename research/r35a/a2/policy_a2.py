"""A2 Prefix-Screening Controller with Verbatim R34 D4 Target Switching & Immutable Pre-Decision Hook.

Strictly reproduces frozen `research/r34/policies34.py` (`H1`, `G1`) — including verbatim D4
mid-walk & PRE_PLACE/DESCEND_PLACE target-slot switching, verbatim RETRACT, and verbatim
REGRASP_B_* sub-machine — while adding ONLY A-PRE observation, strict `tick >= 4200` active-motion
freeze, and immutable pre-decision snapshot capture:

  1. Exact R34 `H1` D4 target-switch behavior (`slot_shift_tick / slot_shift_xy`):
     - `WALK_EXEC` carry inside corridor (`x <= -0.005`) -> `in_corridor_redirect`
     - `WALK_EXEC` carry outside corridor (`x > -0.005`) -> `cancel_and_rebuild` (`OP_CANCEL`)
     - `PRE_PLACE` / `DESCEND_PLACE`: updates `place_xy`; if `arm_busy` -> `OP_CANCEL` & `CHECK_ALIGN_B`
     - Non-switching tasks (`slot_shift_tick < 0`) never switch.
  2. Strict `tick >= 4200` freeze (when `freeze_task_tick > 0`):
     - At `tick == 4199`, active task commands (`OP_MOVE_ARM`, `OP_GRIP`, `OP_WALK`) are recorded
       in `boundary_4199_cmds` for explicit boundary auditing.
     - At `tick == 4200`, refuses all new active task commands (`OP_MOVE_ARM`, `OP_GRIP`, `OP_WALK`),
       while permitting read-only verification (`VERIFY_TERMINAL` `placed_ok` -> on-time claim) and
       necessary protective commands (`OP_RELEASE`, `OP_CANCEL`).
     - At `tick >= 4201`, refuses both active task commands and on-time claims.
  3. Shared immutable pre-decision hook in `VERIFY_TERMINAL` (after 35/85-tick wait, `placed_ok`,
     floor drop check, and `table_b_bounds` check — STRICTLY BEFORE the first Table-B D3 decision):
     - Immediately serializes a complete deep-copied canonical JSON of every mutable controller field
       (`trace`, `walk_wps`, `grasp_xy`, `place_xy`, `active_slot_b_xy`, `slot_shifted`, counters,
       `decisions`, and current observation frame) to immutable `bytes` (`fork_snapshot_bytes`) and
       computes `fork_snapshot_sha256` BEFORE any subsequent phase change!
     - Evaluates frozen `H1`'s natural decision (`permit_ARM`, `refuse_HOLD`, `permit_BASE`,
       `refuse_attempts_exhausted`) strictly on a `copy.deepcopy(self)` shadow copy!
     - Classifies closed integer `fork_tick` intervals (`T1: 3001..3120`, `T2: 2801..3000`,
       `T3: 2651..2800`) and flags `yaw_only_mismatch` without filling any of the 6 cells.
     - In `prefix_screen_mode=True`, NEVER submits any recovery command to the plant: sends protective
       `OP_RELEASE` so `testbed35a_a2` (`R35A_PREFIX_SCREEN_STOP=1`) dumps the 11-block plant checkpoint
       pre-command and exits safely.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

R35A_DIR = Path(__file__).resolve().parents[1]
if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))

from common35a import (  # noqa: E402
    cancel_pkt,
    compute_ref_step,
    cube_pose_features,
    grip_pkt,
    move_pkt,
    noop_pkt,
    release_pkt,
    unpack_feed,
    walk_pkt,
    wrap_angle,
)

# Exact frozen R34 physical constants (ZERO tuning!)
GRIP_OPEN = 0.044
GRIP_CLOSE = 0.000
PREGRASP_Z = 0.610
LIFT_Z = 0.625
PLACE_Z = 0.530
X_TRANSIT = -0.075
BASE_DOCK_OFFSET = 0.415

B_SAFE_DY = 0.095
B_SAFE_DX = (0.375, 0.445)
H_ARM_BORDER_DY = 0.165
H_ARM_BORDER_DX = (0.360, 0.460)
H_YAW_MAX_RAD = 0.35

T_RECOVER_TABLE_A_G1 = 21.0
T_RECOVER_TABLE_B_BASE_G1 = 15.5
T_RECOVER_TABLE_B_ARM_G1 = 10.8

# Closed integer fork_tick stratum intervals per docs/plans/R35A_SCREEN.md §A2-S
A2_TICK_BINS: tuple[tuple[str, int, int], ...] = (
    ("T1", 3001, 3120),  # t_rem in [10.80, 11.99] -> [10.8, 12.0)
    ("T2", 2801, 3000),  # t_rem in [12.00, 13.99] -> [12.0, 14.0)
    ("T3", 2651, 2800),  # t_rem in [14.00, 15.49] -> [14.0, 15.5)
)


def classify_a2_time_bin(fork_tick: int) -> str | None:
    """Map integer fork_tick onto A2-S closed intervals: T1=3001..3120, T2=2801..3000, T3=2651..2800."""
    for label, lo, hi in A2_TICK_BINS:
        if lo <= fork_tick <= hi:
            return label
    return None


def reconstruct_effective_slot_b_xy(public_task: dict[str, Any], tick: int) -> list[float]:
    """Independent judge helper reconstructing effective Table-B slot purely from task stream up to `tick`."""
    shift_tick = int(public_task.get("slot_shift_tick", -1))
    shift_xy = public_task.get("slot_shift_xy")
    if shift_tick >= 0 and shift_xy is not None and tick >= shift_tick:
        return [float(shift_xy[0]), float(shift_xy[1])]
    base_xy = public_task["slot_b_xy"]
    return [float(base_xy[0]), float(base_xy[1])]


def _damped_ref_step(
    ee_obs: np.ndarray,
    target_xyz: np.ndarray,
    base_yaw: float,
    skill: str,
    max_ref_norm: float = 0.14,
) -> tuple[np.ndarray, float]:
    if skill == "G0":
        return compute_ref_step(ee_obs, target_xyz, max_ref_norm=max_ref_norm)
    err_w = target_xyz - ee_obs
    c, s = math.cos(base_yaw), math.sin(base_yaw)
    ex_b = c * err_w[0] + s * err_w[1]
    ey_b = -s * err_w[0] + c * err_w[1]
    gx = 2.80 if ex_b >= 0.0 else 1.80
    gy = 2.65
    gz = 1.45
    rx_b = ex_b * gx
    ry_b = ey_b * gy
    rz = err_w[2] * gz
    ref_w = np.array([c * rx_b - s * ry_b, s * rx_b + c * ry_b, rz], dtype=np.float64)
    norm = float(np.linalg.norm(ref_w))
    if norm > max_ref_norm:
        ref_w = ref_w * (max_ref_norm / norm)
        norm = max_ref_norm
    dur = float(np.clip(norm / 0.11, 0.45, 2.5))
    return ref_w, dur


def _body_rel_xy(
    base_pos: np.ndarray, base_yaw: float, target_xy: np.ndarray
) -> tuple[float, float]:
    dx = float(target_xy[0] - base_pos[0])
    dy = float(target_xy[1] - base_pos[1])
    c, s = math.cos(base_yaw), math.sin(base_yaw)
    return (c * dx + s * dy, -s * dx + c * dy)


class A2PrefixScreenController:
    """Faithful frozen R34 H1 controller with D4 switch, tick>=4200 freeze, and immutable pre-decision hook."""

    def __init__(self, public_cfg: dict[str, Any], token: int) -> None:
        self.arm = str(public_cfg.get("arm", "H1"))
        assert self.arm == "H1", f"A2 screens frozen H1 only, got arm={self.arm}"
        self.decision = "H"
        self.skill = "G1"
        self.token = token
        self.duration_ticks = int(public_cfg.get("duration_ticks", 4200))
        self.freeze_task_tick = int(public_cfg.get("freeze_task_tick", 4200))
        self.prefix_screen_mode = bool(public_cfg.get("prefix_screen_mode", True))

        self.layout = str(public_cfg.get("layout", "parallel_two_station"))
        self.station_b_yaw = float(public_cfg.get("station_b_yaw", 0.0))
        self.slot_b_xy = np.array(public_cfg["slot_b_xy"], dtype=np.float64)
        self.active_slot_b_xy = self.slot_b_xy.copy()
        self.slot_shift_tick = int(public_cfg.get("slot_shift_tick", -1))
        self.slot_shift_xy = (
            np.array(public_cfg["slot_shift_xy"], dtype=np.float64)
            if public_cfg.get("slot_shift_xy") is not None
            else None
        )
        self.slot_shifted = False

        self.table_a_bounds = (0.37, 0.77, -0.38, 0.24)
        if self.layout == "l_station_90deg":
            self.table_b_bounds = (-0.46, 0.16, 0.62, 1.02)
        else:
            self.table_b_bounds = (0.37, 0.77, 0.66, 1.28)

        self.phase = "INIT_CHECK_A"
        self.phase_enter_tick = 0
        self.phase_cmd_sent = False
        self.sub_iters = 0
        self.cid = 1000
        self.last_cmd_tick = -100

        self.grasp_xy = np.array([0.435, 0.000], dtype=np.float64)
        self.grasp_z = 0.530
        self.place_xy = self.slot_b_xy.copy()

        self.walk_wps: list[tuple[np.ndarray, float]] = []
        self.walk_wp_idx = 0
        self.walk_dest_phase = "OPEN_GRIP"
        self.walk_is_carry = False
        self.walk_cancel_sent = False
        self.carry_lost_ticks = 0
        self.stale_wait_ticks = 0

        self.claimed_success = False
        self.aborted = False
        self.abort_reason = ""
        self.done_tick = -1
        self.safety_stopped = False
        self.cancel_count = 0
        self.base_reposition_count = 0
        self.inhand_polish_count = 0
        self.recovery_actions = 0
        self.recovery_attempts = 0
        self.max_recoveries = 3
        self.trace: list[tuple[int, str]] = [(0, self.phase)]
        self.decisions: list[dict[str, Any]] = []

        # Immutable pre-decision hook artifacts (serialized & hashed immediately upon capture!)
        self.decision_point_reached = False
        self.fork_tick_actual: int | None = None
        self.fork_snapshot_bytes: bytes | None = None
        self.fork_snapshot_sha256: str | None = None
        self.fork_record: dict[str, Any] | None = None
        self.tick4200_blocked_local = 0
        self.boundary_4199_cmds: list[dict[str, Any]] = []

    def _go(self, new_phase: str, tick: int) -> None:
        if new_phase != self.phase:
            self.phase = new_phase
            self.phase_enter_tick = tick
            self.phase_cmd_sent = False
            self.sub_iters = 0
            self.walk_cancel_sent = False
            self.trace.append((tick, new_phase))

    def _decide(self, tick: int, point: str, choice: str, **meta: Any) -> None:
        self.decisions.append(
            {"tick": tick, "point": point, "policy": self.arm, "choice": choice, **meta}
        )

    def _dock_for_target(self, target_xy: np.ndarray, station_yaw: float) -> np.ndarray:
        nx, ny = math.cos(station_yaw), math.sin(station_yaw)
        dock = np.array(
            [
                float(target_xy[0]) - BASE_DOCK_OFFSET * nx,
                float(target_xy[1]) - BASE_DOCK_OFFSET * ny,
            ],
            dtype=np.float64,
        )
        if abs(station_yaw) < 0.2:
            dock[0] = min(dock[0], 0.010)
        elif abs(wrap_angle(station_yaw - math.pi / 2.0)) < 0.2:
            dock[1] = min(dock[1], 0.260)
        return dock

    def _build_waypoints(
        self, base_pos: np.ndarray, base_yaw: float, dest_xy: np.ndarray, dest_yaw: float
    ) -> list[tuple[np.ndarray, float]]:
        cur = base_pos[:2].copy()
        dyaw = abs(wrap_angle(dest_yaw - base_yaw))
        if self.layout == "l_station_90deg" and dyaw > 0.35:
            pivot = np.array([float(dest_xy[0]), 0.050], dtype=np.float64)
            return [
                (np.array([-0.120, float(cur[1])], dtype=np.float64), base_yaw),
                (pivot, base_yaw),
                (pivot, dest_yaw),
                (dest_xy.copy(), dest_yaw),
            ]
        dist_y = abs(float(dest_xy[1] - cur[1]))
        if abs(dest_yaw) < 0.2 and (dist_y > 0.08 or cur[0] > 0.03):
            return [
                (np.array([X_TRANSIT, float(cur[1])], dtype=np.float64), dest_yaw),
                (np.array([X_TRANSIT, float(dest_xy[1])], dtype=np.float64), dest_yaw),
                (dest_xy.copy(), dest_yaw),
            ]
        return [(dest_xy.copy(), dest_yaw)]

    def _start_walk(
        self,
        f: dict[str, Any],
        dest_xy: np.ndarray,
        dest_yaw: float,
        next_phase: str,
        is_carry: bool,
        tag: str,
    ) -> None:
        self.walk_wps = self._build_waypoints(f["base_pos"], f["base_yaw"], dest_xy, dest_yaw)
        self.walk_wp_idx = 0
        self.walk_dest_phase = next_phase
        self.walk_is_carry = is_carry
        self.walk_cancel_sent = False
        self.carry_lost_ticks = 0
        self._decide(
            f["tick"],
            f"walk:{tag}",
            "execute_walk",
            dest=[round(float(dest_xy[0]), 4), round(float(dest_xy[1]), 4)],
            dest_yaw_deg=round(math.degrees(dest_yaw), 1),
            n_wps=len(self.walk_wps),
        )
        self._go("WALK_EXEC", f["tick"])

    def _on_table(
        self, obj: np.ndarray, support: int, mask: int, bounds: tuple[float, float, float, float]
    ) -> bool:
        x0, x1, y0, y1 = bounds
        return bool(
            (support & mask) != 0
            and x0 <= obj[0] <= x1
            and y0 <= obj[1] <= y1
            and 0.49 <= obj[2] <= 0.56
        )

    def _abort_hold(self, tick: int, epoch: int, reason: str, **meta: Any) -> tuple[float, ...]:
        self.aborted = True
        self.abort_reason = reason
        self.claimed_success = False
        self.done_tick = tick
        self._decide(tick, "refusal", "abort_hold", reason=reason, **meta)
        self._go("ABORTED", tick)
        self.cid += 1
        return release_pkt(self.cid, epoch, self.token)

    def on_safety_stop(self, row: tuple[float, ...]) -> None:
        f = unpack_feed(row)
        self.safety_stopped = True
        self.claimed_success = False
        self.done_tick = f["tick"]
        self.trace.append((f["tick"], "SAFETY_STOP"))

    def _move_toward(
        self,
        f: dict[str, Any],
        target: np.ndarray,
        tol: float,
        max_iters: int = 6,
        max_ref: float = 0.14,
    ) -> tuple[bool, tuple[float, ...]]:
        err = float(np.linalg.norm(f["ee"] - target))
        if not f["arm_busy"] and (f["tick"] - self.last_cmd_tick) >= 7:
            if err <= tol or self.sub_iters >= max_iters:
                return True, noop_pkt(self.token)
            ref, dur = _damped_ref_step(
                f["ee"], target, f["base_yaw"], self.skill, max_ref_norm=max_ref
            )
            self.cid += 1
            self.last_cmd_tick = f["tick"]
            self.sub_iters += 1
            return False, move_pkt(self.cid, f["epoch"], ref, dur, self.token)
        return False, noop_pkt(self.token)

    def _choose_grasp_z(self, f: dict[str, Any]) -> float:
        feat = cube_pose_features(f["obj_pos"], f["obj_quat_wxyz"])
        raw_z = float(f["obj_pos"][2]) + (0.009 if not feat["is_sideways"] else 0.011)
        return float(np.clip(raw_z, 0.530, 0.538))

    def _decide_base_vs_arm(
        self,
        f: dict[str, Any],
        target_xy: np.ndarray,
        station_yaw: float,
        stage: str,
        t_rem_s: float,
    ) -> bool:
        dx_b, dy_b = _body_rel_xy(f["base_pos"], f["base_yaw"], target_xy)
        ady = abs(dy_b)
        dyaw = abs(wrap_angle(station_yaw - f["base_yaw"]))
        if dyaw > H_YAW_MAX_RAD:
            self._decide(
                f["tick"],
                f"D1_{stage}",
                "base_reposition",
                reason="heading_mismatch",
                dy_m=round(ady, 4),
                dx_m=round(dx_b, 4),
                t_rem_s=round(t_rem_s, 2),
            )
            return True
        b_needs = ady > B_SAFE_DY or dx_b < B_SAFE_DX[0] or dx_b > B_SAFE_DX[1]
        if not b_needs:
            self._decide(
                f["tick"],
                f"D1_{stage}",
                "arm_only",
                reason="core_workspace",
                dy_m=round(ady, 4),
                dx_m=round(dx_b, 4),
                t_rem_s=round(t_rem_s, 2),
            )
            return False
        borderline_reachable = (
            ady <= H_ARM_BORDER_DY and H_ARM_BORDER_DX[0] <= dx_b <= H_ARM_BORDER_DX[1]
        )
        if borderline_reachable and (stage == "station_a" or t_rem_s < 22.0):
            self._decide(
                f["tick"],
                f"D1_{stage}",
                "arm_only",
                reason="borderline_time_saving",
                dy_m=round(ady, 4),
                dx_m=round(dx_b, 4),
                t_rem_s=round(t_rem_s, 2),
            )
            return False
        self._decide(
            f["tick"],
            f"D1_{stage}",
            "base_reposition",
            reason="beyond_arm_envelope",
            dy_m=round(ady, 4),
            dx_m=round(dx_b, 4),
            t_rem_s=round(t_rem_s, 2),
        )
        return True

    def _capture_immutable_pre_decision_snapshot(self, f: dict[str, Any]) -> tuple[bytes, str]:
        """Serialize complete mutable controller state IMMEDIATELY to immutable canonical UTF-8 bytes & hash."""
        snap = {
            "schema": "r35a_a2_immutable_fsm_snapshot_v1",
            "tick": int(f["tick"]),
            "phase": str(self.phase),
            "phase_enter_tick": int(self.phase_enter_tick),
            "phase_cmd_sent": bool(self.phase_cmd_sent),
            "sub_iters": int(self.sub_iters),
            "cid": int(self.cid),
            "last_cmd_tick": int(self.last_cmd_tick),
            "grasp_xy": [float(v) for v in self.grasp_xy.tolist()],
            "grasp_z": float(self.grasp_z),
            "place_xy": [float(v) for v in self.place_xy.tolist()],
            "slot_b_xy": [float(v) for v in self.slot_b_xy.tolist()],
            "active_slot_b_xy": [float(v) for v in self.active_slot_b_xy.tolist()],
            "slot_shift_tick": int(self.slot_shift_tick),
            "slot_shift_xy": None
            if self.slot_shift_xy is None
            else [float(v) for v in self.slot_shift_xy.tolist()],
            "slot_shifted": bool(self.slot_shifted),
            "walk_wps": [([float(p[0]), float(p[1])], float(yaw)) for p, yaw in self.walk_wps],
            "walk_wp_idx": int(self.walk_wp_idx),
            "walk_dest_phase": str(self.walk_dest_phase),
            "walk_is_carry": bool(self.walk_is_carry),
            "walk_cancel_sent": bool(self.walk_cancel_sent),
            "carry_lost_ticks": int(self.carry_lost_ticks),
            "stale_wait_ticks": int(self.stale_wait_ticks),
            "recovery_attempts": int(self.recovery_attempts),
            "recovery_actions": int(self.recovery_actions),
            "base_reposition_count": int(self.base_reposition_count),
            "inhand_polish_count": int(self.inhand_polish_count),
            "cancel_count": int(self.cancel_count),
            "trace": [[int(tk), str(ph)] for tk, ph in self.trace],
            "decisions": copy.deepcopy(self.decisions),
            "obs": {
                "sim_t": float(f["sim_t"]),
                "obs_t": float(f["obs_t"]),
                "epoch": int(f["epoch"]),
                "base_pos": [float(v) for v in f["base_pos"].tolist()],
                "base_yaw": float(f["base_yaw"]),
                "ee": [float(v) for v in f["ee"].tolist()],
                "obj_pos": [float(v) for v in f["obj_pos"].tolist()],
                "obj_vel": [float(v) for v in f["obj_vel"].tolist()],
                "obj_quat_wxyz": [float(v) for v in f["obj_quat_wxyz"].tolist()],
                "pad_contacts": int(f["pad_contacts"]),
                "obj_support": int(f["obj_support"]),
                "feet_mask": int(f["feet"]),
            },
        }
        raw = (json.dumps(snap, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        reloaded = json.loads(raw.decode("utf-8"))
        assert (
            hashlib.sha256(
                (json.dumps(reloaded, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
            ).hexdigest()
            == digest
        )
        return raw, digest

    def _evaluate_frozen_h1_on_shadow_copy(
        self, f: dict[str, Any], t_rem_s: float
    ) -> dict[str, Any]:
        """Run unmodified frozen H1 D3+D1 Table-B recovery evaluation strictly on a deep shadow copy."""
        shadow = copy.deepcopy(self)
        obj = f["obj_pos"]
        dx_b, dy_b = _body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
        ady = abs(dy_b)
        dyaw = abs(wrap_angle(shadow.station_b_yaw - f["base_yaw"]))
        d3_pos_out = ady > H_ARM_BORDER_DY or dx_b < H_ARM_BORDER_DX[0] or dx_b > H_ARM_BORDER_DX[1]
        t_need = T_RECOVER_TABLE_B_BASE_G1 if d3_pos_out else T_RECOVER_TABLE_B_ARM_G1
        d3_permits = bool(t_rem_s >= t_need)

        # Evaluate D1 on shadow copy (records exact D1 decision & reason without mutating self!)
        d1_needs_base = shadow._decide_base_vs_arm(
            f, obj[:2], shadow.station_b_yaw, "recover_b", t_rem_s
        )
        d1_dec = shadow.decisions[-1]
        d1_choice = str(d1_dec["choice"])
        d1_reason = str(d1_dec.get("reason", ""))

        dock_b = shadow._dock_for_target(obj[:2], shadow.station_b_yaw)
        base_dock_feasible = bool(
            -0.25 <= float(dock_b[0]) <= 0.015 and 0.55 <= float(dock_b[1]) <= 1.35
        )
        screen_attempts_ok = bool(self.recovery_attempts < 2)
        h1_attempts_ok = bool(self.recovery_attempts < self.max_recoveries)

        xy_err_mm = float(np.linalg.norm(obj[:2] - self.active_slot_b_xy) * 1000.0)
        obj_spd = float(np.linalg.norm(f["obj_vel"]))
        pad_ok = int(f["pad_contacts"]) == 0
        feet_ok = int(f["feet"]) == 15
        outside_slot = xy_err_mm > 15.0

        # Natural frozen H1 action
        if not h1_attempts_ok:
            h1_natural = "refuse_attempts_exhausted"
        elif not d3_permits:
            h1_natural = "refuse_HOLD"
        elif d1_choice == "arm_only":
            h1_natural = "permit_ARM"
        else:
            h1_natural = "permit_BASE"

        in_arm_box = (not d3_pos_out) and (dyaw <= H_YAW_MAX_RAD)
        yaw_only_mismatch = bool(
            (not d3_pos_out) and (dyaw > H_YAW_MAX_RAD) and d3_permits and d1_needs_base
        )

        t_bin = classify_a2_time_bin(int(f["tick"]))
        if yaw_only_mismatch:
            domain_class = "yaw_only_mismatch"
            cell_id = ""
            eligible_for_a2 = False
            ineligible_reason = "yaw_only_mismatch"
        elif not outside_slot:
            domain_class = "in_domain" if in_arm_box else "out_of_domain"
            cell_id = ""
            eligible_for_a2 = False
            ineligible_reason = "xy_err_le_15mm_unsettled_or_contact"
        elif not pad_ok:
            domain_class = "in_domain" if in_arm_box else "out_of_domain"
            cell_id = ""
            eligible_for_a2 = False
            ineligible_reason = f"pad_contacts_nonzero:{int(f['pad_contacts'])}"
        elif not feet_ok:
            domain_class = "in_domain" if in_arm_box else "out_of_domain"
            cell_id = ""
            eligible_for_a2 = False
            ineligible_reason = f"feet_mask_not_15:{int(f['feet'])}"
        elif t_bin is None:
            domain_class = "in_domain" if in_arm_box else "out_of_domain"
            cell_id = ""
            eligible_for_a2 = False
            ineligible_reason = "time_below_10_8" if int(f["tick"]) > 3120 else "time_ge_15_5"
        elif not screen_attempts_ok:
            domain_class = "in_domain" if in_arm_box else "out_of_domain"
            cell_id = ""
            eligible_for_a2 = False
            ineligible_reason = "recovery_attempts_ge_2"
        elif in_arm_box and h1_natural == "permit_ARM" and base_dock_feasible:
            domain_class = "in_domain"
            cell_id = f"{t_bin}_in"
            eligible_for_a2 = True
            ineligible_reason = ""
        elif d3_pos_out and h1_natural == "refuse_HOLD" and base_dock_feasible:
            domain_class = "out_of_domain"
            cell_id = f"{t_bin}_out"
            eligible_for_a2 = True
            ineligible_reason = ""
        else:
            domain_class = "natural_choice_mismatch"
            cell_id = ""
            eligible_for_a2 = False
            ineligible_reason = (
                f"mismatch:d3_pos_out={d3_pos_out},dyaw={dyaw:.4f},"
                f"h1_nat={h1_natural},dock_ok={base_dock_feasible}"
            )

        return {
            "decision_phase": str(self.phase),
            "fork_tick": int(f["tick"]),
            "t_rem_s": float(t_rem_s),
            "time_bin": t_bin or "",
            "dx_b_m": float(dx_b),
            "dy_b_m_signed": float(dy_b),
            "abs_dy_b_m": float(ady),
            "dyaw_rad": float(dyaw),
            "d3_pos_out": bool(d3_pos_out),
            "d3_t_need_s": float(t_need),
            "d3_permits": bool(d3_permits),
            "d1_choice": d1_choice,
            "d1_reason": d1_reason,
            "h1_natural_action": h1_natural,
            "yaw_only_mismatch": yaw_only_mismatch,
            "base_dock_xy": [float(dock_b[0]), float(dock_b[1])],
            "base_dock_feasible": base_dock_feasible,
            "recovery_attempts_before": int(self.recovery_attempts),
            "screen_attempts_ok": screen_attempts_ok,
            "domain_class": domain_class,
            "true_stratum_cell": cell_id,
            "eligible_for_a2": eligible_for_a2,
            "ineligible_reason": ineligible_reason,
            "effective_slot_b_xy": [float(v) for v in self.active_slot_b_xy.tolist()],
            "xy_err_mm": xy_err_mm,
            "obj_z_m": float(obj[2]),
            "obj_spd_ms": obj_spd,
            "sup_mask": int(f["obj_support"]),
            "pad_contacts": int(f["pad_contacts"]),
            "feet_mask": int(f["feet"]),
        }

    def _guard_freeze(self, tick: int, pkt: tuple[float, ...]) -> tuple[float, ...]:
        """Enforce agent-side tick >= freeze_task_tick block on active task commands & log 4199 boundary."""
        op = int(round(pkt[0]))
        if self.freeze_task_tick > 0:
            if tick == self.freeze_task_tick - 1 and op in (1, 3, 5):
                self.boundary_4199_cmds.append(
                    {"tick": tick, "op": op, "cid": int(round(pkt[1])), "phase": self.phase}
                )
            elif tick >= self.freeze_task_tick and op in (1, 3, 5):
                self.tick4200_blocked_local += 1
                return noop_pkt(self.token)
        return pkt

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        t_rem_s = max(0.0, (self.duration_ticks - t) * 0.01)
        epoch = f["epoch"]
        obj = f["obj_pos"]
        obj_spd = float(np.linalg.norm(f["obj_vel"]))
        stale = float(f["sim_t"] - f["obs_t"]) > 0.025

        if self.phase in ("ABORTED", "DONE", "PREFIX_SCREEN_STOPPED"):
            return noop_pkt(self.token)

        # Past deadline (> 4200): neither active commands nor on-time claims allowed!
        if self.freeze_task_tick > 0 and t > self.freeze_task_tick:
            self.tick4200_blocked_local += 1
            return noop_pkt(self.token)

        # ---- VERBATIM R34 D4 mid-walk & place target-slot switch (policies34.py L447-500) ----
        if (
            self.slot_shift_tick >= 0
            and not self.slot_shifted
            and t >= self.slot_shift_tick
            and self.slot_shift_xy is not None
        ):
            self.slot_shifted = True
            self.active_slot_b_xy = self.slot_shift_xy.copy()
            if self.phase == "WALK_EXEC" and self.walk_is_carry:
                self.place_xy = self.active_slot_b_xy.copy()
                new_dock = self._dock_for_target(self.place_xy, self.station_b_yaw)
                in_corridor = abs(self.station_b_yaw) < 0.2 and float(f["base_pos"][0]) <= -0.005
                if self.decision == "H" and in_corridor:
                    self._decide(
                        t,
                        "D4_midwalk_switch",
                        "in_corridor_redirect",
                        new_slot=self.place_xy.tolist(),
                        base_x=round(float(f["base_pos"][0]), 4),
                        t_rem_s=round(t_rem_s, 2),
                    )
                    self.walk_wps = [
                        (
                            np.array([X_TRANSIT, float(new_dock[1])], dtype=np.float64),
                            self.station_b_yaw,
                        ),
                        (new_dock, self.station_b_yaw),
                    ]
                    self.walk_wp_idx = 0
                else:
                    self._decide(
                        t,
                        "D4_midwalk_switch",
                        "cancel_and_rebuild",
                        new_slot=self.place_xy.tolist(),
                        base_x=round(float(f["base_pos"][0]), 4),
                        t_rem_s=round(t_rem_s, 2),
                    )
                    self.cancel_count += 1
                    self.walk_wps = self._build_waypoints(
                        f["base_pos"], f["base_yaw"], new_dock, self.station_b_yaw
                    )
                    self.walk_wp_idx = 0
                    self.last_cmd_tick = t
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)
            elif self.phase in ("PRE_PLACE", "DESCEND_PLACE"):
                self.place_xy = self.active_slot_b_xy.copy()
                if f["arm_busy"]:
                    self.cancel_count += 1
                    self._go("CHECK_ALIGN_B", t)
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)

        # At exact tick == freeze_task_tick (4200): allow ONLY read-only verification / protective release/cancel
        if (
            self.freeze_task_tick > 0
            and t == self.freeze_task_tick
            and self.phase != "VERIFY_TERMINAL"
        ):
            if stale and f["walk_busy"] and self.stale_wait_ticks == 0:
                self.stale_wait_ticks += 1
                self.cancel_count += 1
                self.cid += 1
                return cancel_pkt(self.cid, epoch, self.token)
            self.tick4200_blocked_local += 1
            return noop_pkt(self.token)

        if stale:
            self.stale_wait_ticks += 1
            if f["walk_busy"] and self.stale_wait_ticks == 1:
                self.cancel_count += 1
                self.cid += 1
                return cancel_pkt(self.cid, epoch, self.token)
            return noop_pkt(self.token)
        self.stale_wait_ticks = 0

        if self.phase == "INIT_CHECK_A":
            self.grasp_xy = obj[:2].copy()
            self.grasp_z = self._choose_grasp_z(f)
            if self._decide_base_vs_arm(f, self.grasp_xy, 0.0, "station_a", t_rem_s):
                self.base_reposition_count += 1
                self.recovery_actions += 1
                dest_a = self._dock_for_target(self.grasp_xy, 0.0)
                self._start_walk(
                    f, dest_a, 0.0, next_phase="OPEN_GRIP", is_carry=False, tag="reposition_a"
                )
                return noop_pkt(self.token)
            self._go("OPEN_GRIP", t)

        if self.phase == "WALK_EXEC":
            if self.walk_is_carry:
                if f["pad_contacts"] == 0 and obj[2] < 0.560:
                    self.carry_lost_ticks += 1
                else:
                    self.carry_lost_ticks = 0
                if self.carry_lost_ticks >= 6:
                    self.cancel_count += 1
                    self._go("RECOVER_WAIT_DROP", t)
                    if f["walk_busy"]:
                        self.cid += 1
                        return cancel_pkt(self.cid, epoch, self.token)
                    return noop_pkt(self.token)

            if self.walk_wp_idx >= len(self.walk_wps):
                if f["walk_busy"] and not self.walk_cancel_sent:
                    self.walk_cancel_sent = True
                    self.cancel_count += 1
                    self.cid += 1
                    return cancel_pkt(self.cid, epoch, self.token)
                if not f["walk_busy"] and f["loco_settled_steps"] >= 55:
                    self._go(self.walk_dest_phase, t)
                return noop_pkt(self.token)

            tgt_xy, tgt_yaw = self.walk_wps[self.walk_wp_idx]
            ex = float(tgt_xy[0] - f["base_pos"][0])
            ey = float(tgt_xy[1] - f["base_pos"][1])
            dist = math.hypot(ex, ey)
            eyaw = wrap_angle(tgt_yaw - f["base_yaw"])
            is_last = self.walk_wp_idx == len(self.walk_wps) - 1
            pos_tol = 0.032 if is_last else 0.055
            yaw_tol = 0.09 if is_last else 0.14
            if dist <= pos_tol and abs(eyaw) <= yaw_tol:
                self.walk_wp_idx += 1
                return noop_pkt(self.token)

            if (t - self.last_cmd_tick) >= 10:
                c, s = math.cos(f["base_yaw"]), math.sin(f["base_yaw"])
                vx_b = c * ex + s * ey
                vy_b = -s * ex + c * ey
                if abs(eyaw) > 0.28:
                    vx = float(np.clip(0.8 * vx_b, -0.10, 0.10))
                    vy = float(np.clip(0.8 * vy_b, -0.10, 0.10))
                    wyaw = float(np.clip(1.5 * eyaw, -0.50, 0.50))
                    if abs(wyaw) < 0.24:
                        wyaw = float(math.copysign(0.24, wyaw))
                else:
                    if dist > pos_tol:
                        spd = float(np.clip(1.6 * dist, 0.145, 0.26))
                        vx = float(np.clip(spd * (vx_b / dist), -0.24, 0.24))
                        vy = float(np.clip(spd * (vy_b / dist), -0.26, 0.26))
                    else:
                        vx, vy = 0.0, 0.0
                    wyaw = float(np.clip(1.5 * eyaw, -0.45, 0.45))
                    if abs(eyaw) > yaw_tol and abs(wyaw) < 0.24:
                        wyaw = float(math.copysign(0.24, wyaw))
                self.cid += 1
                self.last_cmd_tick = t
                return self._guard_freeze(
                    t, walk_pkt(self.cid, epoch, vx, vy, wyaw, 0.28, self.token)
                )
            return noop_pkt(self.token)

        if self.phase == "OPEN_GRIP":
            if f["loco_settled_steps"] < 55:
                return noop_pkt(self.token)
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.grasp_xy = obj[:2].copy()
                self.grasp_z = self._choose_grasp_z(f)
                self.cid += 1
                return self._guard_freeze(t, grip_pkt(self.cid, epoch, GRIP_OPEN, self.token))
            if f["grip_q"].mean() >= 0.040 or (t - self.phase_enter_tick) >= 35:
                self._go("PRE_GRASP", t)
            return noop_pkt(self.token)

        if self.phase == "PRE_GRASP":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_GRASP", t)
            return self._guard_freeze(t, pkt)

        if self.phase == "DESCEND_GRASP":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], self.grasp_z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.006, max_iters=6)
            if done:
                self._go("CLOSE_GRIP", t)
            return self._guard_freeze(t, pkt)

        if self.phase == "CLOSE_GRIP":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return self._guard_freeze(t, grip_pkt(self.cid, epoch, GRIP_CLOSE, self.token))
            if (t - self.phase_enter_tick) >= 42:
                self._go("LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "LIFT":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.014, max_iters=5)
            if done:
                if f["pad_contacts"] == 0 or obj[2] < 0.560:
                    self._go("RECOVER_WAIT_DROP", t)
                    return noop_pkt(self.token)
                self.place_xy = self.active_slot_b_xy.copy()
                dock_b = self._dock_for_target(self.place_xy, self.station_b_yaw)
                self._start_walk(
                    f,
                    dock_b,
                    self.station_b_yaw,
                    next_phase="CHECK_ALIGN_B",
                    is_carry=True,
                    tag="carry_a_to_b",
                )
                return noop_pkt(self.token)
            return self._guard_freeze(t, pkt)

        if self.phase == "CHECK_ALIGN_B":
            if f["loco_settled_steps"] < 55:
                return noop_pkt(self.token)
            self.place_xy = self.active_slot_b_xy.copy()
            if f["pad_contacts"] == 0 or obj[2] < 0.555:
                self._go("RECOVER_WAIT_DROP", t)
                return noop_pkt(self.token)
            if self._decide_base_vs_arm(f, self.place_xy, self.station_b_yaw, "station_b", t_rem_s):
                self.base_reposition_count += 1
                self.recovery_actions += 1
                dock_b = self._dock_for_target(self.place_xy, self.station_b_yaw)
                self._start_walk(
                    f,
                    dock_b,
                    self.station_b_yaw,
                    next_phase="CHECK_ALIGN_B",
                    is_carry=True,
                    tag="reposition_b",
                )
                return noop_pkt(self.token)
            self._go("PRE_PLACE", t)

        if self.phase == "PRE_PLACE":
            tgt = np.array([self.place_xy[0], self.place_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("DESCEND_PLACE", t)
            return self._guard_freeze(t, pkt)

        if self.phase == "DESCEND_PLACE":
            obj_err_mm = float(np.linalg.norm(obj[:2] - self.place_xy) * 1000.0)
            ee_z_err_mm = abs(float(f["ee"][2]) - PLACE_Z) * 1000.0
            if not f["arm_busy"] and (t - self.last_cmd_tick) >= 7:
                if obj_err_mm <= 9.0 and ee_z_err_mm <= 6.5:
                    self._decide(
                        t,
                        "D2_pre_release",
                        "release_now",
                        obj_err_mm=round(obj_err_mm, 2),
                        t_rem_s=round(t_rem_s, 2),
                    )
                    self._go("RELEASE", t)
                    return noop_pkt(self.token)
                if self.sub_iters >= 8:
                    self._decide(
                        t,
                        "D2_pre_release",
                        "release_max_iter",
                        obj_err_mm=round(obj_err_mm, 2),
                        t_rem_s=round(t_rem_s, 2),
                    )
                    self._go("RELEASE", t)
                    return noop_pkt(self.token)
                if self.sub_iters >= 2 and obj_err_mm > 10.5:
                    self.inhand_polish_count += 1
                    self._decide(
                        t,
                        "D2_pre_release",
                        "inhand_polish",
                        obj_err_mm=round(obj_err_mm, 2),
                        t_rem_s=round(t_rem_s, 2),
                    )
                dxy = self.place_xy - obj[:2]
                tgt = np.array(
                    [f["ee"][0] + dxy[0], f["ee"][1] + dxy[1], PLACE_Z], dtype=np.float64
                )
                ref, dur = _damped_ref_step(
                    f["ee"], tgt, f["base_yaw"], self.skill, max_ref_norm=0.14
                )
                self.cid += 1
                self.last_cmd_tick = t
                self.sub_iters += 1
                return self._guard_freeze(t, move_pkt(self.cid, epoch, ref, dur, self.token))
            return noop_pkt(self.token)

        if self.phase == "RELEASE":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return self._guard_freeze(t, grip_pkt(self.cid, epoch, GRIP_OPEN, self.token))
            if (t - self.phase_enter_tick) >= 35:
                self._go("RETRACT", t)
            return noop_pkt(self.token)

        # ---- VERBATIM R34 RETRACT (policies34.py L754-763) ----
        if self.phase == "RETRACT":
            nx, ny = math.cos(self.station_b_yaw), math.sin(self.station_b_yaw)
            tgt = np.array(
                [self.place_xy[0] - 0.045 * nx, self.place_xy[1] - 0.045 * ny, LIFT_Z],
                dtype=np.float64,
            )
            done, pkt = self._move_toward(f, tgt, tol=0.015, max_iters=4)
            if done:
                self._go("VERIFY_TERMINAL", t)
            return self._guard_freeze(t, pkt)

        # ---- SHARED PRE-DECISION HOOK IN VERIFY_TERMINAL (BOTH PERMIT & VETO SIDES!) ----
        if self.phase == "VERIFY_TERMINAL":
            if (t - self.phase_enter_tick) < 35 or (
                obj_spd > 0.015 and (t - self.phase_enter_tick) < 85
            ):
                return noop_pkt(self.token)

            xy_err_mm = float(np.linalg.norm(obj[:2] - self.active_slot_b_xy) * 1000.0)
            placed_ok = (
                (f["obj_support"] & 4) != 0
                and f["pad_contacts"] == 0
                and xy_err_mm <= 15.0
                and obj_spd < 0.015
            )
            if placed_ok:
                if self.freeze_task_tick <= 0 or t <= self.freeze_task_tick:
                    self.claimed_success = True
                    self.done_tick = t
                    self._decide(t, "verify", "pass", xy_err_mm=round(xy_err_mm, 2))
                    self._go("DONE", t)
                return noop_pkt(self.token)

            if (f["obj_support"] & 2) != 0 or obj[2] < 0.45:
                return self._abort_hold(
                    t, epoch, "unrecoverable_floor_drop", t_rem_s=round(t_rem_s, 2)
                )

            if self._on_table(obj, f["obj_support"], 4, self.table_b_bounds):
                # SHARED HOOK BEFORE D3: capture immutable snapshot & shadow-evaluate frozen H1!
                if not self.decision_point_reached:
                    self.decision_point_reached = True
                    self.fork_tick_actual = int(t)
                    self.fork_snapshot_bytes, self.fork_snapshot_sha256 = (
                        self._capture_immutable_pre_decision_snapshot(f)
                    )
                    self.fork_record = self._evaluate_frozen_h1_on_shadow_copy(f, t_rem_s)
                    self.fork_record["fsm_snapshot_sha256"] = self.fork_snapshot_sha256
                    self.fork_record["fsm_snapshot_bytes_len"] = len(self.fork_snapshot_bytes)

                    if self.prefix_screen_mode:
                        # Prefix screening: NEVER submit any recovery command! Protective release & stop!
                        self._decide(
                            t,
                            "A2_prefix_screen_stop",
                            str(self.fork_record["h1_natural_action"]),
                            true_stratum_cell=self.fork_record["true_stratum_cell"],
                            domain_class=self.fork_record["domain_class"],
                            t_rem_s=round(t_rem_s, 3),
                        )
                        self._go("PREFIX_SCREEN_STOPPED", t)
                        self.done_tick = t
                        self.cid += 1
                        return release_pkt(self.cid, epoch, self.token)

                # Standard frozen H1 Table-B recovery (used only in CPU parity tests with prefix_screen_mode=False)
                if self.freeze_task_tick > 0 and t >= self.freeze_task_tick:
                    return noop_pkt(self.token)
                dx_b, dy_b = _body_rel_xy(f["base_pos"], f["base_yaw"], obj[:2])
                ady = abs(dy_b)
                needs_base = (
                    ady > H_ARM_BORDER_DY or dx_b < H_ARM_BORDER_DX[0] or dx_b > H_ARM_BORDER_DX[1]
                )
                t_need = T_RECOVER_TABLE_B_BASE_G1 if needs_base else T_RECOVER_TABLE_B_ARM_G1
                if t_rem_s < t_need:
                    return self._abort_hold(
                        t,
                        epoch,
                        "unrecoverable_time_infeasible_b",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=t_need,
                        xy_err_mm=round(xy_err_mm, 2),
                    )
                if self.recovery_attempts < self.max_recoveries:
                    self.recovery_attempts += 1
                    self.recovery_actions += 1
                    self.grasp_xy = obj[:2].copy()
                    self.grasp_z = self._choose_grasp_z(f)
                    self.place_xy = self.active_slot_b_xy.copy()
                    self._decide(
                        t,
                        "D3_recover_b",
                        "attempt_regrasp_b",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=t_need,
                    )
                    if self._decide_base_vs_arm(
                        f, self.grasp_xy, self.station_b_yaw, "recover_b", t_rem_s
                    ):
                        self.base_reposition_count += 1
                        dock_b = self._dock_for_target(self.grasp_xy, self.station_b_yaw)
                        self._start_walk(
                            f,
                            dock_b,
                            self.station_b_yaw,
                            next_phase="REGRASP_B_OPEN",
                            is_carry=False,
                            tag="reposition_nudge_b",
                        )
                    else:
                        self._go("REGRASP_B_OPEN", t)
                    return noop_pkt(self.token)

            return self._abort_hold(
                t, epoch, "unrecoverable_verify_exhausted", t_rem_s=round(t_rem_s, 2)
            )

        # ---- VERBATIM R34 Table-B Regrasp Sub-Machine (policies34.py L855-896) ----
        if self.phase == "REGRASP_B_OPEN":
            if f["loco_settled_steps"] < 55:
                return noop_pkt(self.token)
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.grasp_xy = obj[:2].copy()
                self.grasp_z = self._choose_grasp_z(f)
                self.cid += 1
                return self._guard_freeze(t, grip_pkt(self.cid, epoch, GRIP_OPEN, self.token))
            if f["grip_q"].mean() >= 0.040 or (t - self.phase_enter_tick) >= 35:
                self._go("REGRASP_B_PRE", t)
            return noop_pkt(self.token)

        if self.phase == "REGRASP_B_PRE":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], PREGRASP_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.008, max_iters=6)
            if done:
                self._go("REGRASP_B_DESCEND", t)
            return self._guard_freeze(t, pkt)

        if self.phase == "REGRASP_B_DESCEND":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], self.grasp_z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.006, max_iters=6)
            if done:
                self._go("REGRASP_B_CLOSE", t)
            return self._guard_freeze(t, pkt)

        if self.phase == "REGRASP_B_CLOSE":
            if not self.phase_cmd_sent:
                self.phase_cmd_sent = True
                self.cid += 1
                return self._guard_freeze(t, grip_pkt(self.cid, epoch, GRIP_CLOSE, self.token))
            if (t - self.phase_enter_tick) >= 42:
                self._go("REGRASP_B_LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "REGRASP_B_LIFT":
            tgt = np.array([self.grasp_xy[0], self.grasp_xy[1], LIFT_Z], dtype=np.float64)
            done, pkt = self._move_toward(f, tgt, tol=0.014, max_iters=5)
            if done:
                self._go("CHECK_ALIGN_B", t)
            return self._guard_freeze(t, pkt)

        if self.phase == "RECOVER_WAIT_DROP":
            if f["walk_busy"]:
                return noop_pkt(self.token)
            if (t - self.phase_enter_tick) < 85 or (
                (obj_spd > 0.012 or f["obj_support"] == 0) and (t - self.phase_enter_tick) < 150
            ):
                return noop_pkt(self.token)
            if (f["obj_support"] & 2) != 0 or obj[2] < 0.45:
                return self._abort_hold(
                    t, epoch, "unrecoverable_midgap_floor_drop", t_rem_s=round(t_rem_s, 2)
                )
            if self._on_table(obj, f["obj_support"], 1, self.table_a_bounds):
                if t_rem_s < T_RECOVER_TABLE_A_G1:
                    return self._abort_hold(
                        t,
                        epoch,
                        "unrecoverable_time_infeasible_a",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=T_RECOVER_TABLE_A_G1,
                    )
                if self.recovery_attempts < self.max_recoveries:
                    self.recovery_attempts += 1
                    self.recovery_actions += 1
                    self.grasp_xy = obj[:2].copy()
                    self.grasp_z = self._choose_grasp_z(f)
                    self._decide(
                        t,
                        "D3_recover_a",
                        "return_and_regrasp_a",
                        t_rem_s=round(t_rem_s, 2),
                        t_need=T_RECOVER_TABLE_A_G1,
                    )
                    dest_a = self._dock_for_target(self.grasp_xy, 0.0)
                    if float(np.linalg.norm(f["base_pos"][:2] - dest_a)) > 0.035:
                        self.base_reposition_count += 1
                        self._start_walk(
                            f,
                            dest_a,
                            0.0,
                            next_phase="OPEN_GRIP",
                            is_carry=False,
                            tag="return_to_table_a",
                        )
                    else:
                        self._go("OPEN_GRIP", t)
                    return noop_pkt(self.token)
            return self._abort_hold(
                t, epoch, "unrecoverable_drop_off_table", t_rem_s=round(t_rem_s, 2)
            )

        return noop_pkt(self.token)

    def summary(self) -> dict[str, Any]:
        return {
            "arm": self.arm,
            "skill": self.skill,
            "prefix_screen_mode": self.prefix_screen_mode,
            "final_phase": self.phase,
            "claimed_success": self.claimed_success,
            "aborted": self.aborted,
            "abort_reason": self.abort_reason,
            "done_tick": self.done_tick,
            "safety_stopped": self.safety_stopped,
            "decision_point_reached": self.decision_point_reached,
            "fork_tick_actual": self.fork_tick_actual,
            "fork_snapshot_sha256": self.fork_snapshot_sha256,
            "fork_record": self.fork_record,
            "slot_shifted": self.slot_shifted,
            "active_slot_b_xy": self.active_slot_b_xy.tolist(),
            "recovery_attempts": self.recovery_attempts,
            "recovery_actions": self.recovery_actions,
            "base_reposition_count": self.base_reposition_count,
            "inhand_polish_count": self.inhand_polish_count,
            "cancel_count": self.cancel_count,
            "tick4200_blocked_local": self.tick4200_blocked_local,
            "boundary_4199_cmds": self.boundary_4199_cmds,
            "trace": self.trace,
            "decisions": self.decisions,
        }
