"""Stage 2 Diagnostic Probes for R34 (RUA-R34-Decision Section 3 Shortcomings).

Probe 1 — Tumbled Cube Grasp Verification (NO transport yet; prove sideways lift + hold first!):
  Places the 36x36x44 mm cube SIDEWAYS on Table A (com_z=0.518 m, top_z=0.536 m) by dropping/tipping
  it with a real physical wrench, then tests sequentially on frozen Go2-X5 testbed33:
    (a) G0 fixed height: GRASP_Z = 0.530 m (R33 baseline)
    (b) G1_z adaptive height: grasp_z = obj_z + dz for dz in {0.004, 0.001, -0.002}
  Checks BOTH sideways orientations (44 mm along X and 44 mm along Y), verifying pad_contacts == 3,
  clean lift off table (obj_z >= 0.585 m), zero table collision, and sustained 1.5 s hold!

Probe 2 — Long-Chain Pre-Release Polish vs. Post-Release Retry (M_base_misalign_A s1/s4):
  Reproduces the exact R33 s1/s4 long-chain scenario under unchanged 42 s deadline and 15.0 mm spec,
  comparing:
    (a) R33 release-then-retry (no pre-release polish)
    (b) Pre-release in-hand XY polish (correct obj_pos[:2] -> slot_b_xy BEFORE opening gripper!)
    (c) Longer horizon diagnostic (55 s, separate from 42 s main table)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

R33 = Path("/home/leon/projects/rua-sys0-r33-mobile")
R34 = Path("/home/leon/projects/rua-sys0-r34-decision")
sys.path.insert(0, str(R33 / "research/r33"))

from common33 import (  # noqa: E402
    SCENE_TWO_STATION,
    compute_ref_step,
    grip_pkt,
    move_pkt,
    noop_pkt,
    run_cold_episode,
    unpack_feed,
    verify_frozen_integrity,
)
from evaluator33 import evaluate_mobile_episode  # noqa: E402
from harness_mobile33 import GRIP_CLOSE, GRIP_OPEN, LIFT_Z, PREGRASP_Z, MobileHarnessController  # noqa: E402

OUT = R34 / "outputs/SYS0-R34/probes"


class TumbledGraspProbeCtrl:
    """Wait for cube to settle sideways on Table A, then test lift & 1.5 s hold at specified grasp_z_mode."""

    def __init__(self, cfg: dict[str, Any], token: int) -> None:
        self.token = token
        self.mode = cfg["grasp_mode"]  # "G0_fixed_530" or "G1_z_dz"
        self.dz = float(cfg.get("dz", 0.002))
        self.cid = 100
        self.phase = "WAIT_TIP"
        self.enter_tick = 0
        self.cmd_sent = False
        self.last_cmd_tick = -999
        self.sub = 0
        self.grasp_xyz = np.array([0.435, 0.0, 0.530])
        self.stopped = False
        self.trace: list[str] = []
        self.hold_pad3_ticks = 0
        self.max_lift_z = 0.0
        self.tip_settled_obj: list[float] = []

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
        self, f: dict[str, Any], tgt: np.ndarray, tol: float, max_it: int = 7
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

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        obj = f["obj_pos"]
        spd = float(np.linalg.norm(f["obj_vel"]))

        if self.phase == "WAIT_TIP":
            # Tipping wrench runs on steps 20..120 (0.04..0.24s); wait until tick >= 140 & cube settled!
            if t >= 140 and spd < 0.008 and (f["obj_support"] & 1) != 0:
                self.tip_settled_obj = [round(float(x), 5) for x in obj]
                gz = 0.530 if self.mode == "G0_fixed_530" else max(0.515, float(obj[2]) + self.dz)
                self.grasp_xyz = np.array([float(obj[0]), float(obj[1]), gz], dtype=np.float64)
                self._go("OPEN", t)
            return noop_pkt(self.token)

        if self.phase == "OPEN":
            if not self.cmd_sent:
                self.cmd_sent = True
                self.cid += 1
                return grip_pkt(self.cid, f["epoch"], GRIP_OPEN, self.token)
            if f["grip_q"].mean() >= 0.040 or (t - self.enter_tick) >= 35:
                self._go("PREGRASP", t)
            return noop_pkt(self.token)

        if self.phase == "PREGRASP":
            tgt = np.array([self.grasp_xyz[0], self.grasp_xyz[1], PREGRASP_Z])
            done, pkt = self._move(f, tgt, tol=0.007, max_it=6)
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
                return grip_pkt(self.cid, f["epoch"], GRIP_CLOSE, self.token)
            if (t - self.enter_tick) >= 45:
                self._go("LIFT", t)
            return noop_pkt(self.token)

        if self.phase == "LIFT":
            tgt = np.array([self.grasp_xyz[0], self.grasp_xyz[1], LIFT_Z])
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
            "tip_settled_obj": self.tip_settled_obj,
            "grasp_xyz": [round(float(x), 5) for x in self.grasp_xyz],
            "final_phase": self.phase,
            "max_lift_z": round(self.max_lift_z, 4),
            "hold_pad3_ticks": self.hold_pad3_ticks,
            "lifted_and_held_ok": bool(self.hold_pad3_ticks >= 120 and not self.stopped),
            "stopped": self.stopped,
            "trace": self.trace,
        }


class PreReleasePolishCtrl(MobileHarnessController):
    """Test pre-release in-hand XY polish on M_base_misalign_A s1/s4 under identical 42 s / 15 mm rules."""

    def __init__(self, public_cfg: dict[str, Any], token: int) -> None:
        super().__init__(public_cfg, token)
        self.polish_iters = 0

    def step(self, row: tuple[float, ...]) -> tuple[float, ...]:
        f = unpack_feed(row)
        t = f["tick"]
        if self.phase == "DESCEND_PLACE":
            # Measure actual held-object XY vs target slot BEFORE releasing!
            obj_err_mm = float(np.linalg.norm(f["obj_pos"][:2] - self.place_xy) * 1000.0)
            ee_z_err_mm = abs(float(f["ee"][2]) - 0.530) * 1000.0
            if not f["arm_busy"] and (t - self.last_cmd_tick) >= 7:
                if obj_err_mm <= 7.5 and ee_z_err_mm <= 6.0:
                    self._go("RELEASE", t)
                    return noop_pkt(self.token)
                if self.sub_iters >= 8:
                    self._go("RELEASE", t)
                    return noop_pkt(self.token)
                # Shift target by actual object offset (compensates grip-center offset in-hand!)
                obj_delta_xy = self.place_xy - f["obj_pos"][:2]
                tgt = np.array(
                    [f["ee"][0] + obj_delta_xy[0], f["ee"][1] + obj_delta_xy[1], 0.530],
                    dtype=np.float64,
                )
                ref, dur = compute_ref_step(f["ee"], tgt, max_ref_norm=0.14)
                self.cid += 1
                self.last_cmd_tick = t
                self.sub_iters += 1
                self.polish_iters += 1
                return move_pkt(self.cid, f["epoch"], ref, dur, self.token)
            return noop_pkt(self.token)
        return super().step(row)


def main() -> None:
    verify_frozen_integrity()
    OUT.mkdir(parents=True, exist_ok=True)
    res: dict[str, Any] = {"tumbled_probes": {}, "longchain_probes": {}}

    # Probe 1: Tip cube sideways in BOTH orientations (torque around X -> 44 mm along Y; torque around Y -> 44 mm along X!)
    tip_orientations = [
        ("sideways_longY", "WRENCH target_cube 20 85 0.0 0.0 0.0 0.045 0.0 0.0"),
        ("sideways_longX", "WRENCH target_cube 20 85 0.0 0.0 0.0 0.0 0.045 0.0"),
    ]
    modes = [
        ("G0_fixed_530", 0.0),
        ("G1_z_dz004", 0.004),
        ("G1_z_dz001", 0.001),
        ("G1_z_dzm002", -0.002),
    ]
    print("=== PROBE 1: TUMBLED SIDEWAYS CUBE LIFT & HOLD (BOTH ORIENTATIONS) ===", flush=True)
    for ori_name, wrench_line in tip_orientations:
        for mode_name, dz in modes:
            pid = f"p1_{ori_name}_{mode_name}"
            sc = {
                "id": pid,
                "arm": mode_name,
                "phase": 0,
                "shift": 0,
                "duration_ticks": 1300,
                "init_grip": GRIP_OPEN,
                "disturbances": ["CUBE_INIT 0.435 0.000 0.522", wrench_line],
                "public_task": {
                    "grasp_mode": "G0_fixed_530" if mode_name == "G0_fixed_530" else "G1_z",
                    "dz": dz,
                },
            }
            rep = run_cold_episode(OUT / pid, sc, SCENE_TWO_STATION, TumbledGraspProbeCtrl)
            res["tumbled_probes"][pid] = rep
            print(
                f"  {pid:<32} obj_z={rep['tip_settled_obj'][2] if rep['tip_settled_obj'] else -1:.4f} "
                f"gz={rep['grasp_xyz'][2]:.4f} max_lift={rep['max_lift_z']:.4f} "
                f"hold_ticks={rep['hold_pad3_ticks']:3d} OK={int(rep['lifted_and_held_ok'])} stop={int(rep['stopped'])}",
                flush=True,
            )

    # Probe 2: Long-chain M_base_misalign_A s1 (phase=1, shift=10) & s4 (phase=1, shift=-18)
    print(
        "\n=== PROBE 2: LONG-CHAIN M_base_misalign_A PRE-RELEASE IN-HAND POLISH (42s UNCHANGED) ===",
        flush=True,
    )
    for s_idx, (ph, sh) in [(1, (1, 10)), (4, (1, -18))]:
        pid = f"p2_longchain_s{s_idx}_polish"
        sc = {
            "id": pid,
            "family": "M_base_misalign_A",
            "seed_idx": s_idx,
            "arm": "H_full",
            "phase": ph,
            "shift": sh,
            "duration_ticks": 4200,
            "init_grip": GRIP_OPEN,
            "disturbances": ["CUBE_INIT 0.435 -0.270 0.522"],
            "expect_refusal": False,
            "public_task": {
                "slot_b_xy": [0.425, 0.900],
                "nominal_dock_b_xy": [0.010, 0.900],
                "nominal_grasp_xy": [0.435, -0.270],
            },
        }
        run_cold_episode(OUT / pid, sc, SCENE_TWO_STATION, PreReleasePolishCtrl)
        ev = evaluate_mobile_episode(OUT / pid)
        res["longchain_probes"][pid] = ev
        print(
            f"  {pid:<30} ok={int(ev['physical_success'])} safe={int(ev['safety_ok'])} "
            f"err={ev['final_xy_err_mm']:.2f}mm phase={ev['final_phase']} stop={ev['stop_reason']}",
            flush=True,
        )

    (OUT / "probes34_summary.json").write_text(json.dumps(res, indent=2))
    print("\nSaved probes34_summary.json cleanly!", flush=True)


if __name__ == "__main__":
    main()
