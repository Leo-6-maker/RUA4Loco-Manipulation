# RUA for Loco-Manipulation — Research Handoff (`HANDOFF.md`)

**Last Updated**: 2026-12-26 (SYS0-R33 Completed, Independently Verified, and Sealed Locally)
**Active Worktree**: `/home/leon/projects/rua-sys0-r33-mobile`
**Active Branch**: `research/sys0-r33-mobile-loco-manip` (branched from sealed R32 commit `9b9732ee7e326b70ba643551507c55b5a3cd1125`)
**Windows Archive**: `D:\Users\NUS-courses\rua for loco-manipulation\SYS0-R33\`
**Hardware Scope**: Hardware-free MuJoCo 3.2.7 simulation ONLY (100% frozen Go2-X5 controller; zero hardware or native I14 claims).

---

## 1. Current State & Sealed Milestones

| Milestone | Branch / Location | Commit / Archive | Key Scientific Result |
|---|---|---|---|
| **R18** | `research/sys0-r18-xr-skill-handoffs` | `82427b22` | Early XR-Harness skill handoff integration |
| **R28** | `research/sys0-r28-static-owner` | `4fe6c29e` | Static-owner / installed ROS reference manager foundation |
| **R30** | `research/sys0-r30-stop-reach` | `6c6261a0` | Stop-reach / safety boundary baseline |
| **R31** | `research/sys0-r31-science-first` | `2bc203bb` | Local replica `K/T/R`; installed ROS manager `0/10` on Stage-2 reverse |
| **R32** | `research/sys0-r32-harness-science` | `9b9732ee` (`SYS0-R32/`) | Installed ROS `P×S` (`0/4→3/4`), Direct vs XR-Harness sync (`6/6`, bit-exact, `P50=11.49 ms`), Standing Go2-X5 S1+S2 (`N=486`: S1 `84%` vs `28%`, S2 `100%` vs `55%`, `0` FS, `0` S2 self-collisions). |
| **R33 (CURRENT)** | `research/sys0-r33-mobile-loco-manip` | Sealed locally (`SYS0-R33/`) | **Suite 3 True Mobile Loco-Manipulation (`N=400`, 6,922,128 2 ms steps, 360 bit-exact prefix pairs)**: `H_full 26/35 (74.3%)` rec, `5/5` floor refusal, `0` FS, `0` stops vs `F/V/K/T 11/35 (31.4%, +42.9pp, Holm p=0.00291; overall +50.0pp, Holm p=0.00014; F 27 FS)`; all 5 single-factor ablations strictly lower (`H_no_base_replan 18/35, -22.9pp, 7 stops`; `H_no_replan 19/35`; `H_no_diag 21/35, 0/5 ref`; `H_no_cancel 21/35`; `H_no_verify 22/35, 17 FS`). **Core `src/rua/` Unification**: stdlib-only `Go2X5SocketBackend` + 5 primitives + `726 passed` + live `testbed33` smoke pass. **Async Wall-Clock XR (`ASYNC_REALTIME=1`)**: `15/15` pass across `+0/+15/+40/+80 ms` (`P50 12.1→95.5 ms`, `0` unsafe, `0` FS). **Study I Installed ROS `N=12`**: `P3_joint_R 6/12` vs `P0 0/12` (`p=0.03125`) & `P3_joint_T 1/12` (`p=0.0625`). |

All prior worktrees (`rua-sys0-r30-stop`, `rua-sys0-r31-science`, `rua-sys0-r32-harness`), Windows archives (`SYS0-R30`, `SYS0-R31`, `SYS0-R32`), and frozen controller files (`wbc_mujoco_minimal`, `N1_s29_175632`, `task_floating.info`, `WbcBridgeCore.cpp.o`, `BENCH/go2_x5.xml`) remain untouched and SHA256-verified.

---

## 2. Key Architecture & Files (SYS0-R33)

### Core Unification (`src/rua/` & `tests/`)
- `src/rua/backends/go2x5_socket.py` — Stdlib-only `SOCK_SEQPACKET` adapter implementing `rua.backends.base.Backend` (zero MuJoCo/ROS/WBC/NumPy imports; 48-double feed decode, 12-double command encode, epoch fencing, `cancel()`, `release_hold()`).
- `src/rua/core/types.py`, `src/rua/harness/checks.py`, `src/rua/harness/runtime.py` — Elevated all 5 proven Execution Harness switches (`outcome_verification`, `active_cancel`, `fault_diagnosis`, `arm_replan`, `base_reposition`), freshness gating (`STALE_OBSERVATION`), 4-foot gait-settle gating (`GAIT_UNSETTLED`), unrecoverable floor classification (`UNRECOVERABLE_FAULT`), and whole-body base-vs-arm arbitration (`arbitrate_base_vs_arm`).
- `tests/test_r33_harness_primitives.py` — Unit + loopback socket tests for all 5 primitives and AST import isolation.

### Mobile Research Harness (`research/r33/` in `/home/leon/projects/rua-sys0-r33-mobile`)
- `testbed/{solver33.cpp, plant33.cpp, build33.py}` — Frozen Go2-X5 mobile loco-manipulation plant (`OP_WALK=5`, `flag=3` body-locked world-level carry tracking initialized seamlessly from active OCS2 target `u[22..24]`, dual-state trotting/manipulation safety invariants, `ON_EVENT` relative disturbances, `ASYNC_REALTIME=1` non-blocking wall-clock mode).
- `make_scenes33.py` → `scenes/scene_two_station.xml` — Station A (`y∈[-0.36,+0.22]`), 0.46 m open floor drop gap, Station B (`y∈[+0.68,+1.26]`), 60 g cube, all 73 robot geoms & 20 actuators matched 1-to-1 against frozen `BENCH/go2_x5.xml`.
- `PROTOCOL33.md`, `common33.py`, `harness_mobile33.py`, `evaluator33.py`, `run_confirm33.py` — Locked 8-family × 5-seed × 10-arm = 400-episode confirmation suite.
- `smoke_core_runtime33.py` — Live end-to-end smoke test driving `testbed33` through `src/rua/harness/runtime.py` + `Go2X5SocketBackend`.
- `run_xr_async33.py` — Real-time `ASYNC_REALTIME=1` Direct vs pinned upstream `XR-Harness` (`6865484ca`) latency sweep (`+0/+15/+40/+80 ms`, 15 solo trials).
- `run_installed_n12.py` — Exact installed ROS 2 `EETrajectoryManager` `N=12` solo expansion (36 solo runs, unchanged `10.00 mm` ball guard).
- `verify_r33_independent.py` — Zero-dependency stdlib verifier across Suite 3, XR Async, and Study I `N=12`.
- `render_keyframes33.py`, `visualize33.py` — 4 MuJoCo EGL 3D filmstrips, 4 vector SVGs, `tables_r33.tex`, `Report.html`, interactive `Review.html`.

### Reports & Exports (`D:\Users\NUS-courses\rua for loco-manipulation\SYS0-R33\` & `reports/SYS0_R33.md`)
- `SYS0_R33.md`, `PROTOCOL33.md`, `REPRODUCE.md`, `Report.html`, `Review.html`, `tables_r33.tex`
- `Ledger.csv`, `suite3_summary.json`, `xr_async_summary.json`, `installed_n12_summary.json`, `independent_verification_r33.json`, `core_runtime_smoke.json`, `frozen_sha.json`, `SHA256SUMS`
- `figures/fig1..fig4.svg`, `figures/filmstrip_*.png`

---

## 3. Critical Physical & Engineering Discoveries for Next Agents (R34+)

1. **Frozen RL Gait-Initiation Deadband & Transit Corridor**: `N1_s29_175632` has a standing deadband around `|v| < 0.11 m/s` (require minimum speed `>= 0.145 m/s` when `err_xy > tol`) and drifts `+2.5 cm` in `+X` on lateral trot start. Use a transit corridor at `x_transit = -0.075 m` and dock at `x <= 0.010 m` to stay cleanly clear of table edges (`x = 0.390 m`).
2. **Smooth Carry-Track Initialization**: Always initialize OCS2 `carry_body_offset` from OCS2's active reference `u[22..24]` (not raw `ee` pose), eliminating the 6.3 cm backward snap caused by OCS2 floating-base lag.
3. **3D Tumbled Rigid-Body Boundary (Top Priority for R34!)**: In `M_carry_slip_table`, a 36×36×44 mm rectangular cube that falls onto Table A tips onto its side (`z = 0.5179 m`, 8 mm shorter than upright `0.522 m`). Pure `(x, y)` replanning with fixed `GRASP_Z = 0.530 m` brushes the top edge of the tumbled cube! **R34's clearest high-value scientific next step** is adding **6-DoF object pose/orientation-aware grasp adaptation** (`grasp_z(obj_z, obj_quat)` + yaw-aligned approach) to close this exact real-physics failure mode cleanly.
4. **Operational Discipline**:
   - Always `export PATH="$HOME/.local/bin:$PATH"` and `set +u; source /home/leon/projects/wbc_mujoco_minimal/env.sh; set -u` before running `testbed33` or `xrenv`.
   - Always run installed ROS 2 (`run_installed_n12.py`) and `ASYNC_REALTIME=1` XR latency trials (`run_xr_async33.py`) **strictly SOLO** (zero competing workers).
   - Always use `MUJOCO_GL=egl` for headless 3D rendering (`osmesa` fails).
   - Keep `build33.py` excluded from `build/sha.json` so `ruff format` never invalidates frozen runtime checksums.

---

## 4. Recommended Next Research Directions (R34+)

1. **6-DoF Pose-Adaptive Recovery & Multi-Object Mobile Loco-Manipulation (R34)**: Add object-orientation / height-adaptive grasp planning (`grasp_z`, yaw alignment) to overcome the tumbled-cube failure mode discovered in `M_carry_slip_table`, and scale to multi-object sorting / obstacle avoidance across 3 stations.
2. **LLM/VLM High-Level Planner Plugged Into the Verified Execution Harness**: Compare a frontier planning agent **with vs without** the verified 5-primitive `src/rua/` Execution Harness on open-ended multi-station mobile tasks (strictly zero-controller-modification).
3. **Paper Manuscript Assembly**: `SYS0-R32` + `SYS0-R33` already contain 900+ cold-start frozen Go2-X5 physics episodes, LaTeX tables (`tables_r33.tex`), vector SVGs, 3D MuJoCo EGL filmstrips, sync + async real XR-Harness hosting, and `N=12` installed ROS 2 statistics (`p = 0.03125`) — ready for full CoRL / ICRA / RSS manuscript drafting.
