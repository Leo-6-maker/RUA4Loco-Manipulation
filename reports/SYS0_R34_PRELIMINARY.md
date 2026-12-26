# SYS0-R34 Preliminary Scientific Report (Snapshot for Independent Audit)

- **Branch**: `research/sys0-r34-decision`
- **Pre-Registration Lock**: `research/r34/PROTOCOL34.md` (`sha256: 9128714293fe43af5b775eb1a4839abeec0489f54ad6b42c30e424dc33fdb6b5`)
- **Status at This Commit**:
  - **Stage 1 (Adversarial Audit of R32 & R33)**: **COMPLETE** (`research/r34/AUDIT_R32_R33.md`, `research/r34/results/audit_r32_r33.json`)
  - **Stage 2A (Main `2 × 2` Oracle Confirmation, `n = 256`)**: **COMPLETE** (`research/r34/results/confirm34_oracle_summary.json`, `confirm34_oracle_ledger.csv`)
  - **Stage 2B (Matched Deployable Noisy/Delayed/5%-Drop Perception, `n = 96`)**: **COMPLETE** (`research/r34/results/confirm34_deployable_summary.json`, `confirm34_deployable_ledger.csv`)
  - **Stage 3A (Held-Out 90° L-Station, `n = 40`, zero retuning)**: **RUNNING** (will be appended in the final R34 commit)
  - **Stage 3B (Paired Direct vs. Real Upstream XR-Harness `6865484ca`, `n = 12` SOLO)**: **QUEUED NEXT** (will be appended in the final R34 commit)

---

## 1. Executive Scientific Conclusions (Brutally Honest Separation of Effects)

Across **352 completed pre-registered cold-start Go2-X5 MuJoCo+OCS2 episodes** (`256` Oracle + `96` Deployable; 100% frozen RL policy `N1_s29_175632`, frozen OCS2 DDP/MRT, frozen `WbcBridgeCore`, frozen `BENCH/go2_x5.xml`, `nmocap=0`, `neq=1` strictly frozen gripper mimic joint, `0/352` false successes):

1. **Manipulation Skill Upgrade (`G1 - G0`) Dominates Recoverable Physical Delivery (`+50.0` to `+54.7 pp`)**:
   - Replacing R33's unstable isotropic lag-relief gain (`GAIN_X = 4.2`, whose loop gain `4.2 × 0.425 = 1.79 > 1.0` against OCS2's `-X` Jacobian caused `±35 mm` oscillation and `0/5` on R33 `M_carry_slip_table`) with body-frame asymmetric critically-damped gains (`g_+x = 2.80, g_-x = 1.80, g_y = 2.65, g_z = 1.45`) + safe pose-aware grasp height (`clamp(obj_z + {0.009, 0.011}, 0.530, 0.538)`) + object-centered placement (`G1`, 100% identical in `B1` and `H1`) boosted:
     - `B1` vs `B0`: **`24/64 (37.5%) → 56/64 (87.5%)` (`+50.00 pp`, `32:0`, `p_holm < 1e-9`)**; recoverable delivery `16/48 (33.3%) → 48/48 (100.0%)`.
     - `H1` vs `H0`: **`29/64 (45.3%) → 64/64 (100.0%)` (`+54.69 pp`, `35:0`, `p_holm < 1e-10`)**; recoverable delivery `13/48 (27.1%) → 48/48 (100.0%)`.
   - **Critical Audit Finding**: R33's tipped-cube height hypothesis was **falsified** on `testbed34` (`G0_fixed` grasped 0°/45°/90° sideways cubes `3/3`; lowering `GRASP_Z` to `0.520 m` caused `3/3` table collisions via lower finger hulls `x5_link7/8`).

2. **Equal-Skill Decision Under Oracle Simulation Truth (`H1` vs `B1`, `n = 64` pairs)**:
   - **Overall Composite `task_ok`**: **`H1 = 64/64 (100.0%)`** vs **`B1 = 56/64 (87.5%)`** (`+12.50 pp`, `8` `H1_only` vs `0` `B1_only`, exact McNemar `p = 0.00781`, `p_holm = 0.01563`, `FS = 0`, `FR = 0`, `stops = 0`, `viols = 0`).
   - **Exact Decomposition**:
     - **Recoverable Delivery (`n = 48` pairs)**: **`B1 = 48/48 (100.0%)` vs `H1 = 48/48 (100.0%)` (`+0.00 pp`)**. Once `B1` has equal upgraded skills (`G1` + full `base_reposition`, `arm_replan`, `verify`, `cancel`, `HOLD`), `H1` adds **zero** recoverable delivery rate over `B1` — though `H1` cuts mean base travel path by **-11.1%** (`1.158 m` vs `1.302 m`; **-28.1%** on `F2`: `1.05 m` vs `1.46 m`), reduces recovery actions (`1.00` vs `1.33`), and saves `1.69 s` mean completion time overall (while `B1` is `2.18 s` faster on `F6_sideways_cube_nudge` and has slightly lower mean delivered XY error `3.72 mm` vs `4.44 mm`).
     - **Unrecoverable Refusal (`n = 16` pairs)**: **`H1 = 16/16 (100.0%)`** vs **`B1 = 8/16 (50.0%)`** (`+50.00 pp`, `8:0`). **ALL `8/8` `H1_only` wins come specifically from `F7_late_time_infeasible_b`** (on-table time-budgeted feasibility refusal + `HOLD` at `31.4 s` vs `B1` blindly walking into `42.6 s` timeout), while BOTH `B1` and `H1` score `8/8` on `F8_midgap_floor_drop`.

3. **Negative Interaction / Failure Boundary Under Legacy Unstable Skill (`H0` vs `B0`, `n = 64` pairs)**:
   - **`H0 = 29/64 (45.3%)` vs `B0 = 24/64 (37.5%)`** (`+7.81 pp`, `9` `H0_only` vs `4` `B0_only`, `p_holm = 0.267`, **NOT significant**).
   - Under unstable `G0`, `H0` **degraded recoverable delivery (`13/48 = 27.1%` vs `B0`'s `16/48 = 33.3%`)**, triggered **`32/48` false refusals** and **`2` safety stops** (`C34_F2_s0_H0` `table_collision`; `C34_F4_s5_H0` `lost_foot_support`), yielding `4` genuine `B0_only` wins (`F4_s1`, `F4_s5`, `F4_s7`, `F6_s4`).
   - Difference-in-Differences interaction: `DiD = (H1 - B1) - (H0 - B0) = +4.69 pp` (`95% bootstrap CI: [-1.56, +10.94] pp`).

4. **Sharp Oracle-to-Deployable Validity Boundary (`obs_mode = "deployable"`, `n = 96`, `48` pairs)**:
   - Under realistic noisy/delayed/dropped perception (`σ_xy = 2.5 mm, σ_z = 1.5 mm`, `30 ms` delay, `5%` frame drop, encoder/force-inferred grasp & support):
     - **Overall `task_ok`**: **`B1 = 37/48 (77.1%)` vs `H1 = 36/48 (75.0%)`** (**`-2.08 pp`**, `6` `H1_only` vs **`7` `B1_only`**, exact McNemar `p = 1.000`, `FS = 0/96`).
     - **Recoverable Delivery (`n = 36` pairs)**: **`B1 = 31/36 (86.1%)` BEAT `H1 = 25/36 (69.4%)`** (**`-16.67 pp`**, `1` `H1_only` vs **`7` `B1_only`**, `p = 0.0703`), with fewer safety stops (`3` vs `7`), fewer independent violations (`0` vs `1`), and fewer false refusals (`3` vs `5`).
     - **Unrecoverable Refusal (`n = 12` pairs)**: **`H1 = 11/12 (91.7%)` vs `B1 = 6/12 (50.0%)`** (`+41.67 pp`, `5:0`, `p = 0.0625`).
   - **Physical Mechanism**: Conservative base-recentering (`B1`) acts as an implicit physical buffer against perception noise/latency, whereas `H1`'s aggressive borderline `arm_only` (`D1`) and fine `obj_err <= 9.0 mm` in-hand polish (`D2`) amplify vision jitter (causing `lost_foot_support` / `table_collision` stops on `D34_F3_s0`, `D34_F4_s0`, `D34_F6_s1`, cube drop on `D34_F6_s5`, and false refusals on `D34_F3_s1/s4`). By contrast, time-budgeted feasibility refusal (`D3`) transfers cleanly (`91.7%` vs `50.0%`).

---

## 2. Core Summary Tables (All Raw Data Included in `research/r34/results/`)

### Table 1 — Stage 2A Oracle `2 × 2` Factorial (`n = 256` episodes, `64` per arm)

| Arm | Task OK (`n=64`) | Wilson 95% CI | Delivery (`n=48`) | Refusal (`n=16`) | FS | FR | Stops | Viols | Mean `t` (s) | Path (m) | Rec Actions | Delivered Err (mm) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0` (Rule + G0) | `24/64` (`37.5%`) | `[26.7, 49.8]%` | `16/48` (`33.3%`) | `8/16` (`50.0%`) | 0 | 1 | 0 | 0 | `35.53` | `0.987` | `1.42` | `6.16` |
| `H0` (Feas + G0) | `29/64` (`45.3%`) | `[33.7, 57.4]%` | `13/48` (`27.1%`) | `16/16` (`100.0%`) | 0 | 32 | 2 | 0 | `29.85` | `0.877` | `0.64` | `7.58` |
| `B1` (Rule + G1) | `56/64` (`87.5%`) | `[77.2, 93.5]%` | `48/48` (`100.0%`) | `8/16` (`50.0%`) | 0 | 0 | 0 | 0 | `31.68` | `1.302` | `1.33` | `3.72` |
| `H1` (Feas + G1) | `64/64` (`100.0%`) | `[94.3, 100.0]%` | `48/48` (`100.0%`) | `16/16` (`100.0%`) | 0 | 0 | 0 | 0 | `29.99` | `1.158` | `1.00` | `4.44` |

### Table 2 — Stage 2B Deployable Noisy/Delayed/5%-Drop Perception (`n = 96` episodes, `48` per arm)

| Arm | Task OK (`n=48`) | Wilson 95% CI | Delivery (`n=36`) | Refusal (`n=12`) | FS | FR | Stops | Viols | Mean `t` (s) | Path (m) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B1` (Rule + G1) | `37/48` (`77.1%`) | `[63.5, 86.7]%` | `31/36` (`86.1%`) | `6/12` (`50.0%`) | 0 | 3 | 3 | 0 | `29.86` | `1.209` |
| `H1` (Feas + G1) | `36/48` (`75.0%`) | `[61.2, 85.1]%` | `25/36` (`69.4%`) | `11/12` (`91.7%`) | 0 | 5 | 7 | 1 | `27.18` | `1.084` |

### Table 3 — Exact Paired `2 × 2` Contingencies & McNemar / Holm Tests

| Suite / Contrast | Pairs | Both OK | A Only | B Only | Both Fail | Diff (pp) | Exact McNemar `p` | `p_holm` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Oracle: `H1 vs B1` (All) | 64 | 56 | 8 | 0 | 0 | `+12.50` | `0.00781` | `0.01563` |
| Oracle: `H1 vs B1` (Recoverable) | 48 | 48 | 0 | 0 | 0 | `+0.00` | `1.00000` | — |
| Oracle: `H1 vs B1` (Unrecoverable) | 16 | 8 | 8 | 0 | 0 | `+50.00` | `0.00781` | — |
| Oracle: `H0 vs B0` (All) | 64 | 20 | 9 | 4 | 31 | `+7.81` | `0.26685` | `0.26685` |
| Oracle: `B1 vs B0` (Skill under B) | 64 | 24 | 32 | 0 | 8 | `+50.00` | `4.66e-10` | `1.40e-9` |
| Oracle: `H1 vs H0` (Skill under H) | 64 | 29 | 35 | 0 | 0 | `+54.69` | `5.82e-11` | `2.33e-10` |
| Deployable: `H1 vs B1` (All) | 48 | 30 | 6 | 7 | 5 | `-2.08` | `1.00000` | `1.00000` |
| Deployable: `H1 vs B1` (Recoverable) | 36 | 24 | 1 | 7 | 4 | `-16.67` | `0.07031` | — |
| Deployable: `H1 vs B1` (Unrecoverable) | 12 | 6 | 5 | 0 | 1 | `+41.67` | `0.06250` | — |

---

## 3. Audit File Map for Reviewers

- Stage 1 Audit Report: `research/r34/AUDIT_R32_R33.md` & `research/r34/results/audit_r32_r33.json`
- Pre-Registered Protocol: `research/r34/PROTOCOL34.md` & `research/r34/results/PROTOCOL34.sha256`
- Frozen Integrity Manifest: `research/r34/results/build_sha.json`
- Equal-Skill `2 × 2` Controller: `research/r34/policies34.py`
- Perception Filter & Cold-Start Runner: `research/r34/common34.py`
- Independent 2 ms Evaluator: `research/r34/evaluator34.py`
- Confirmation Ledgers & Summaries:
  - `research/r34/results/confirm34_oracle_summary.json` & `confirm34_oracle_ledger.csv` (`256` runs)
  - `research/r34/results/confirm34_deployable_summary.json` & `confirm34_deployable_ledger.csv` (`96` runs)
  - `research/r34/results/dev_calib34_v2_results.json` (`40` DEV runs)
- Standalone Pure-Stdlib Verifier: `research/r34/verify_r34_independent.py`
- Stage 3 Runners (Currently Executing): `research/r34/run_lstation34.py`, `research/r34/run_xr_paired34.py`
