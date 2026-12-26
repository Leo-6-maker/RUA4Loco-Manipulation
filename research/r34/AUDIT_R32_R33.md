# Stage 1 Adversarial Independent Audit of SYS0-R32 & SYS0-R33 (`AUDIT_R32_R33.md`)

**Audit Date**: 2026-12-26 · **Audit Code**: `research/r34/audit_r32_r33.py` · **Raw JSON**: `outputs/SYS0-R34/audit/audit_r32_r33.json`
**Scope**: Hardware-free MuJoCo 3.2.7 simulation ONLY. Zero prior summaries trusted; all numbers recomputed directly from raw `states.bin`, `events.csv`, `markers.csv`, `Ledger.csv`, C++ source, and MuJoCo XML.

---

## 1. Which Prior Conclusions Survive vs. Must Be Narrowed?

| Prior Claim | Audit Verdict | Exact Narrowed / Corrected Claim & Evidence |
|---|---|---|
| R33 `H_full 26/35` vs `F/V/K/T 11/35` (`+42.9 pp`, Holm `p=0.00291`) | **Partially Valid — Confounded by Unequal Skills** | Numbers & McNemar math (`b=17, c=2, p_raw=0.000729, Holm4=0.002914`) are **100% exact**, and leave-one-family-out stays `+33.3..+53.3 pp` (`p<=0.0129`). **HOWEVER**, audit discovered `F/V/K/T` collapsed onto the **exact same 11 wins** because NONE of them were granted `base_reposition`, `active_cancel`, `freshness/settle`, or `arm_replan`. Thus R33 proved the value of the *skill+harness bundle*, NOT whether state-driven recovery arbitration beats a strong equal-skill rule baseline (**R34's primary experiment**). |
| R33 `H_full` lost 2 episodes where `F/V/K/T` & `H_no_base_replan` WON (`c = 2`) | **Critical Counterexample Confirmed** | On `M_base_misalign_A_s0` & `s2`, `F/V/K/T` (`10.7–13.8 mm`) and `H_no_base_replan` (`9.0–11.4 mm`) reached `y=-0.27 m` arm-only (`walk_events=63`) and passed, whereas `H_full`'s static rule (`|dy|>0.095`) triggered a `-0.27 m` base walk (`walk_events=111–112`), bumped the cube, and timed out at 42 s while at `4.38 mm` (`s0`) & `1.95 mm` (`s2`). **Directly motivates R34's time/feasibility-aware arbitration!** |
| R33 `5/5` floor refusal (`31/40` combined) | **Valid with Strict Separation** | Actual deliveries = `26/35` (`26/40` total); honest unrecoverable refusals = `5/5` (`HOLD` via active `OP_RELEASE`, `0` false refusals on recoverable tasks). Must NEVER conflate refusal with delivery. |
| R33 `F=27, H_no_verify=17, H_full=0` False Successes (FS) | **Valid (Episode-Level Count)** | Counted per episode (`40` episodes/arm). `H_full` achieved `0` FS WITHOUT under-reporting true successes (`0` false negatives on physically successful deliveries). |
| R33 `H_no_diag` single-factor ablation | **Must Re-Label as Combined Ablation** | In `harness_mobile33.py`, `use_diag` simultaneously gated **observation freshness (`obs_age`), 4-foot gait-settle (`loco_settled_steps >= 55`), and semantic floor/table fault classification**. Must be labeled a **combined diagnosis+freshness+settle ablation**, not a pure single-factor check. |
| R33 "0.46 m drop gap" | **Geometry Clarified Strictly** | `table_a` (`y∈[-0.36,+0.22]`) and `table_b` (`y∈[+0.68,+1.26]`) have a **0.46 m open gap between tables above flat continuous ground (`floor z=0.000`)**. Quadruped feet walk exclusively on flat ground — **flat-ground cross-station locomotion**, NOT quadruped trench-jumping. |
| R33 Perception Boundary | **Oracle Simulation Truth Declared** | `MobileHarnessController` passed permutation anti-leakage tests (`100%` invariant to scenario/label/future-fault mutation), and `evaluator33.py` never imports the controller. **HOWEVER**, `feed[30:37]` supplies noise-free MuJoCo ground-truth `obj_pos, obj_vel, pad_contacts, obj_support` (**oracle perception**). R34 adds a matched **deployable noisy/delayed/frame-drop observation group**. |
| R32 Static Standing Suites (`S1: 270`, `S2: 216`, total `486`) | **Independently Recomputed & Confirmed** | Recomputed from raw `SYS0-R32/Ledger.csv`: S1 `H_full 21/25` vs `K 7/25 (p_holm4=0.000122)` & `F/V/T 5/25 (p_holm4=0.000122, F 24 FS)`; S2 `H_full 20/20` vs `T 11/20 (p_holm4=0.003906)` & `K/V/F 9/20 (p_holm4=0.003906, F 12 FS)`. Zero overlap with R33's `400 + 15 + 36` runs. |

### Explicit Verdict on the 3 Legacy R32 Scientific Questions

| Legacy R32 Question | Verdict | Exact Evidence Row (Do NOT Substitute Suite 3!) |
|---|---|---|
| 1. **安装版 ROS 管理器联合规划 (`P3` vs `P0`)** | **已证实（有界条件）** | R33 `installed_n12` (36 solo runs on unmodified ROS 2 `EETrajectoryManager`, `10.00 mm` ball): `P3_joint_R 6/12` (`s2 ∈ [0.241, 0.380] mm`, `ori <= 1.21°`) vs `P0_r31_arc 0/12` (`s2 ∈ [1.16, 2.93] mm`), exact McNemar `b=6, c=0, p=0.03125 < 0.05`. Boundary: 50% failure rate remains due to sub-mm ROS async jitter (`0.548–0.825 mm` on 3 runs) + 1 startup drop (`N10`). |
| 2. **实时状态反馈相对仅等待时长 (`P3_joint_R` vs `P3_joint_T`)** | **方向正但未达 `0.05` 显著性（待更大样本）** | Same 36 solo runs: `P3_joint_R 6/12` vs `P3_joint_T 1/12` (`N09: 0.456 mm`), exact McNemar `b=5, c=0, p=0.0625` (marginal; R32 `N=4` pilot was `3/4` vs `0/4`). |
| 3. **XR-Harness 托管对照（传输语义 vs 物理等价）** | **已证实（仿真托管范围）** | R32 sync (`6/6`, `0.000000 mm` bit-exact over `23,190` steps, `P50=11.49 ms`, `release_on_completion=True` bug proven); R33 `ASYNC_REALTIME=1` (`15/15`, `+0/+15/+40/+80 ms`, `P50 12.1→95.5 ms`, `A1` error `13.1→15.7 mm`, `5/5` `wrong_generation`, `5/5` `PERMISSION_DENIED`+`HOLD`, `0` unsafe, `0` FS). **Boundary**: tested on simplified `A1/A2/A3` scripts, NOT yet on full two-station pick-carry-place (addressed in R34 Stage 3!). |

---

## 2. Audit A — Control Loop, R31→R33 Evolution, & Object Physics Forensics

### End-to-End Execution Chain (Exact Files, Symbols & Versions)
1. **Agent / Harness Layer**: `research/r33/harness_mobile33.py::MobileHarnessController` (or `src/rua/harness/runtime.py::Runtime` + `src/rua/backends/go2x5_socket.py::Go2X5SocketBackend`, stdlib `SOCK_SEQPACKET`, zero physics imports) → 12-double `CmdPacket`.
2. **Plant IPC & Safety Wrapper**: `research/r33/testbed/plant33.cpp::main` (MuJoCo `3.2.7`, `dt=0.002`, `disableflags=0`, `neq=0`, `nmocap=0`).
3. **Frozen Locomotion Policy (50 Hz)**: `Dog::infer()` invokes frozen TorchScript `N1_s29_175632/policy.pt` (88-dim × 30 history = 2640 obs, `base.yaml` PD gains) → `data->ctrl[0..11]`.
   - **Key R31→R33 Change**: R31 (`ros29.py`) & R32 (`plant32.cpp`) hardcoded `control.ClearInput()` (`vx=vy=wyaw=0`, static standing); R33 (`plant33.cpp:133-140`) feeds bounded `OP_WALK` velocities (`|vx|<=0.45, |vy|<=0.32, |wyaw|<=0.65`) directly into `obs.commands` of the **unmodified** frozen trotting policy `N1_s29_175632` with exponential stop decay (`*= 0.80`).
4. **Frozen Arm MPC/WBC (100 Hz)**: `research/r33/testbed/solver33.cpp::Bench33::tick` links unchanged `WbcBridgeCore.cpp.o`, `task_floating.info`, `arx5_ac1_floating.urdf` (`MobileManipulatorInterface`, `GaussNewtonDDP_MPC`, `MPC_MRT_Interface`, `CMD_MODE_POSE_ONLY`, `ArmClampCount()==0`) → `data->ctrl[12..17]`.
   - **Key R31→R33 Change**: Added `mode_flag=3` (`carry_track`) updating the world-frame OCS2 target at 100 Hz to `base_xy + R_yaw * carry_body_offset` and world-level `carry_world_z` (initialized smoothly from `u[22..24]`), enabling **sequential grasp → body-locked carry-trot → stand-settle → place** (NOT concurrent fine manipulation during trot).
5. **Parallel Gripper**: Rate-limited position target (`0.14 m/s`, `[0.0, 0.044] m`) → `data->ctrl[18..19]`, actuating `arm_joint7/8` (`left_surface` & `right_surface`, box half-sizes `[11, 2, 10] mm`, centered at exact `x5_ee` Z).

### C++ State-Write Audit (`plant33.cpp` & `solver33.cpp`)
- `solver33.cpp`: **0** MuJoCo state writes.
- `plant33.cpp`:
  - `data->qpos[cube_qadr+0..2]`: written **ONCE** at `L354–356` before loop start (`CUBE_INIT`). **ZERO** writes during episode.
  - `data->qpos[25..26]`: initialized **ONCE** at `L360–361` before loop start (`init_grip`).
  - `data->xfrc_applied`: cleared every step (`L540`), populated strictly by pre-registered `WRENCH` disturbances (`L544`). **ZERO** magic carry/adhesion forces.
  - `data->mocap_*` / `eq_active`: **0** occurrences (`nmocap=0, 0 object constraints [neq=1 frozen gripper mimic only]`).

### Exact Cube vs. Gripper Coordinate Audit (Explaining the R33 12 mm / 8 mm / 4 mm Discrepancy)
- Table top: `z = 0.500 m`.
- Cube (`36 × 36 × 44 mm`, half-extents `[18, 18, 22] mm`):
  - **Upright**: COM `z = 0.522 m`, top face `z = 0.544 m`.
  - **Sideways (tumbled)**: COM `z = 0.518 m` (**-4.0 mm** COM drop), top face `z = 0.536 m` (**-8.0 mm** top-face drop).
- Gripper `x5_ee` & finger pads (`left_surface`/`right_surface`, half-height `10 mm`, aligned at `dz = 0.0 mm` with `x5_ee`):
  - R33 fixed `GRASP_Z = 0.530 m` puts `x5_ee` **+8.0 mm above upright COM** (pads span `[0.520, 0.540] m`, 100% inside upright `[0.500, 0.544]`), and **+12.0 mm above sideways COM** (`0.530 - 0.518 = 12.0 mm`, pads span `[0.520, 0.540]`, sticking 4 mm above sideways top face `0.536` and barely grazing the upper edge!).

### Five Forensic Sequences Verified from Raw `states.bin`
| Archetype | Run ID | Base Y Start→End (m) | Max Cube Z (m) | Held Steps (2 ms) | Carry-Loco Steps | Max 2 ms Cube Δ (mm) | Max 2 ms Base Δ (mm) | Outcome |
|---|---|---|---:|---:|---:|---:|---:|---|
| Nominal Success | `S3_M_nominal_s0_H_full` | `-0.002 → +0.899` | `0.629` | 7,587 | 3,735 | 1.01 | 0.63 | Clean delivery (`err=10.3 mm`, `sup=4`) |
| **Baseline-Only Win** | `S3_M_base_misalign_A_s0_F` | `-0.002 → +0.890` | `0.748` | 9,652 | 3,575 | 2.83 | 0.87 | `F` passed (`10.7 mm`) arm-only while `H_full` timed out after extra walk |
| Carry Slip Drop | `S3_M_carry_slip_table_s0_H_full` | `-0.002 → +0.890` | `0.629` | 10,799 | 4,341 | 2.41 | 0.63 | Cancelled walk, re-grasped on 2nd try, reached `10.9 mm` at timeout |
| Unrecoverable Refusal | `S3_M_carry_drop_floor_unrec_s0_H_full` | `-0.002 → +0.405` | `0.629` | 2,283 | 1,319 | 6.68 | 0.63 | Dropped into gap floor (`sup=2`), cancelled walk & entered `HOLD` |
| False Success | `S3_M_post_release_nudge_s0_H_no_verify` | `-0.002 → +0.899` | `0.629` | 7,587 | 3,735 | 1.61 | 0.63 | Cube nudged `>15 mm`, `H_no_verify` claimed success (`FS=1`) |

---

## 3. Audit C — R33 Installed ROS 2 `N=12` (All 36 Solo Runs & Migration Gap)

All 36 strictly solo runs (`N01..N12` × `{P0_r31_arc, P3_joint_T, P3_joint_R}`) from `outputs/SYS0-R33/installed_n12/installed_n12_summary.json` are independently verified in `outputs/SYS0-R34/audit/audit_r32_r33.json`:
- **`P0_r31_arc`**: `0/12` clean (`11/12` done, `1` startup drop `N02`; all 11 completed runs saturated the `9.80 mm` ball and left `s2 ∈ [1.164, 2.934] mm`).
- **`P3_joint_T`**: `1/12` clean (`12/12` done; only `N09` passed at `0.456 mm`, others `0.519–3.276 mm`).
- **`P3_joint_R`**: `6/12` clean (`11/12` done, `1` startup drop `N10`; clean passes `N02: 0.317, N04: 0.241, N05: 0.367, N06: 0.335, N08: 0.380, N09: 0.312 mm`; near misses `N01: 0.548, N11: 0.663, N07: 0.825 mm`; admission misses `N03: 3.332, N12: 2.614 mm`).
- **Migration Gap**: Installed ROS 2 runs remain **standing-only, small-displacement (`<= 10.00 mm` ball)** tests; zero mobile locomotion or native whole-body `I14` admission is claimed from them.

---

## 4. Audit Decision → Mandate for R34 Stage 2

No physics cheating, implicit adhesion, or label leakage exists in R32/R33. However, the audit exposed **three genuine methodological gaps** that directly dictate R34:
1. **Equal-Skill Fairness**: R33 baselines lacked `base_reposition`, `active_cancel`, `freshness`, and `arm_replan`. R34 MUST give **both `B` (strong tuned rule baseline) and `H` (state/time-aware decision harness) 100% identical skills** in a `2 × 2` factorial `{B0, B1, H0, H1}`!
2. **Oracle vs. Deployable Perception**: R33 relied on exact simulation truth (`feed[30:37]`). R34 MUST label oracle explicitly AND evaluate a matched **noisy/delayed/dropped-frame deployable observation group**.
3. **Resolving the Two Physical Shortcomings**: Before main confirmation, run focused diagnostic probes on (a) **sideways/tumbled cube grasping** (`G0` vs `G1_z` vs `G1_zyaw`), and (b) **long-chain first-place accuracy & time trade-off** (pre-release in-hand polish vs. base micro-reposition vs. post-release retry under unchanged 42 s / 15 mm rules).
