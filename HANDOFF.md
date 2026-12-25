# RUA for Loco-Manipulation — Research Handoff (`HANDOFF.md`)

**Last Updated**: 2026-12-25 (SYS0-R32 Sealed Locally)
**Active Worktree**: `/home/leon/projects/rua-sys0-r32-harness`
**Active Branch**: `research/sys0-r32-harness-science` (branched from sealed R31 commit `2bc203bbe0cd4c9bfd42a45688314642114b73f5`)
**Windows Archive**: `D:\Users\NUS-courses\rua for loco-manipulation\SYS0-R32\`
**Hardware Scope**: Hardware-free MuJoCo 3.2.7 simulation ONLY (100% frozen Go2-X5 controller; zero hardware or native I14 claims).

---

## 1. Current State & Sealed Milestones

| Milestone | Branch / Location | Commit / Archive | Key Scientific Result |
|---|---|---|---|
| **R18** | `research/sys0-r18-xr-skill-handoffs` | `82427b22` | Early XR-Harness skill handoff integration |
| **R28** | `research/sys0-r28-static-owner` | `4fe6c29e` | Static-owner / installed ROS reference manager foundation |
| **R30** | `research/sys0-r30-stop-reach` | `6c6261a0` | Stop-reach / safety boundary baseline |
| **R31** | `research/sys0-r31-science-first` | `2bc203bb` | Local replica `K` vs `T` vs `R` (`R==T` 6/6 on undisturbed drift); installed ROS manager `0/10` on Stage-2 reverse |
| **R32 (CURRENT)** | `research/sys0-r32-harness-science` | Sealed locally (`SYS0-R32/`) | **Study I (Installed ROS `P×S`)**: `0/4 → 3/4` clean (`3/3` completed, `<=0.35 mm`, unchanged `10.00 mm` ball). **Study II (Direct vs Real XR-Harness)**: `6/6` passed, `0.000000 mm` bit-exact over `23,190` steps, `P50=11.49 ms`. **Study III (Go2-X5 Closed-Loop + Tabletop Pick-Place, `N=486`)**: S1 `H_full 21/25 (84%)` vs `K 7/25 (28%, +56pp, Holm p=0.00049)` & `T/V/F 5/25 (20%)`; S2 `H_full 20/20 (100%)` vs `T 11/20 (55%, +45pp, Holm p=0.0195)` & `K/V/F 9/20 (45%)`; `0` False Successes (`F` had 36); `0` S2 self-collisions (`12` on non-replanning arms). |

All historical worktrees (`rua-sys0-r30-stop`, `rua-sys0-r31-science`), archives (`SYS0-R30`, `SYS0-R31`), and frozen low-level controller (`wbc_mujoco_minimal`, `N1_s29_175632`, `task_floating.info`, `WbcBridgeCore`, `BENCH/go2_x5.xml`) remain untouched and SHA256-verified.

---

## 2. Architecture & Key Files (SYS0-R32)

### Code (`research/r32/` in `/home/leon/projects/rua-sys0-r32-harness`)
- `testbed/{solver32.cpp, plant32.cpp, build32.py}` — Isolated C++ frozen Go2-X5 + OCS2 DDP/MPC + MuJoCo 3.2.7 harness binary (`outputs/SYS0-R32/build/testbed32`, 11 frozen files tracked in `build/sha.json`).
- `make_scenes.py` → `scenes/scene_tabletop.xml` — Preserves all 73 robot geoms, 20 actuators, 72 sensors 1-to-1 from frozen `BENCH/go2_x5.xml`, adding rigid tabletop (`z=0.500 m`) + free-body 60 g cube.
- `run_installed_r32.py` — Study I: 20 solo cold-start runs on exact installed ROS 2 `EETrajectoryManager` (`ros29.py`, unchanged `10.00 mm` ball guard).
- `run_xr_r32.py` — Study II: Direct vs real pinned upstream XR-Harness (`6865484ca`, `/home/leon/.cache/rua-r18-v2/xrenv`) on frozen Go2-X5 `testbed32` (`X1..X6`).
- `common32.py`, `harness_s1.py`, `harness_s2.py`, `evaluator32.py`, `run_confirm32.py` — Study III: 9 matched arms (`F, V, K, T, H_full, H_no_verify, H_no_cancel, H_no_diag, H_no_replan`) across Suite 1 (30 scenarios × 9 = 270 episodes) and Suite 2 (24 scenarios × 9 = 216 episodes).
- `verify_r32_independent.py` — Zero-dependency Python stdlib verifier across Studies I, II, and III (passed `6,297,138` 2 ms physics steps + `429` bit-exact pre-origin prefix pairs + `23,190` bit-exact XR steps).
- `stats_verify32.py`, `render_keyframes32.py`, `visualize32.py`, `finalize_r32.py` — Holm-Bonferroni stats, EGL 3D filmstrips, 6 vector SVGs, `Report.html`, interactive `Review.html`, `SHA256SUMS`.

### Reports & Exports (Windows `D:\Users\NUS-courses\rua for loco-manipulation\SYS0-R32\` & WSL `reports/`)
- `PROJECT_AUDIT.md`, `XR_INTEGRATION.md`, `PROTOCOL32.md`, `REPRODUCE.md`, `SYS0_R32.md`
- `Report.html`, `Review.html`, `Ledger.csv`, `results.json`, `installed_results.json`, `xr_results.json`, `matrix32.json`, `frozen_sha.json`, `SHA256SUMS`
- `figures/fig0..fig5.svg`, `figures/filmstrip_c2_slip_1_{H_full,K}.png`

---

## 3. Critical Technical Discoveries Future Agents Must Know

1. **Installed ROS Manager Solo Discipline**: Real-time ROS 2 (`ros29.py`) MUST run strictly solo (zero competing CPU workers; serialized via `/home/leon/.cache/rua-go2.lock`). Concurrent OCS2 processes cause 20–25 ms command-age spikes and dropped MPC policies.
2. **Asymmetric Lag-Relief Stiffness of Frozen Go2-X5 OCS2**: Pulling the EE reference inward to relieve static standing lag (`step_x < 0, step_y > 0`) exhibits `J_x ≈ 0.425` (2.4× stiffer than `+X` lag gain `0.178`) and `J_y ≈ 0.344` (1.4× stiffer). Combined with sub-1.5° pitch/yaw headroom reservation (`dp=-0.020, dy=-0.008 rad`), `|old_1 - xyz_1|` shrinks from `~9.1 mm` to `~6.4 mm`, unlocking clean `<= 0.50 mm` Stage-2 reverse strictly inside the unchanged `10.00 mm` ball guard.
3. **Upstream XR-Harness Lifecycle Requirement**: `rap-runtime/src/rap/runtime.py:380-388` forces `_stop_backend` whenever `release_on_completion=True`. Any multi-stage RUA session adapter MUST declare `release_on_completion=False` and encode 64-bit integer IDs/epochs/tokens as JSON strings + SHA256 digest inside Protobuf `Struct`.
4. **MuJoCo Headless Rendering in WSL**: Always use `MUJOCO_GL=egl` (`osmesa` lacks `OSMesaCreateContextExt`). Always `set +u; source /home/leon/projects/wbc_mujoco_minimal/env.sh` before running `testbed32` so Pinocchio resolves `package://` URDF meshes.
5. **Pre-Origin Cold-Init Guard**: Running >2–3 simultaneous cold OCS2 initializations can rarely exceed the 100 ms single-solve guard before `origin` (`3/486` in R32 confirmation). Stagger worker starts and keep any pre-origin stop transparently in the full denominator.

---

## 4. Recommended Next Research Directions (R33+)

1. **Multi-Object / Long-Horizon Chained Loco-Manipulation with Active Quadruped Base Walking**: R32 held the quadruped standing in place while manipulating on a tabletop (`testbed32`). Next, enable commanded locomotion (`base_vel` / waypoint walking between two workstations) under the same frozen RL + OCS2 controller to test Execution Harness handoff across **walk → stop → stabilize → grasp → walk → place** with real locomotion-induced base drift and slips.
2. **Real-Time Asynchronous XR Hosting Under Wall-Clock Load**: R32 Study II proved bit-exact semantic equivalence (`0.000000 mm`) on tick-synchronous `testbed32` and measured `P50 = 11.49 ms` / `P95 = 19.58 ms` real gRPC overhead. Next, test real-time wall-clock async hosting (`ros29.py` + `XR-Harness` live) to quantify whether 12–38 ms gRPC latency degrades `fresh_enough` (`< 30 ms`) admission or closed-loop recovery deadlines.
3. **Unifying `src/rua/harness/runtime.py` with `research/r32` Physical Adapters**: Bridge the proven `Suite1Controller` / `Suite2Controller` state-machine primitives (verification gates, epoch-fenced cancellation, freshness/reachability diagnosis, closed-loop re-grounding) back into `src/rua/harness/runtime.py` as first-class reusable runtime policies tested directly against `testbed32`.
4. **Multi-Seed Study I Scaling + Dynamic Perturbations on Installed ROS Manager**: Expand Study I beyond 4 prefixes (e.g., 12–20 prefixes) and test dynamic target reveal / perturbation on the installed ROS manager to measure `R` vs `T` separation outside the undisturbed standing-drift regime.
