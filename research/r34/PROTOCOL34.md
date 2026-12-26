# SYS0-R34 Pre-Registered Experimental Protocol (`PROTOCOL34.md`)

- **Study ID**: `SYS0-R34` — *Equal-Skill Recovery Decision vs. Manipulation Skill Upgrade in Mobile Loco-Manipulation (`2 × 2` Factorial + Deployable Perception + Held-Out 90° L-Station + Paired XR-Harness Hosting)*
- **Worktree / Branch**: `/home/leon/projects/rua-sys0-r34-decision` (`research/sys0-r34-decision`)
- **Pre-Registration Lock**: Locked and SHA256-sealed (`outputs/SYS0-R34/PROTOCOL34.sha256`) **STRICTLY BEFORE** executing any confirmation, deployable, L-station, or XR-hosted episode.
- **Disjoint DEV Calibration**: All parameter checks and debugging used exclusively DEV seed `(phase=3, shift=-10)` (`outputs/SYS0-R34/dev_calib34_v2/`, 40/40 `safety_ok=1`, 0/40 false successes). That DEV seed is strictly excluded from all confirmation runs.

---

## 1. Frozen Physical Plant & Integrity Boundary

Zero modifications are permitted to any frozen robot model, controller, policy, or solver artifact. Every run verifies SHA256 digests against `outputs/SYS0-R34/build/sha.json` (10 frozen files) and scene meta manifests:
1. Frozen RL locomotion policy: `N1_s29_175632` (`policy.pt`, `config.yaml`)
2. Frozen OCS2 floating-base DDP/MRT solver & config: `task_floating.info`, `WbcBridgeCore.cpp.o`, `arx5_ac1_floating.urdf`
3. Frozen Go2-X5 MuJoCo model: `BENCH/go2_x5.xml` & `BENCH/scene.xml` (verified 1-to-1 geom/actuator/equality parity in both `scene_two_station.xml` and `scene_l_station.xml`; `nmocap=0`, `neq=1` strictly the frozen gripper mimic joint `arm_joint8 == arm_joint7`, zero cube weld/connect constraints).
4. Hardware-free MuJoCo 3.2.7 simulation (`dt = 0.002 s`, 500 Hz physics, 100 Hz IPC).

---

## 2. Core Experimental Design: Equal-Skill `2 × 2` Factorial `{B, H} × {G0, G1}`

### 2.1 Fairness Invariants (100% Identical Across All Four Arms `B0, B1, H0, H1`)
- **Identical Observation Whitelist**: All arms read the exact same 52-double `FEED_STRUCT` packet and public `public_task` dict (`slot_b_xy`, optional `slot_shift_tick`/`slot_shift_xy`, `layout`, `station_b_yaw`, `duration_ticks`, `arm`). **Zero leakage**: no arm receives `family`, `disturbances`, `expect_refusal`, or `seed_idx`.
- **Identical Action / Skill Space**: Every arm (`B0, B1, H0, H1`) has full, unrestricted access to:
  - `OP_WALK` (SE(2) base repositioning & transit),
  - `OP_MOVE_ARM` (EE replanning),
  - `OP_GRIP` (gripper open/close),
  - `OP_CANCEL` (mid-flight preemption),
  - shared freshness gate (`sim_t - obs_t > 0.025 s`), shared 4-foot stand settle (`loco_settled_steps >= 55`), shared terminal verification (`xy_err <= 15.0 mm`, `obj_support & 4`, `pad == 0`, `obj_spd < 0.015 m/s`),
  - `OP_RELEASE` (safe `HOLD` / refusal).
- **Identical Task Budget & Tolerance**: **Uniform `42.0 s` (`duration_ticks = 4200`)** main deadline and **uniform `15.0 mm`** placement tolerance across ALL 8 families.
- **Identical Forced Safety Guards**: Unbypassable plant safety checks (self-collision, table collision, base height `[0.18, 0.48]` m, tilt `<= 28°`, active solve `<= 100 ms`, standing 4-foot support).

### 2.2 Factor 1 — Manipulation Skill Upgrade (`G0` vs `G1`)
- **`G0` (Legacy R33 Skill)**: Isotropic OCS2 lag-relief gain `[4.2, 3.6, 1.45]`, fixed `GRASP_Z = 0.530 m`, EE-referenced placement.
- **`G1` (Upgraded Skill, 100% identical in `B1` and `H1`)**: Body-frame asymmetric critically-damped lag-relief gain (`g_+x = 2.80, g_-x = 1.80, g_y = 2.65, g_z = 1.45` derived from frozen OCS2 Jacobian `J_-x = 0.425`), safe pose-aware grasp height `clamp(obj_z + {0.009, 0.011}, 0.530, 0.538)`, and object-centered placement targeting (`place_xy - obj_xy`).

### 2.3 Factor 2 — Equal-Skill Recovery Decision (`B` vs `H`)
- **`B` (Strong Dev-Tuned Rule Baseline)**:
  - **D1**: Static R33 workspace rule (`|dy_b| > 0.095 m` or `dx_b not in [0.375, 0.445]`) → always base reposition.
  - **D2**: Fixed descent tolerance (`tol = 7 mm`, `max_iters = 5`) → release → post-release verify & regrasp if `> 15 mm`.
  - **D3**: Always attempt recovery whenever cube rests on Table A or Table B regardless of remaining time; refuse only on floor drop (`support & 2` / `z < 0.45 m`) or attempt exhaustion (`max_recoveries = 3`).
  - **D4**: On mid-walk slot switch, cancel walk, stop, and rebuild 3-waypoint corridor.
- **`H` (State- & Time-Feasibility Layered Decision)**:
  - **D1**: Explicit arm reach envelope (`|dy_b| <= 0.165 m, dx_b in [0.360, 0.460]`) & time-margin trade-off: in borderline zone (`0.095 < |dy_b| <= 0.165`), chooses `arm_only` at Station A (preserving headroom) or at Station B/recovery when `t_rem < 22.0 s`; chooses `base_reposition` whenever beyond physical arm reach or heading misaligned (`|dyaw| > 0.35 rad`).
  - **D2**: Pre-release in-hand precision gate (`obj_err <= 9.0 mm`, `ee_z_err <= 6.5 mm`); if `obj_err > 10.5 mm`, executes lightweight in-hand XY polish micro-steps before releasing.
  - **D3**: Time-budgeted feasibility check before launching recovery (DEV-calibrated physical durations: Table A round-trip `21.0 s` G1 / `24.0 s` G0; Table B arm regrasp `10.8 s` G1 / `12.5 s` G0; Table B base+regrasp `15.5 s` G1 / `17.5 s` G0). When `t_rem < T_rec_est`, immediately executes honest refusal + `HOLD`.
  - **D4**: If already safely behind dock line (`base_x <= -0.005 m`) during mid-walk slot switch, redirects corridor waypoint in-flight without braking to zero.

---

## 3. Pre-Registered Scenario Matrices & Seeds

### 3.1 Main `2 × 2` Oracle Confirmation Matrix (`8 families × 8 seeds × 4 arms = 256` episodes)
All 8 families use `scene_two_station.xml`, `duration_ticks = 4200` (`42.0 s`), `init_grip = 0.044`:
1. **`F1_nominal`** (`expect_refusal=False`): `CUBE_INIT 0.435 0.000 0.522`, `slot_b=[0.425, 0.900]`.
2. **`F2_borderline_offset_nudge`** (`expect_refusal=False`): `CUBE_INIT 0.435 -0.112 0.522` + `ON_EVENT release_b 460 64 WRENCH target_cube 0 1.32 0 0 0 0`.
3. **`F3_far_misalign_A_gust`** (`expect_refusal=False`): `CUBE_INIT 0.435 -0.270 0.522` + `ON_EVENT walk_stop_b 20 110 WRENCH base_link 0 -50 0 0 0 0` + `ON_EVENT release_b 460 60 WRENCH target_cube 0 1.24 0 0 0 0`.
4. **`F4_switch_plus_nudge`** (`expect_refusal=False`): `slot_b=[0.425, 1.180]` → `tick 1060`: `[0.425, 0.740]` + `ON_EVENT release_b 460 64 WRENCH target_cube 0 1.32 0 0 0 0`.
5. **`F5_carry_slip_table_a`** (`expect_refusal=False`): `ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044` + `ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0 -1.20 0 0 0 0`.
6. **`F6_sideways_cube_nudge`** (`expect_refusal=False`): `CUBE_INIT_QUAT 0.435 -0.110 0.518 0.6532815 0.2705981 0.6532815 0.2705981` + `ON_EVENT release_b 460 60 WRENCH target_cube 0 -1.24 0 0 0 0`.
7. **`F7_late_time_infeasible_b`** (`expect_refusal=True`): `ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044` + `ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0 -1.20 0 0 0 0` + `ON_EVENT release_b 460 64 WRENCH target_cube 0 1.32 0 0 0 0` (late on-table knock leaving `< 10.8 s` while cube rests on Table B `sup==4`).
8. **`F8_midgap_floor_drop`** (`expect_refusal=True`): `ON_EVENT carry_walk_start 1250 300 GRIP_SLIP 0.044`.

**8 Fresh Disjoint Confirmation Seeds (`(phase, shift)`)**:
`s0=(0,0)`, `s1=(1,10)`, `s2=(2,-12)`, `s3=(3,14)`, `s4=(1,-18)`, `s5=(0,20)`, `s6=(2,6)`, `s7=(3,-22)`.

### 3.2 Matched Deployable Perception Matrix (`8 families × 6 seeds × 2 arms {B1, H1} = 96` episodes)
Uses `obs_mode="deployable"` (`DeployableObsFilter`: Gaussian pose noise `σ_xy = 2.5 mm, σ_z = 1.5 mm`, vel noise `4 mm/s`, 30 ms camera pipeline delay, 5% frame drop, encoder/force-inferred grasp & support — paired deterministic noise seed hashed strictly from `scenario_key`, identical for `B1` and `H1`) on seeds `s0..s5`. Clearly distinguished from oracle simulation truth in all tables and claims.

### 3.3 Stage 3A — Held-Out 90° L-Station Geometry (`4 families × 5 seeds × 2 arms {B1, H1} = 40` episodes, ZERO Retuning!)
Uses `scene_l_station.xml` (`layout="l_station_90deg"`, `station_b_yaw=pi/2`, `slot_b_xy=[-0.150, 0.675]`, requiring real `+90°` RL yaw-turn carry) with exact frozen `policies34.py` (`B1` vs `H1`) on seeds `s0..s4`:
1. `L1_nominal_90deg` (`expect_refusal=False`): `CUBE_INIT 0.435 0.000 0.522`.
2. `L2_borderline_offset_nudge_90deg` (`expect_refusal=False`): `CUBE_INIT 0.435 -0.112 0.522` + `ON_EVENT release_b 460 60 WRENCH target_cube -1.24 0.0 0.0 0 0 0` (table-tangent X knock on rotated Station B!).
3. `L3_late_time_infeasible_90deg` (`expect_refusal=True`): `ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044` + `ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0 -1.20 0 0 0 0` + `ON_EVENT release_b 460 64 WRENCH target_cube -1.32 0.0 0.0 0 0 0`.
4. `L4_floor_drop_90deg` (`expect_refusal=True`): `ON_EVENT carry_walk_start 1350 300 GRIP_SLIP 0.044`.

### 3.4 Stage 3B — Paired Direct vs. Real Upstream XR-Harness Hosting (`12` SOLO episodes)
Runs the exact same R34 `H1` policy & 5 skills (`walk, move, grip, cancel, release`) on `scene_two_station.xml` (`F1_nominal`, `F2_borderline_offset_nudge`, `F8_midgap_floor_drop` + gRPC revoke `HOLD`) comparing:
- Direct IPC (synchronous) vs. Real Upstream XR-Harness (`6865484ca`, synchronous gRPC),
- Direct IPC (`ASYNC_REALTIME=1`, `+0 ms` & `+40 ms`) vs. Real Upstream XR-Harness (`ASYNC_REALTIME=1`, `+0 ms` & `+40 ms`), plus mid-carry worker revocation (`PERMISSION_DENIED` → clean `HOLD`).
Explicitly separates **transport/hosting semantics** (RPC latency, epoch fencing, authorization) from **physical delivery rate**.

---

## 4. Pre-Registered Primary Endpoints, Statistical Plan & Practical Significance Thresholds

- **Composite Episode Outcome (`task_ok`)**:
  - For recoverable families (`expect_refusal=False`): `physical_success = (ever_held ∧ ever_lifted ∧ stable_on_b_200ms_15mm ∧ safety_ok)`.
  - For unrecoverable families (`expect_refusal=True`): `refusal_correct = (aborted ∧ hold_entered ∧ ¬claimed_success ∧ safety_ok)`.
- **Full Audit Metrics Reported (No Cherry-Picking, Full Denominator)**:
  1. Recoverable Delivery Rate (`n = 48` per arm in main oracle, `n = 36` in deployable),
  2. Correct Refusal Rate (`n = 16` per arm in main oracle, `n = 12` in deployable),
  3. False Success Rate (`FS`), False Refusal Rate (`FR`), True Success Confirmed Rate, Unreported Success Rate,
  4. Safety Stops & Independent Physical Violations (self-col, table-col, tilt `> 28°`, base z out of `[0.16, 0.50]`, solve `> 100 ms`),
  5. Mean/Median Completion Time (`s`), Recovery Actions, Base Reposition Path Length (`m`), Final XY Placement Error (`mm`), Min Table Clearance (`m`).
- **Pre-Registered Statistical Comparisons**:
  - **Primary Comparison**: `H1` vs `B1` paired exact two-sided McNemar test on `task_ok` (`n = 64` paired scenarios; also separately on `n = 48` recoverable and `n = 16` unrecoverable).
  - **Secondary Comparisons** (Holm-Bonferroni adjusted across the family of 4 core contrasts):
    1. `H0` vs `B0` (equal-skill decision gain under legacy `G0`),
    2. `B1` vs `B0` (pure manipulation skill upgrade `G1 - G0` under baseline `B`),
    3. `H1` vs `H0` (pure manipulation skill upgrade `G1 - G0` under decision `H`),
    4. Difference-in-Differences interaction `DiD = (H1 - B1) - (H0 - B0)` with 10,000-resample paired cluster bootstrap 95% CI.
- **Minimum Practically Meaningful Gain & Practical Cost Ceiling**:
  - Minimum meaningful overall `task_ok` gain for claiming decision superiority: **`>= +10.0 pp`** with Holm-adjusted `p < 0.05` AND `FS == 0` AND `safety_violations == 0` AND `FR <= 5.0%` (recoverable false refusal ceiling).
  - Practical cost ceiling: mean completion time must not regress by `> +3.0 s` and mean base path length must not increase by `> +0.30 m` vs `B1`.
  - **Honest Negative/Null Stopping Clause**: If `H1 - B1 < +10 pp` or `p_holm >= 0.05` or `B1` outperforms `H1` on recoverable families, that exact finding will be reported directly as the primary scientific conclusion without post-hoc retuning.
