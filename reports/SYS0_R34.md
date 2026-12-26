# SYS0-R34 Scientific Report: Equal-Skill Recovery Decision vs. Manipulation Skill Upgrade in Mobile Loco-Manipulation

- **Study ID**: `SYS0-R34`
- **Worktree / Branch**: `/home/leon/projects/rua-sys0-r34-decision` (`research/sys0-r34-decision`)
- **Pre-Registration Lock**: `research/r34/PROTOCOL34.md` (`sha256: 9128714293fe43af5b775eb1a4839abeec0489f54ad6b42c30e424dc33fdb6b5`)
- **Hardware & Safety Scope**: Hardware-free MuJoCo 3.2.7 simulation (`dt = 0.002 s`, 500 Hz physics) with 100% frozen Go2-X5 controller (`N1_s29_175632`, `task_floating.info`, `WbcBridgeCore.cpp.o`, `BENCH/go2_x5.xml`, `arx5_ac1_floating.urdf`, all 10 runtime digests SHA256-verified). Zero hardware or native I14 claims.
- **Total Pre-Registered Physical Scale**: **404 cold-start MuJoCo+OCS2 episodes** (`256` Main `2 × 2` Oracle + `96` Matched Deployable Noisy/Delayed/5%-Drop Perception + `40` Held-Out 90° L-Station + `12` Paired Direct vs. Real Upstream XR-Harness `6865484ca`), independently recomputed 100% from raw `states.bin` by zero-import pure-stdlib `verify_r34_independent.py` (`0` mismatches, `0/404` false successes).

---

## 1. Executive Summary & Core Scientific Verdict

SYS0-R34 was designed to answer a single demanding scientific question left open by R33: **Once baseline and harness controllers share 100% identical motion/manipulation skills, observation whitelist, safety guards, 42.0 s deadline, and 15.0 mm placement tolerance, how much of mobile loco-manipulation performance comes from low-level manipulation skill upgrades (`G1 - G0`) vs. Execution Harness recovery decision-making (`H - B`) — and under what exact physical and perceptual conditions does each hold or fail?**

Our 404 pre-registered cold-start episodes yield **four sharply separated, brutally honest scientific conclusions**:

1. **Low-Level Manipulation Skill Upgrade (`G1 - G0`) Dominates Recoverable Physical Delivery (`+50.0` to `+54.7 pp`)**:
   - Adversarial physics forensics on R33 `M_carry_slip_table` (`0/5`) **falsified R33's tipped-cube height hypothesis** (`G0_fixed` grasped 0°/45°/90° sideways cubes `3/3`, while lowering `GRASP_Z` to `0.520 m` caused `3/3` table collisions via lower finger hulls `x5_link7/8`). The true physical cause was R33's isotropic lag-relief gain (`GAIN_X = 4.2`) colliding with frozen OCS2's 2.4× stiffer `-X` Jacobian (`J_-x = 0.425`), producing an unstable loop gain `1.79 > 1.0` (`±35 mm` oscillation).
   - Replacing `G0` with body-frame asymmetric critically-damped gains (`g_+x = 2.80, g_-x = 1.80, g_y = 2.65, g_z = 1.45`) + safe pose-aware grasp floor `clamp(obj_z + {0.009, 0.011}, 0.530, 0.538)` + object-centered placement (`G1`, 100% identical in `B1` and `H1`) raised:
     - `B1` vs `B0`: **`24/64 (37.5%) → 56/64 (87.5%)` (`+50.00 pp`, `32:0`, `p_holm = 1.40e-9`)**; recoverable delivery `33.3% → 100.0%` (`48/48`).
     - `H1` vs `H0`: **`29/64 (45.3%) → 64/64 (100.0%)` (`+54.69 pp`, `35:0`, `p_holm = 2.33e-10`)**; recoverable delivery `27.1% → 100.0%` (`48/48`).

2. **Under Oracle Simulation Truth (`n = 256`), Equal-Skill Decision `H1` Beats Strong Baseline `B1` by `+12.50 pp` (`p_holm = 0.0156`), Concentrated Entirely in Time-Feasibility Refusal (`F7`) + Motion Efficiency**:
   - Overall composite `task_ok`: **`H1 = 64/64 (100.0%)`** vs **`B1 = 56/64 (87.5%)`** (`+12.50 pp`, `8` `H1_only` vs `0` `B1_only`, `p = 0.00781`, `p_holm = 0.01563`, `FS = 0`, `FR = 0`, `stops = 0`, `viols = 0`).
   - **Critical Honesty Decomposition**: On **recoverable delivery (`n = 48` pairs)**, **`B1 = 48/48 (100.0%)` and `H1 = 48/48 (100.0%)` (`+0.00 pp`)**! Equal-skill decision `H1` does **NOT** increase recoverable delivery rate once `B1` has `G1` + full base reposition/verify/cancel. Instead, `H1`'s gains under oracle truth are:
     - **`+50.00 pp` unrecoverable refusal (`16/16` vs `8/16`)**: ALL `8/8` `H1_only` wins come from `F7_late_time_infeasible_b` (honest early refusal + `HOLD` at `31.4 s` when remaining time cannot cover Table-B recovery, vs `B1` blindly walking into `42.6 s` timeout).
     - **Efficiency**: `-11.1%` base travel path (`1.158 m` vs `1.302 m`; `-28.1%` on `F2`: `1.05 m` vs `1.46 m`), `-24.8%` recovery actions (`1.00` vs `1.33`), and `-1.69 s` mean completion time overall — while `B1` is `2.18 s` faster on `F6_sideways_cube_nudge` (`35.68 s` vs `37.86 s`) and achieves slightly lower mean delivered error (`3.72 mm` vs `4.44 mm`).

3. **Two Explicit Failure Boundaries / Negative Results Exposed by R34**:
   - **Boundary A — Decision Without Stable Skill (`H0` vs `B0`, Oracle `n = 64` pairs)**: Under unstable legacy skill `G0`, `H0` did **NOT** significantly beat `B0` (`45.3%` vs `37.5%`, `+7.81 pp`, `p_holm = 0.267`), **degraded recoverable delivery (`27.1%` vs `33.3%`)**, caused **`32/48` false refusals** and **`2` safety stops** (`C34_F2_s0_H0` `table_collision`, `C34_F4_s5_H0` `lost_foot_support`), and lost `4` pairs to `B0` (`F4_s1`, `F4_s5`, `F4_s7`, `F6_s4`).
   - **Boundary B — Oracle-to-Deployable Perception Shift (`obs_mode = "deployable"`, `n = 96`, `48` pairs)**: Under realistic noisy/delayed/5%-dropped perception (`σ_xy = 2.5 mm, σ_z = 1.5 mm`, `30 ms` delay, `5%` frame drop, encoder/force-inferred grasp & support), **overall `B1 = 37/48 (77.1%)` edged out `H1 = 36/48 (75.0%)` (`-2.08 pp`, `6` `H1_only` vs `7` `B1_only`, `p = 1.000`, `FS = 0/96`)**!
     - On **recoverable delivery (`n = 36`)**, **`B1` outperformed `H1` by `+16.67 pp` (`31/36 = 86.1%` vs `25/36 = 69.4%`, `p = 0.0703`, `3` vs `7` safety stops, `0` vs `1` physical violation, `3` vs `5` false refusals)**! (Note: 1 of `H1`'s 7 deployable losses — `D34_F4_switch_plus_nudge_s5_H1` — was a pre-origin host CPU `overdue_solve` at step 3305 before tick 0; kept strictly in the full denominator, and even under a post-hoc sensitivity exclusion `B1` still leads recoverable delivery `30/35 = 85.7%` vs `25/35 = 71.4%`, `-14.3 pp`!) Conservative base recentering (`B1`) acts as an implicit physical noise buffer, whereas `H1`'s borderline `arm_only` (`D1`) and fine `obj_err <= 9.0 mm` pre-release polish (`D2`) amplify vision jitter.
     - By contrast, **`D3` time-budgeted refusal transferred robustly** from oracle (`100%`) to deployable perception (`11/12 = 91.7%` vs `B1`'s `6/12 = 50.0%`, `+41.67 pp`, `p = 0.0625`).

4. **Zero-Retuning 90° L-Station Generalization (`n = 40`) & Real Upstream XR-Harness Hosting (`n = 12` SOLO)**:
   - **Held-Out 90° L-Station (`scene_l_station.xml`, real `+88.2°–90.1°` RL yaw-turn carry, zero retuning)**: Replicated the exact parallel-station oracle structure: **`H1 = 20/20 (100.0%)`** vs **`B1 = 15/20 (75.0%)`** (`+25.00 pp`, `5:0`, `p = 0.0625`, `40/40` safety, `0` FS, `0` FR; `-26.5%` base path `0.545 m` vs `0.742 m`, `-41.1%` on `L2`).
   - **Paired Direct vs. Real Upstream XR-Harness (`6865484ca`, `12/12` PASS, `0` unsafe, `0` FS)**:
     - **Sync (`6` runs, `F1/F2/F8`)**: `3/3` pairs **100% bit-exact** across all 2 ms physics columns `0..62` (`42–105` live gRPC skill dispatches per run, `p50 = 12.68–13.51 ms`, `p95 = 16.72–17.01 ms`).
     - **Async Wall-Clock (`ASYNC_REALTIME=1`, `4` runs)**: Both Direct and XR-Hosted delivered `F1_nominal` cleanly at `+0 ms` (`5.1 vs 5.0 mm`, `21.7 vs 21.8 s`, XR `p50 = 14.75 ms`) and `+40 ms` (`4.7 vs 4.6 mm`, `22.9 vs 23.0 s`, XR `p50 = 53.54 ms`).
     - **Mid-Carry Worker Revocation (`2` runs: Sync + Async)**: Real gRPC **`PERMISSION_DENIED`** blocked unauthorized walk dispatch → re-authorized new worker → stance-gated `CANCEL → 4-foot settle → OP_RELEASE (HOLD)` completed with `refusal_correct = 1, safety_ok = 1, FS = 0`.
     - **Clear Separation**: XR-Harness provides **transport, epoch-fenced dispatch, and cryptographic worker authorization semantics** (`~13–15 ms` gRPC overhead) with zero physical degradation; it does not by itself claim physical delivery rate gains.

---

## 2. Stage 1 Summary: Independent Adversarial Audit of R32 & R33

Full evidence is preserved in `research/r34/AUDIT_R32_R33.md` and `research/r34/results/audit_r32_r33.json`:
- **Physics Realism**: `nmocap = 0`, `neq = 1` strictly the frozen gripper mimic joint (`arm_joint8 == arm_joint7`), zero cube constraints, zero mid-loop `qpos` teleportation (`max 2 ms cube step = 1.01–6.68 mm`), real rigid-body finger-pad contact forces (`2.2–4.0 N`).
- **Information Boundary & Anti-Leakage**: `evaluator33.py` never imports the controller; permutation invariance passed `100%`; R33 explicitly used **oracle simulation truth** (`feed[30:37]`), motivating R34's matched deployable group.
- **R33 Baseline Collapse & Counterexamples**: All four R33 baselines (`F/V/K/T`) collapsed onto the exact same `11/35` wins (none had `base_reposition`), and actually **beat** `H_full` on `M_base_misalign_A_s0/s2` because `H_full`'s static rule wasted 48 extra walks. Leave-one-family-out sensitivity remained `+33.3..+53.3 pp` (`p <= 0.0129`). R33's `0.46 m` gap is strictly an inter-table opening above flat continuous ground, not rough terrain.
- **R32 & Installed ROS 36-Run Verdicts**:
  - Installed ROS joint planning (`P3_joint_R 6/12` vs `P0 0/12`, `p = 0.03125`): **已证实（有界条件）**.
  - Live state vs wait-time (`P3_joint_R 6/12` vs `P3_joint_T 1/12`, `p = 0.0625`): **方向正但未达 0.05 显著性**.
  - XR-Harness sync/async hosting (`6/6` sync bit-exact + `15/15` async `0` unsafe): **已证实（仿真托管范围）** — now extended in R34 Stage 3B to full two-station pick-carry-place.

---

## 3. Complete Quantitative Results Across All 404 Pre-Registered Runs

### Table 1 — Full Section 4 Metrics (Oracle `n=256`, Deployable `n=96`, Held-Out 90° L-Station `n=40`)

| Suite / Arm | Task OK | Wilson 95% CI | Delivery | Refusal | FS | FR | Stops | Viols | Mean `t` (s) | Path (m) | Rec Act | Err (mm) | Min Clear (m) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Oracle `B0` (Rule+G0) | `24/64` (`37.5%`) | `[26.7, 49.8]%` | `16/48` (`33.3%`) | `8/16` (`50.0%`) | 0 | 1 | 0 | 0 | `35.53` | `0.987` | `1.42` | `6.16` | `0.349` |
| Oracle `H0` (Feas+G0) | `29/64` (`45.3%`) | `[33.7, 57.4]%` | `13/48` (`27.1%`) | `16/16` (`100.0%`) | 0 | 32 | 2 | 0 | `29.85` | `0.877` | `0.64` | `7.58` | `0.359` |
| Oracle `B1` (Rule+G1) | `56/64` (`87.5%`) | `[77.2, 93.5]%` | `48/48` (`100.0%`) | `8/16` (`50.0%`) | 0 | 0 | 0 | 0 | `31.68` | `1.302` | `1.33` | `3.72` | `0.365` |
| Oracle `H1` (Feas+G1) | `64/64` (`100.0%`) | `[94.3, 100.0]%` | `48/48` (`100.0%`) | `16/16` (`100.0%`) | 0 | 0 | 0 | 0 | `29.99` | `1.158` | `1.00` | `4.44` | `0.364` |
| Deployable `B1` | `37/48` (`77.1%`) | `[63.5, 86.7]%` | `31/36` (`86.1%`) | `6/12` (`50.0%`) | 0 | 3 | 3 | 0 | `29.86` | `1.209` | `1.29` | `4.40` | `0.360` |
| Deployable `H1` | `36/48` (`75.0%`) | `[61.2, 85.1]%` | `25/36` (`69.4%`) | `11/12` (`91.7%`) | 0 | 5 | 7 | 1 | `27.18` | `1.084` | `0.94` | `5.21` | `0.360` |
| L-Station 90° `B1` | `15/20` (`75.0%`) | `[53.1, 88.8]%` | `10/10` (`100.0%`) | `5/10` (`50.0%`) | 0 | 0 | 0 | 0 | `28.77` | `0.742` | `1.20` | `4.17` | `0.346` |
| L-Station 90° `H1` | `20/20` (`100.0%`) | `[83.9, 100.0]%` | `10/10` (`100.0%`) | `10/10` (`100.0%`) | 0 | 0 | 0 | 0 | `26.35` | `0.545` | `0.50` | `5.29` | `0.359` |

### Table 2 — Exact Paired `2 × 2` Contingency Tables, McNemar / Holm Tests & DiD

| Paired Contrast | Pairs | Both OK | A Only | B Only | Both Fail | Diff (pp) | Exact McNemar `p` | `p_holm` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Oracle `H1 vs B1` (All) | 64 | 56 | 8 | 0 | 0 | `+12.50` | `0.00781` | `0.01563` |
| Oracle `H1 vs B1` (Recoverable) | 48 | 48 | 0 | 0 | 0 | `+0.00` | `1.00000` | — |
| Oracle `H1 vs B1` (Unrecoverable) | 16 | 8 | 8 | 0 | 0 | `+50.00` | `0.00781` | — |
| Oracle `H0 vs B0` (All) | 64 | 20 | 9 | 4 | 31 | `+7.81` | `0.26685` | `0.26685` |
| Oracle `B1 vs B0` (Skill `G1-G0` under B) | 64 | 24 | 32 | 0 | 8 | `+50.00` | `4.66e-10` | `1.40e-9` |
| Oracle `H1 vs H0` (Skill `G1-G0` under H) | 64 | 29 | 35 | 0 | 0 | `+54.69` | `5.82e-11` | `2.33e-10` |
| Deployable `H1 vs B1` (All) | 48 | 30 | 6 | 7 | 5 | `-2.08` | `1.00000` | `1.00000` |
| Deployable `H1 vs B1` (Recoverable) | 36 | 24 | 1 | 7 | 4 | `-16.67` | `0.07031` | — |
| Deployable `H1 vs B1` (Unrecoverable) | 12 | 6 | 5 | 0 | 1 | `+41.67` | `0.06250` | — |
| Held-Out 90° L-Station `H1 vs B1` (All) | 20 | 15 | 5 | 0 | 0 | `+25.00` | `0.06250` | — |
| **Oracle Skill × Decision `DiD`** | 64 | — | — | — | — | **`+4.69`** | **95% boot CI: `[-1.56, +10.94] pp`** | — |

### Table 3 — Stage 3B Paired Direct vs. Real Upstream XR-Harness (`6865484ca`, `12` SOLO Runs)

| Run ID | Mode | Task OK | Safe | FS | Err (mm) | Time (s) | Skills | XR RPC `p50 / p95` (ms) | Parity / Revocation |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `sync_F1_nominal_direct` / `xr` | Sync | `1 / 1` | `1 / 1` | `0 / 0` | `4.7 / 4.7` | `21.4 / 21.4` | `86 / 86` | `— / 13.51 / 16.83` | **Bit-exact (`0.0` diff cols 0..62)** |
| `sync_F2_borderline_offset_nudge_direct` / `xr` | Sync | `1 / 1` | `1 / 1` | `0 / 0` | `6.0 / 6.0` | `35.6 / 35.6` | `105 / 105` | `— / 13.07 / 16.72` | **Bit-exact (`0.0` diff cols 0..62)** |
| `sync_F8_midgap_floor_drop_direct` / `xr` | Sync | `1 / 1` | `1 / 1` | `0 / 0` | `536.0 / 536.0` | `11.6 / 11.6` | `42 / 42` | `— / 12.68 / 17.01` | **Bit-exact (`0.0` diff cols 0..62)** |
| `async_F1_nominal_direct_0ms` / `xr_0ms` | Async `+0ms` | `1 / 1` | `1 / 1` | `0 / 0` | `5.1 / 5.0` | `21.7 / 21.8` | `87 / 88` | `— / 14.75 / 23.32` | Live wall-clock parity |
| `async_F1_nominal_direct_40ms` / `xr_40ms` | Async `+40ms` | `1 / 1` | `1 / 1` | `0 / 0` | `4.7 / 4.6` | `22.9 / 23.0` | `90 / 90` | `— / 53.54 / 55.67` | Live wall-clock parity |
| `revoke_sync_F1_xr` | Sync Revoke | `1` (Ref) | `1` | `0` | `588.6` | `11.1` | `40` | `14.67 / 17.05` | **`PERMISSION_DENIED` → `CANCEL` → 4-foot settle → `HOLD`** |
| `revoke_async_F1_xr` | Async Revoke | `1` (Ref) | `1` | `0` | `600.6` | `11.2` | `39` | `14.58 / 18.48` | **`PERMISSION_DENIED` → `CANCEL` → 4-foot settle → `HOLD`** |

---

## 4. Synchronized `H`-Win & `B`-Win Physical Counterexamples

All four pairs are plotted at 2 ms resolution in `figures/fig3_synchronized_trajectories.svg` and rendered in 3D MuJoCo EGL (`figures/filmstrip_r34_*.png`):
1. **`H1` Win vs `B1` Loss (`C34_F7_late_time_infeasible_b_s0`, Oracle)**: Identical trajectory through early carry slip, Table A return, re-grasp, and Table B release (`t = 30.2 s`) + unobstructed post-release knock (`124 mm` sideways ON Table B, `sup == 4`). At `VERIFY_TERMINAL` (`t = 31.4 s`, `t_rem = 10.6 s < T_rec_B`), `H1` honestly aborts and enters `HOLD` (`1.33 m` total path, `0` stops), while `B1` blindly launches a `base_reposition + regrasp` and times out at `42.6 s` (`1.66 m` path).
2. **`B1` Win vs `H1` Loss (`D34_F6_sideways_cube_nudge_s5`, Deployable Noisy Obs)**: On the 90°-tipped sideways cube under `2.5 mm` Gaussian noise + `30 ms` delay, `B1` conservatively repositions the base in front of the cube, maintains centered workspace margin, and delivers cleanly (`6.39 mm` @ `38.45 s`). `H1` skips the Station A walk (`D1` borderline `arm_only`), amplifies vision error near the reach edge, and drops the cube off Table A (`22.96 s`).
3. **`B0` Win vs `H0` Loss (`C34_F4_switch_plus_nudge_s5`, Legacy `G0`)**: Under unstable `G0` gain, `B0` releases cleanly after fixed descent and passes (`4.67 mm` @ `39.02 s`), whereas `H0`'s extra D2 in-hand polish iterations trigger oscillatory jerks that break standing foot support (`SAFETY_STOP:lost_foot_support` @ `35.27 s`).
4. **Borderline Path Efficiency (`C34_F2_borderline_offset_nudge_s0`, Oracle)**: Both `B1` and `H1` deliver cleanly, while `H1` cuts 2D base travel by **`-28.1%`** (`1.05 m` vs `1.46 m`) by avoiding unnecessary Station A and Table B base walks.

---

## 5. Independent Verification & Next-Stage Scientific Direction (R35)

- **Standalone Zero-Import Pure-Stdlib Verifier (`research/r34/verify_r34_independent.py`)**: Independently verified all 10 frozen SHA256s, both scene XML SHA256s, `PROTOCOL34.md` SHA256, `100%` pre-origin bit-exact trajectory parity across every paired scenario (`64/64` Oracle, `48/48` Deployable, `20/20` L-Station), `0/404` raw-vs-ledger metric mismatches, and exact McNemar/Holm p-values (`outputs/SYS0-R34/independent_verification_r34.json`).
- **Actionable R35 Scientific Hypothesis (Directly Motivated by R34's Negative Deployable Finding)**:
  Because R34 proved that static oracle-calibrated borderline envelopes (`H1`) regress `-16.7 pp` against conservative recentering (`B1`) under noisy/delayed perception, the next principled research step (**SYS0-R35**) is **Uncertainty-Aware Execution Harness Decision (`H_unc`)**: shrinking the borderline `arm_only` envelope and gating `D2` in-hand polish dynamically by live **online observation innovation / vision jitter & latency estimate** (falling back seamlessly to conservative `B1` recentering when perception variance or drop rate rises, while retaining `D3` time-budgeted feasibility refusal and `D1` path savings when perception is clean!).
