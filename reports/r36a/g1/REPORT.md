# R36-A G1 Report (v2): Pure Local H2 Selector, Exact Historical Replay & A3 Read-Only Audit

**Stage**: `R36-G1` (CPU / Offline Read-Only Only) · **New Simulation Starts**: **`0`** · **Physical Authorized**: **`0`**  
**Contract Version**: `2` (`rua.r36.selector_contract.v2`) · **Parent G0 SHA**: `ccff4b01fd915f930f1a6473ce95b8f4941cc1c0` · **Main Gate**: `041a27f22999d2f000b165526c8cb35815063980`  
**First Failed Case**: `none` · **A3 Endpoint Flips**: `0`

---

## 1. R35-A3 Errata & Strict Read-Only Raw Archive Verification (`a3_readonly.csv`)

- **Mandatory Errata (Retraction of Premature-Refusal Phrasing)**: We formally withdraw the earlier summary phrasing that the two A3 states (`T1S2_03` at `11.72 s`, `T1S2_05` at `11.78 s`) were *"mis-refused by H1"*. Frozen `research/r34/policies34.py` uses `10.8 s` on in-domain Table B states and **already permitted ARM recovery on both states** (`orig_H1 == ARM`, `2/2` physical delivery). What A3 actually shows is that forced `BASE` also achieved 42 s physical delivery (`10.000 s`, `10.838 s`, `cred = 0/2`) on those two in-domain states, refuting `15.5 s` as a universal BASE physical lower bound across all geometries, without observing H1 refusal or identifying out-of-domain premature refusal. The three out-of-domain A2-CF BASE failures (`0/3`) remain intact.
- **Hardened Raw Stream Audit (`audit_a3_readonly.py`)**:
  - Synthetic counterexamples from `G0_PROBES.md`: `normal = pass`, `gap = fail`, `ref = fail`, `ghost = fail`.
  - Live 8-cell A3 host archive (`8/8` pass): `4400/4400` continuous ticks, `0` deleted empty ticks, exact 52d/12d alignment (`sim_t_max_err = 0.0 s`), **100% bidirectional 1-to-1 bijection** between non-NOOP proposals and `events.csv`, `max_param_err <= 5e-12`, and **100% first-drive actuation** (`submit`, `walk`, `grip`) verified against `ticks.bin` / `states.bin`.
  - T1-S2 screen archive prefix comparison (`T1S2_03`: `20830` state rows / `8332` tick rows / `127` events / `3028` stream rows; `T1S2_05`: `20930` / `8372` / `123` / `3022`): **8/8 exact** across all 63 deterministic state columns and 23 deterministic tick columns (wall-clock solve columns `states[63]` and `ticks[3]` explicitly excluded as non-physics timing fields; full file SHA-256 read manifest in `a3_screen_manifest.json`).

---

## 2. Pure Selector v2 & 10/10 Frozen B1/H1 FX01-FX05 Parity (`inputs.json` / `expected.json`)

- **Codex Import Dependencies (Zero External Packages, Pure Stdlib)**:
  - `research/r36a/g1/contract_v2.py`: `9b5f214cec0d910fbe9f9c1ce7edd496fd490cf9e27fb657e65b439d540e97b5`
  - `research/r36a/g1/selector_h2_v2.py`: `2e58491096795ead520936aed01c62a668ed46299c874067f41d98b194bd85bd`
- **Pure Exports**: `select`, `select_h2_full`, `select_h2_d2_only`, `select_h2_d3_only` (no closures, no defaults, no kwdefaults; all delegate to one single decision core; `B1`/`H1` come strictly from frozen `EqualSkillDecisionController`).

| Fixture | Policy | Tick0 Phase After | Tick0 Op | First Non-Empty Tick | First Op | CID | Epoch | Params |
|---|---|---|---:|---:|---|---:|---:|---|
| `FX01` | `B1` | `DESCEND_PLACE` | `MOVE_ARM` | `2628` | `MOVE_ARM` | `1005` | `1` | `{"ref_xyz":[0.014,-0.00265,-0.02146],"dur_s":0.45}` |
| `FX01` | `H1` | `DESCEND_PLACE` | `MOVE_ARM` | `2628` | `MOVE_ARM` | `1005` | `1` | `{"ref_xyz":[0.014,-0.00265,-0.02146],"dur_s":0.45}` |
| `FX02` | `B1` | `DESCEND_PLACE` | `MOVE_ARM` | `2049` | `MOVE_ARM` | `1003` | `1` | `{"ref_xyz":[0.014,0.0106,-0.008845],"dur_s":0.45}` |
| `FX02` | `H1` | `RELEASE` | `NOOP` | `2050` | `GRIP` | `1003` | `1` | `{"grip_m":0.044}` |
| `FX03` | `B1` | `RELEASE` | `NOOP` | `2301` | `GRIP` | `1004` | `1` | `{"grip_m":0.044}` |
| `FX03` | `H1` | `RELEASE` | `NOOP` | `2301` | `GRIP` | `1004` | `1` | `{"grip_m":0.044}` |
| `FX04` | `B1` | `WALK_EXEC` | `NOOP` | `2741` | `WALK` | `1011` | `2` | `{"vx":-0.145,"vy":0.0,"wyaw":0.0,"dur_s":0.28}` |
| `FX04` | `H1` | `REGRASP_B_OPEN` | `NOOP` | `2741` | `GRIP` | `1011` | `2` | `{"grip_m":0.044}` |
| `FX05` | `B1` | `WALK_EXEC` | `NOOP` | `3001` | `WALK` | `1013` | `2` | `{"vx":-0.145,"vy":0.0,"wyaw":0.0,"dur_s":0.28}` |
| `FX05` | `H1` | `ABORTED` | `OP_RELEASE` | `3000` | `OP_RELEASE` | `1013` | `2` | `{}` |

---

## 3. Exact Historical R34 Deployable Reconstruction & Two-Sided First-Difference Audit (`first_differences.csv`)

- **Exact Frozen H1 Reconstruction Proof**: **`47/47`** post-origin `confirm34_deployable` H1 runs reconstructed bit-for-bit identically purely from `states.bin` + `ticks.bin` + `events.csv` + `markers.csv` + `DeployableObsFilter(obs_seed)` (exact `trace`, exact `decisions`, `0` packet mismatches, payload error `< 1e-6`). The sole remaining run (`D34_F4_switch_plus_nudge_s5_H1`) safety-stopped before `origin` (`pre_origin_safety_stop`, `0` agent ticks).
- **Strict Truncation**: Every alternative policy (`H2_D2_only`, `H2_D3_only`, `H2_full`) stops at its **first differing action**; historical closed-loop outcomes are NEVER assigned to diverging alternatives.
- **36 Recoverable Tasks (`H2_full` Summary)**: `Class 1 (H1 FAIL, changed before failure) = 4`, `Class 1 (H1 FAIL, no diff) = 6`, `Pre-origin stop = 1`, `Class 2 (H1 WIN, action changed / regression risk!) = 18`, `Class 2 (H1 WIN, zero diff) = 7`. (`H2_D3_only` produced `0` divergences on the historical R34 prefixes because D2 had already determined the D3 arrival time and margins.)

### 3.1 Class 1: Historical H1 Failures (Potential Rescues vs. Honest No-Diff / G0 Correction)

| Run | Historical Failure | Fail Tick | First Diff Tick (`H2_full`) | H1 -> H2 Action | Reason | Timing vs Failure |
|---|---|---:|---:|---|---|---|
| `D34_F3_far_misalign_A_gust_s0_H1` | `DESCEND_PLACE / stop` | `2713` | `2538` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_1.67mm_st6_18` | `before_failure_by_175_ticks` |
| `D34_F3_far_misalign_A_gust_s1_H1` | `ABORTED / unrecoverable_time_infeasible_b` | `2769` | `2288` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_0.48mm_st6_28` | `before_failure_by_481_ticks` |
| `D34_F4_switch_plus_nudge_s0_H1` | `RETRACT / stop` | `3357` | `3064` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_1.15mm_st6_28` | `before_failure_by_293_ticks` |
| `D34_F6_sideways_cube_nudge_s1_H1` | `DESCEND_PLACE / stop` | `3930` | `3706` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_0.60mm_st6_35` | `before_failure_by_224_ticks` |
| `D34_F1_nominal_s0_H1` | `DESCEND_GRASP / stop` | `597` | `—` | `— -> identical` | `—` | `no_divergence` |
| `D34_F3_far_misalign_A_gust_s3_H1` | `ABORTED / unrecoverable_drop_off_table` | `3226` | `—` | `— -> identical` | `—` | `no_divergence` |
| `D34_F3_far_misalign_A_gust_s4_H1` | `ABORTED / unrecoverable_time_infeasible_b` | `2928` | `—` | `— -> identical` | `—` | `no_divergence` |
| `D34_F5_carry_slip_table_a_s1_H1` | `DESCEND_GRASP / stop` | `581` | `—` | `— -> identical` | `—` | `no_divergence` |
| `D34_F6_sideways_cube_nudge_s3_H1` | `ABORTED / unrecoverable_drop_off_table` | `2135` | `—` | `— -> identical` | `—` | `no_divergence` |
| `D34_F6_sideways_cube_nudge_s5_H1` | `ABORTED / unrecoverable_floor_drop` | `2189` | `—` | `— -> identical` | `—` | `no_divergence` |

- **Honest Self-Correction on `D34_F6_sideways_cube_nudge_s5_H1`**: Under exact tick-by-tick reconstructed noisy vision, at `tk = 2049` the cube already had **9 consecutive distinct stable B-support sources** (`obj_spd = 4.8 mm/s` noisy / `2 mm/s` true); the floor drop occurred 93 ticks later from the post-release `-1.24 N` `release_b` wrench (`tk = 2142`). G0's simplified replay misdiagnosed `F6 s5`; `H2 v2` honestly produces **zero difference** on `F6 s5`, while finding a genuine pre-failure vertical-stall divergence on **`F6 s1`** (`tk = 3706`, `224` ticks before `SAFETY_STOP:lost_foot_support` at `tk = 3930`) as well as **`F3 s0/s1`** and **`F4 s0`** (on `F3 s4`, random 5% vision drops broke the strict 6-consecutive-source streak at `tk=2444/2492/2535` and `xy_err=9.20 mm > 9.0 mm` at `tk=2582`, honestly yielding zero divergence without post-hoc threshold tuning).

### 3.2 Class 2: Historical H1 Wins Where H2 Changes an Action (Explicit Regression Risk)

| Run | First Diff Tick (`H2_full`) | H1 -> H2 Action | Reason | Potential Risk to Existing H1 Win |
|---|---:|---|---|---|
| `D34_F1_nominal_s2_H1` | `1839` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_2_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F1_nominal_s4_H1` | `1978` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_1_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F2_borderline_offset_nudge_s0_H1` | `3547` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_0.85mm_st6_61` | Releases ~0.45-2.25 s earlier at ee_z 537-540 mm instead of continuing down to 536.6 mm |
| `D34_F2_borderline_offset_nudge_s1_H1` | `3565` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_1.21mm_st6_14` | Releases ~0.45-2.25 s earlier at ee_z 537-540 mm instead of continuing down to 536.6 mm |
| `D34_F2_borderline_offset_nudge_s2_H1` | `2144` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_1.19mm_st6_37` | Releases ~0.45-2.25 s earlier at ee_z 537-540 mm instead of continuing down to 536.6 mm |
| `D34_F2_borderline_offset_nudge_s3_H1` | `3375` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_1_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F2_borderline_offset_nudge_s4_H1` | `2152` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_4_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F3_far_misalign_A_gust_s2_H1` | `2237` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_1.59mm_st6_41` | Releases ~0.45-2.25 s earlier at ee_z 537-540 mm instead of continuing down to 536.6 mm |
| `D34_F3_far_misalign_A_gust_s5_H1` | `2303` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_0_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F4_switch_plus_nudge_s1_H1` | `2960` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_2_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F4_switch_plus_nudge_s3_H1` | `3172` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_5_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F5_carry_slip_table_a_s0_H1` | `2801` | `RELEASE -> WAIT` | `d2_wait_stale_vision_rep_age_1` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F5_carry_slip_table_a_s2_H1` | `2943` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_1_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F5_carry_slip_table_a_s3_H1` | `2899` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_0_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |
| `D34_F5_carry_slip_table_a_s4_H1` | `3085` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_0.33mm_st6_19` | Releases ~0.45-2.25 s earlier at ee_z 537-540 mm instead of continuing down to 536.6 mm |
| `D34_F5_carry_slip_table_a_s5_H1` | `3089` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_0.55mm_st6_21` | Releases ~0.45-2.25 s earlier at ee_z 537-540 mm instead of continuing down to 536.6 mm |
| `D34_F6_sideways_cube_nudge_s2_H1` | `3406` | `POLISH -> RELEASE` | `d2_early_release_vertical_stall_dz_0.67mm_st6_35` | Releases ~0.45-2.25 s earlier at ee_z 537-540 mm instead of continuing down to 536.6 mm |
| `D34_F6_sideways_cube_nudge_s4_H1` | `3364` | `RELEASE -> WAIT` | `d2_wait_contact_settle_st6_3_of_6` | Delays release by bounded settle/stale wait (<=18 ticks / <=0.18 s); tight-margin risk (notably F3 s5) |

---

## 4. A2-CF (7 States) & A3 (2 States) Geometry Sensitivity (`age_sweep.csv`)

- **Separation of Nominal Lag (`3+0`) vs. Consecutive Drops (`3+1/2/5`)**:
  - Legacy G0 contracted `H_ARM_BORDER_DY` on nominal lag (`age = 3`), degrading `A2C_04` and `A2C_13` (`ARM` wins; `A2C_13 BASE` failed!) into `BASE` / `HOLD`, while optimistically sending `A2C_01`, `A2C_07`, `A2C_22` into `BASE` (all `0/3` failures in A2-CF).
  - **v2 at nominal `3+0` (and `3+1`, `3+2`)**: preserves `ARM` on ALL 4 in-domain A2-CF wins (`03, 04, 13, 21`) and both A3 states (`T1S2_03, T1S2_05`), and preserves `HOLD` on ALL 3 out-of-domain A2-CF BASE failures (`01, 07, 22`).
  - **v2 under 5 consecutive dropped frames (`3+5`, `shrink = 20 mm`, `extra_t = +0.50 s`)**: `A2C_04` (`dy = +0.1504 m`) and `A2C_13` (`dy = +0.1531 m`) contract outside `eff_dy = 0.145 m` and fall back to `HOLD`, explicitly quantifying the severe consecutive-drop loss risk on borderline ARM states.
  - **Claim budget role**: `t_retract_verify_diag_s = 2.15 s` is reported strictly as **`diagnostic_only`**; D3 optimizes solely for the primary 42 s safe physical delivery endpoint.

---

## 5. Revised T1-S2 Contact Segmentation (`t1_s2_contact_v2.csv`) & Falsifiable PILOT32 Predictions

- **Contact Proxy Discipline**: `t1_s2_contact_v2.csv` anchors strictly on actual `open_grip_k`, `pad_off_k`, `force_start_k..force_end_k`, `table_retouch_k`, passive `passive_pad_recontact_k` (bounded before next active close), and `next_active_close_k`/`relift_free_z580_k` (populated for A3 `T1S2_03/05_ARM`, `NA` for prefix-only rows). TCP-to-cube-center distances are explicitly labeled `*_proxy_mm`, `states[:, 60]` integral is strictly labeled `pad_normal_force_integral_Ns` (NOT Y-impulse), and unarchived surface clearance / force vector / per-body contacts / table normal force are explicitly `NA:not_archived_in_states_bin`.
- **Falsifiable Predictions for Future `PILOT32` (Currently `0` Physical Runs Authorized)**:
  1. On `standard` strata (`F1`, `F2`, `16` blocks), baseline `H1` already has high physical delivery; `H2` is predicted to yield **near-zero net physical gain** (`delta in [-1, +1]` out of 16), serving primarily as a non-regression test against settle-wait/early-release trade-offs.
  2. On `challenge` strata (`F3`, `F4`, `F6`, `SL`, `16` blocks), `H2`'s main falsifiable mechanism is **D2 vertical-stall early release** cutting 1.8–2.25 s of futile table-push iterations before `lost_foot_support` / `table_collision` stops or D3 time-refusals (`F3`, `F4`, `F6`), predicting **`+1` to `+4` net rescued physical deliveries** over `H1/R0` (`00`) if stall-releases do not induce offsetting slip/drop regressions; a `0` or negative delta directly falsifies the stall-rescue hypothesis.
  3. `H2_D3_only` alone is predicted to have **smaller isolated impact (`0` to `+1`)** than `H2_D2_only`, because most historical D3 refusals on `F3` were preceded by D2 time waste.

---

## 6. Standalone Verification & Original Missing Items

- **Pure-stdlib one-command verification**: `python3 -I -B research/r36a/g1/verify_r36a_g1.py`
- **Rebuild from host archives (CPU-only, 0 physics runs)**: `uv run --locked python research/r36a/g1/build_r36a_g1.py`
- **Original Missing Items (Explicitly Marked `NA`)**: `D34_F4_switch_plus_nudge_s5_H1` pre-origin safety stop (`0` post-origin ticks); `states.bin` lacks surface-to-surface clearance, contact force vector direction, per-body contact breakdown, and separate table normal force; `states[63]` and `ticks[3]` are wall-clock solve durations excluded from deterministic prefix equality.
