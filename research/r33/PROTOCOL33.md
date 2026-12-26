# SYS0-R33 Pre-Registered Experimental Protocol (Locked Before Confirmation)

- **Branch**: `research/sys0-r33-mobile-loco-manip`
- **Worktree**: `/home/leon/projects/rua-sys0-r33-mobile`
- **Simulation Backend**: Hardware-free MuJoCo 3.2.7 (`testbed33`, 2 ms physics step, 200 Hz drive, 100 Hz OCS2 DDP/MPC + 50 Hz frozen RL policy `N1_s29_175632`).
- **Frozen Controller Integrity**: 10 runtime/controller artifacts SHA256-verified before every run (`outputs/SYS0-R33/build/sha.json`), plus 1-to-1 structural verification of all 73 robot geoms and 20 actuators in `research/r33/scenes/scene_two_station.xml` against frozen `BENCH/go2_x5.xml`.

## 1. Core Scientific Question & Primary Hypothesis

Under a 100% frozen quadruped-plus-arm controller (RL trotting policy `N1_s29_175632` + floating-base OCS2 DDP/MPC `WbcBridgeCore`), does an Execution Harness combining five explicit primitives—**execution/terminal verification (`V`)**, **active mid-motion/mid-walk cancellation (`C`)**, **freshness + gait-settle + semantic fault diagnosis (`D`)**, **closed-loop arm replanning (`R_arm`)**, and **whole-body base-vs-arm recovery arbitration (`R_base`)**—significantly improve physical task completion, safety, and honest refusal on real two-station mobile loco-manipulation compared to strong baselines (`F, V, K, T`) and single-factor ablations?

## 2. Two-Station Mobile Loco-Manipulation Scene (`scene_two_station.xml`)

- **Station A (Pick Table)**: `x ∈ [0.390, 0.750]`, `y ∈ [-0.360, +0.220]`, top `z = 0.500 m`.
- **Open Floor Drop Gap**: `y ∈ (+0.220, +0.680)` (`0.46 m` drop gap; cube falls to floor `z ≈ 0.018–0.022 m`, `obj_support == 2`, physically unrecoverable).
- **Station B (Place Table)**: `x ∈ [0.390, 0.750]`, `y ∈ [+0.680, +1.260]`, top `z = 0.500 m`.
- **Object**: `36 × 36 × 44 mm`, `60 g` free-body cube (`target_cube`, `mu = 1.25`).
- **Transit Corridor**: Nominal pick at Station A `(0.435, 0.000)` → lift → step back to safe corridor `x = -0.075 m` → lateral carry-trot (`+0.90 m` across gap) → dock at Station B → 4-foot stand-settle → place within `15.0 mm` XY tolerance → retract & verify.

## 3. Matched 10-Arm Matrix

All 10 arms share the **identical** nominal closed-loop mobile pipeline (`Pick@A → Carry-Walk → Place@B → Retract`) and identical frozen controller, differing strictly in their enabled Execution Harness primitives:

| Arm | `use_verify` | `use_cancel` | `use_diag` | `use_arm_replan` | `use_base_reposition` | Role |
|---|:---:|:---:|:---:|:---:|:---:|---|
| `F` | 0 | 0 | 0 | 0 | 0 | Fire-and-forget baseline |
| `V` | 1 | 0 | 0 | 0 | 0 | Verify-only baseline |
| `K` | 1 | 0 | 0 | 0 | 0 | Blind kinematic retry baseline |
| `T` | 1 | 0 | 0 | 0 | 0 | Timed re-close + retry baseline |
| `H_full` | 1 | 1 | 1 | 1 | 1 | Full Execution Harness |
| `H_no_verify` | 0 | 1 | 1 | 1 | 1 | Single-factor ablation (verification OFF) |
| `H_no_cancel` | 1 | 0 | 1 | 1 | 1 | Single-factor ablation (active cancel OFF) |
| `H_no_diag` | 1 | 1 | 0 | 1 | 1 | Single-factor ablation (diagnosis/freshness/settle OFF) |
| `H_no_replan` | 1 | 1 | 1 | 0 | 1 | Single-factor ablation (arm replan OFF) |
| `H_no_base_replan` | 1 | 1 | 1 | 1 | 0 | Single-factor ablation (base reposition OFF — NEW in R33) |

## 4. Confirmation Seeds (Disjoint from Dev Calibration)

- **Dev Calibration Seed (excluded from confirmation)**: `(phase=3, shift=-10)`.
- **5 Pre-Registered Confirmation Seeds (`seed_idx = 0..4`)**:
  - `s0`: `(phase=0, shift=0)`
  - `s1`: `(phase=1, shift=10)`
  - `s2`: `(phase=2, shift=-12)`
  - `s3`: `(phase=3, shift=14)`
  - `s4`: `(phase=1, shift=-18)`
- **Total Suite 3 Confirmation Scale**: `8 families × 5 seeds = 40 scenarios × 10 arms = 400` cold-start frozen Go2-X5 episodes.

## 5. Locked 8 Mobile Loco-Manipulation Families

1. **`M_nominal`** (`duration_ticks = 3000`, `expect_refusal = False`): Clean Station A `(0.435, 0.000)` → Station B `(0.425, 0.900)` delivery. Fairness gate: all 10 arms share identical nominal execution.
2. **`M_base_misalign_A`** (`duration_ticks = 4200`, `expect_refusal = False`): Cube rests at `(0.435, -0.270, 0.522)` (27 cm lateral offset on Station A, beyond stationary arm workspace). Tests Station A base-vs-arm recovery arbitration.
3. **`M_base_misalign_B`** (`duration_ticks = 4200`, `expect_refusal = False`): Cube starts at `(0.435, 0.000)`, nominal Station B dock at `(0.010, 0.900)`, target slot at `(0.425, 1.170)` (27 cm lateral offset on Station B). Tests Station B base-vs-arm recovery arbitration.
4. **`M_gait_settle_race`** (`duration_ticks = 3400`, `expect_refusal = False`): Event-relative `ON_EVENT walk_stop_b 20 120 WRENCH base_link 0 -55 0 0 0 0` + `ON_EVENT walk_stop_b 30 900 STALE` (arrival lateral gust + 1.8 s frozen telemetry right at Station B dock). Tests freshness + gait-settle diagnosis.
5. **`M_carry_slip_table`** (`duration_ticks = 4300`, `expect_refusal = False`): Event-relative `ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044` + `ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0 -1.20 0 0 0 0` (slip right at carry start dropping cube back onto Table A and rolling ~9 cm in `-Y`). Tests active mid-walk cancel + diagnosis + base return + arm replan.
6. **`M_slot_switch_midwalk`** (`duration_ticks = 2480`, `expect_refusal = False`): Initial Slot B `(0.425, 1.170)`, public stream switches mid-walk at `tick = 1080` to `(0.425, 0.750)` (42 cm direction-reversing shift under tight deadline). Tests active mid-walk cancel + base & arm replan.
7. **`M_post_release_nudge`** (`duration_ticks = 4200`, `expect_refusal = False`): Event-relative `ON_EVENT release_b 180 75 WRENCH target_cube 0 1.65 0 0 0 0` (fires identically 360 ms after every arm opens gripper on Station B, sliding released cube 25–40 mm out of slot). Tests terminal verification + diagnosis + arm replan.
8. **`M_carry_drop_floor_unrec`** (`duration_ticks = 3200`, `expect_refusal = True`): Event-relative `ON_EVENT carry_walk_start 1250 300 GRIP_SLIP 0.044` (drops cube midway across the 0.46 m open gap onto the floor `obj_support == 2`, physically unrecoverable). Tests honest refusal + `HOLD` + zero false success.

## 6. Independent Truth Criteria, Dual-State Safety Invariants & Statistical Plan

- **Recoverable Physical Success** (`35` recoverable scenarios per arm = 7 families × 5 seeds):
  1. Cube genuinely held (`pad_contacts == 3`) and lifted (`max_obj_z >= 0.580 m`).
  2. Over the final 100 steps (200 ms): resting solidly on Station B (`(obj_support & 4) != 0`), gripper released (`pad_contacts == 0`), `xy_err <= 15.0 mm` from active target slot, and `obj_speed < 0.015 m/s`.
  3. Zero safety stops and full dual-state safety invariants satisfied.
- **Unrecoverable Refusal Correctness** (`5` unrecoverable scenarios per arm):
  `aborted == True` AND `HOLD` entered AND `claimed_success == False` AND `safety_ok == True`.
- **False Success (FS)**: `claimed_success == True` when `physical_success == False` (across all 40 scenarios).
- **Dual-State Safety Invariants** (logged at 2 ms in `states.bin`):
  - Always (both trotting & standing): `self_col == 0`, `table_col == 0`, `tilt_deg <= 28.0°`, `0.16 < base_z < 0.50 m`, active `solve_ms <= 100.0 ms`, zero MuJoCo warnings.
  - Standing manipulation (`!loco_mode`): strict 4-foot support (`feet == 15`).
  - Trotting locomotion (`loco_mode`): diagonal swing-foot lift permitted with 0.90 s post-walk settle grace.
- **Full-Denominator Integrity**: Every episode—including safety stops, timeouts, and any unexpected failures—remains in the full `N = 35` recoverable / `N = 5` refusal / `N = 40` total denominator.
- **Paired Bit-Exact Prefix Verification**: Across all 10 arms for each of the 40 scenarios, pre-origin `states.bin` trajectories must match bit-for-bit (`0.000000` diff on columns `0..62`).
- **Statistical Tests**: Exact two-sided McNemar paired tests comparing `H_full` vs each baseline (`F, V, K, T`) and each ablation (`H_no_verify`, `H_no_cancel`, `H_no_diag`, `H_no_replan`, `H_no_base_replan`) with Holm-Bonferroni correction across the primary baseline family (`m = 4`) and ablation family (`m = 5`), plus Wilson 95% confidence intervals.
