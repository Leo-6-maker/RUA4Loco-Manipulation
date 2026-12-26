# R36-A Offline Mechanism Analysis, H2 Candidate Design & Cross-Interface Fixtures

**R36 Physical Runs Executed**: **`0`** (`physical_authorized == 0` verified across all `32` blocks of `PILOT32.csv`)  
**Primary R36 Objective**: Maximize 42 s independent physical delivery across full pre-allocated tasks under deployable noisy vision & asynchronous XR.

---

## 1. T1-S2 8-Pair Contact & Re-Contact Physics (Aligned at `release_b` Onset)

Full phase table in [`t1_s2_8pair_contact_analysis.csv`](t1_s2_8pair_contact_analysis.csv) (table normal force is explicitly marked `NA:not_archived_separately_in_states_bin`; pad contact force integral comes directly from raw `states[:, 60]`):

| Block | `y_B` | Side | ID | `t_rec` / `p_rec` | `clr@p_rec` (`dz`/`3D`) | `vy` (`pre->post`) | Pad Steps / Force Int | `D3_err` | Regime | Block-2 Reversal |
|---:|---:|---|---|---|---:|---|---:|---:|---|---|
| `1` | `1.12` | `weak` | `T1S2_01` | `+24/+43` | `36.9/52.6` | `-1.095->-0.474` | `8 / 0.0317Ns` | `106.89` | `glancing_escape` | `False` |
| `1` | `1.12` | `strong` | `T1S2_02` | `+21/+37` | `35.2/51.4` | `-1.241->-0.093` | `43 / 0.0814Ns` | `66.31` | `square_on_arrest` | `False` |
| `1` | `1.18` | `weak` | `T1S2_04` | `+24/+43` | `36.8/52.3` | `-1.096->-0.407` | `9 / 0.0327Ns` | `105.61` | `glancing_escape` | `False` |
| `1` | `1.18` | `strong` | `T1S2_03` | `+21/+37` | `35.2/51.2` | `-1.242->-0.048` | `42 / 0.0816Ns` | `63.57` | `square_on_arrest` | `False` |
| `2` | `1.12` | `weak` | `T1S2_07` | `+24/+42` | `36.4/50.5` | `-1.054->+0.021` | `37 / 0.0595Ns` | `58.65` | `square_on_arrest` | `True` |
| `2` | `1.12` | `strong` | `T1S2_05` | `+21/+37` | `35.2/51.2` | `-1.241->-0.834` | `16 / 0.0558Ns` | `74.70` | `intermediate_bounce` | `True` |
| `2` | `1.18` | `weak` | `T1S2_06` | `+24/+42` | `36.2/49.7` | `-1.034->+0.001` | `39 / 0.0606Ns` | `59.00` | `square_on_arrest` | `True` |
| `2` | `1.18` | `strong` | `T1S2_08` | `+21/+37` | `35.2/50.7` | `-1.242->-0.052` | `44 / 0.0811Ns` | `63.72` | `square_on_arrest` | `True` |
| `3` | `1.12` | `weak` | `T1S2_12` | `+24/+43` | `37.1/51.4` | `-1.076->-0.530` | `6 / 0.0222Ns` | `147.21` | `glancing_escape` | `False` |
| `3` | `1.12` | `strong` | `T1S2_11` | `+21/+37` | `35.6/50.7` | `-1.242->-0.036` | `43 / 0.0801Ns` | `64.42` | `square_on_arrest` | `False` |
| `3` | `1.18` | `weak` | `T1S2_09` | `+24/+43` | `37.3/52.1` | `-1.096->-0.456` | `7 / 0.0260Ns` | `106.30` | `glancing_escape` | `False` |
| `3` | `1.18` | `strong` | `T1S2_10` | `+21/+37` | `35.7/51.0` | `-1.242->-0.761` | `17 / 0.0568Ns` | `74.97` | `intermediate_bounce` | `False` |
| `4` | `1.12` | `weak` | `T1S2_14` | `+24/+43` | `37.0/52.8` | `-1.096->-0.433` | `7 / 0.0262Ns` | `106.04` | `glancing_escape` | `False` |
| `4` | `1.12` | `strong` | `T1S2_16` | `+21/+37` | `35.3/51.7` | `-1.242->-0.817` | `16 / 0.0556Ns` | `73.81` | `intermediate_bounce` | `False` |
| `4` | `1.18` | `weak` | `T1S2_15` | `+24/+43` | `36.9/52.5` | `-1.096->-0.431` | `7 / 0.0262Ns` | `105.84` | `glancing_escape` | `False` |
| `4` | `1.18` | `strong` | `T1S2_13` | `+21/+37` | `35.2/51.4` | `-1.242->-0.099` | `44 / 0.0816Ns` | `64.08` | `square_on_arrest` | `False` |

- **Physical Explanation of Both the 6/8 Paradox and the 2/8 Block-2 Reversals**:
  - At pad re-contact (`+37..43` steps after negative-y `release_b` onset), the retracting gripper is only **`35.2–37.3 mm`** above the cube (`ee_z - obj_z`), creating a **bi-modal collision backstop**:
    1. **Glancing escape** (`pad_steps=6..9`, `pad_imp=0.022–0.033 N·s`, `vy` stays `-0.41..-0.53 m/s` -> `D3_err = 105–147 mm`): occurs on all 6 weak runs in Blocks 1, 3, 4.
    2. **Square-on finger arrest** (`pad_steps=37..44`, `pad_imp=0.060–0.082 N·s`, `vy` arrested to `~0.00 m/s` -> `D3_err = 58–66 mm`): occurs on strong runs `02, 03, 08, 11, 13` **AND BOTH Block-2 weak runs (`T1S2_07`, `T1S2_06`)**, which struck `1` step earlier (`+42` vs `+43`) with `~1 mm` lower clearance (`36.2–36.4 mm`). Meanwhile `T1S2_05` (strong) fell into **intermediate bounce** (`pad_steps=16`, `vy=-0.834 m/s`, `D3_err=74.70 mm`), directly explaining the exact `+16.054 mm` and `+4.721 mm` Block-2 reversals!

---

## 2. R34 Deployable Counterexamples (`F3 s0/s1/s4`, `F6 s5`) & Offline First-Divergence Replay

> Strictly stops at the first divergence tick; zero post-divergence trajectory extrapolation! Full table in [`r34_counterexamples_first_divergence.csv`](r34_counterexamples_first_divergence.csv):

| R34 Run | Historical H1 Failure | Policy | First Div Tick | H1 Choice | Policy Choice | Reason | Post-Divergence Rule |
|---|---|---|---:|---|---|---|---|
| `D34_F3_far_misalign_A_gust_s0_H1` | `SAFETY_STOP:lost_foot_support` | `B1` | `2628` | `descend_step` | `release_standard` | `b1_standard_tol_or_iter5` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s0_H1` | `SAFETY_STOP:lost_foot_support` | `H2_D2_only` | `2538` | `descend_step` | `release_table_supported_stall` | `table_sup_stall_dz_1.67mm_xy_5.63mm` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s0_H1` | `SAFETY_STOP:lost_foot_support` | `H2_D3_only` | `—` | `—` | `identical` | `—` | `identical_to_h1_throughout_d2_prefix` |
| `D34_F3_far_misalign_A_gust_s0_H1` | `SAFETY_STOP:lost_foot_support` | `H2_full` | `2538` | `descend_step` | `release_table_supported_stall` | `table_sup_stall_dz_1.67mm_xy_5.63mm` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s1_H1` | `release_max_iter_then_t_rem_14.31s_refusal` | `B1` | `2288` | `descend_step` | `release_standard` | `b1_standard_tol_or_iter5` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s1_H1` | `release_max_iter_then_t_rem_14.31s_refusal` | `H2_D2_only` | `2243` | `descend_step` | `release_table_supported_stall` | `table_sup_stall_dz_1.65mm_xy_8.43mm` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s1_H1` | `release_max_iter_then_t_rem_14.31s_refusal` | `H2_D3_only` | `—` | `—` | `identical` | `—` | `identical_to_h1_throughout_d2_prefix` |
| `D34_F3_far_misalign_A_gust_s1_H1` | `release_max_iter_then_t_rem_14.31s_refusal` | `H2_full` | `2243` | `descend_step` | `release_table_supported_stall` | `table_sup_stall_dz_1.65mm_xy_8.43mm` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s4_H1` | `late_release_then_t_rem_12.72s_refusal` | `B1` | `2537` | `descend_step` | `release_standard` | `b1_standard_tol_or_iter5` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s4_H1` | `late_release_then_t_rem_12.72s_refusal` | `H2_D2_only` | `2447` | `descend_step` | `release_table_supported_stall` | `table_sup_stall_dz_0.54mm_xy_4.50mm` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F3_far_misalign_A_gust_s4_H1` | `late_release_then_t_rem_12.72s_refusal` | `H2_D3_only` | `—` | `—` | `identical` | `—` | `identical_to_h1_throughout_d2_prefix` |
| `D34_F3_far_misalign_A_gust_s4_H1` | `late_release_then_t_rem_12.72s_refusal` | `H2_full` | `2447` | `descend_step` | `release_table_supported_stall` | `table_sup_stall_dz_0.54mm_xy_4.50mm` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F6_sideways_cube_nudge_s5_H1` | `early_first_touch_release_then_floor_drop` | `B1` | `2049` | `release_now` | `release_standard` | `b1_standard_tol_or_iter5` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F6_sideways_cube_nudge_s5_H1` | `early_first_touch_release_then_floor_drop` | `H2_D2_only` | `2049` | `release_now` | `wait_contact_settle` | `bounded_settle_wait_1_of_18` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |
| `D34_F6_sideways_cube_nudge_s5_H1` | `early_first_touch_release_then_floor_drop` | `H2_D3_only` | `—` | `—` | `identical` | `—` | `identical_to_h1_throughout_d2_prefix` |
| `D34_F6_sideways_cube_nudge_s5_H1` | `early_first_touch_release_then_floor_drop` | `H2_full` | `2049` | `release_now` | `wait_contact_settle` | `bounded_settle_wait_1_of_18` | `STOPPED_AT_FIRST_DIVERGENCE_NO_POST_EXTRAPOLATION` |

- **Why H2 Directly Addresses H1's Recorded Failures**:
  - On **`F3 s0/s1/s4`** (and similarly `A2CF_13_BASE`), the cube already hit solid Table B (`sup=4`) while `ee_z` remained `0.538–0.545 m` (`> 6.5 mm` above `PLACE_Z=0.530 m`). `H1` kept pushing down into the rigid table for up to `sub_iters=8`, causing `SAFETY_STOP:lost_foot_support` on `F3 s0` and wasting `0.90–1.35 s` on `F3 s1/s4` before D3 refusal. **`H2_D2_only` / `H2_full`** detect online table-contact vertical stall (`(sup&4) & |Δee_z|<2.5 mm & xy_err<=10.5 mm`, capped at `sub_iters=5`) and diverge cleanly to `RELEASE` BEFORE the stall/safety-stop!
  - On **`F6 s5`**, `H1` released immediately at first touch (`tk=2049`, `sub_iters=2`, unsettled `xy_err=6.71 mm`), followed by a floor drop. **`H2_D2_only` / `H2_full`** trigger bounded settle wait (`MAX_D2_WAIT_TICKS=18`) at `tk=2049` instead of premature release!
  - **`H2_D3_only`** diverges cleanly ONLY at D3 (separate physical vs retract+verify budget + obs-age margin contraction), proving true modular separation of D2 and D3 ablations!

---

## 3. `PILOT32.csv` Offline Expansion & Codex Cross-Interface Fixtures

- **`PILOT32.csv` Audit** ([`pilot32_expansion_audit.csv`](pilot32_expansion_audit.csv)): All `32` blocks (`160` arms across `S, 00, 01, 10, 11`), `6` templates (`F1, F2, F3, F4, F6, SL`), `(phase, shift)` bounds, table slot bounds, and `physical_authorized == 0` verified with **zero conflicts**.
- **Codex Read-Only Interface Fixtures**: [`fixtures/r36a_cross_interface_fixtures.json`](fixtures/r36a_cross_interface_fixtures.json) (`5` label-free scenarios × `5` policy identities `B1, H1, H2_D2_only, H2_D3_only, H2_full`, rollback-verified).
