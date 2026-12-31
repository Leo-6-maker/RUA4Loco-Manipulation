# SYS0-R35-A Errata v2 (Auto-Generated From Verified CSV Tables)

**Audit Basis**: `origin/main` `b3763674f077208a6e34db5df762e8b18a51eb81` (`reports/SYS0_R35_FOLLOWUP_REVIEW.md`, `reports/audit_r35/A1_body_frame.csv`, `docs/plans/R35A_SCREEN.md`)  
**Generation Rule**: Rendered programmatically from [`a2_historical_body_frame.csv`](a2_historical_body_frame.csv), [`unrounded_paths_and_hold_z.csv`](unrounded_paths_and_hold_z.csv), [`fsm_snapshot_audit.csv`](fsm_snapshot_audit.csv), and [`rescore_v3.csv`](rescore_v3.csv). All prior G2 originals and `reports/r35a/REPORT_ERRATA.md` remain preserved untouched.

---

## 1. Body-Frame Coordinate Alignment & Withdrawal of `F3 s5` Noise Claim (`a2_historical_body_frame.csv`)

> [!IMPORTANT]
> **Retraction**: The prior statement in `A2_HISTORICAL_AUDIT.md` claiming deployable observation noise pushed `D34 F3 s5 B1` `+10.3 mm` across H1's `165 mm` threshold is **WITHDRAWN**. That earlier script erroneously compared world-frame `obj_y - base_y = 157.70 mm` against body-frame `logged_obs_abs_dy = 168.0 mm`. Applying the controller's exact world-to-body rotation `(dx*cos(psi) + dy*sin(psi), -dx*sin(psi) + dy*cos(psi))` yields **`true_body_dy_signed = +168.036 mm`** (already outside H1's `165 mm` envelope, while B1's static threshold is `95 mm` and D3 uses position-based time budget!).
>
> **Origin Correction**: On `D34 F2 s5 B1`, the exact `origin_step` is **`5800`** and `rec_step` is **`19425`** (correcting the manual prose typo `5790 / 19415`). All 6 rows below are **DEV / exploratory only** and `0/6` are same-state pairable.

| Case (`focus_arm`) | `origin` / `rec_tick` / `rec_step` | `obs_delay_step` | `rem` (s) | Route | `true_body_dx` / `dy_signed` (mm) | `logged_obs_abs_dy` (mm) | `first_win` (s) | `retract` (s) | `at42` | `claim_tick` (`verified42`) | Pairable |
|---|---|---:|---:|---|---:|---:|---:|---:|:---:|---|:---:|
| `D34_F2_borderline_offset_nudge_s5` (`B1`) | `5800 / 2725 / 19425` | `19410` | `14.75` | `arm_only` | `408.070 / +54.843` | `61.5` | `36.986` | `38.636` | `True` | `3921` (`True`) | `False` |
| `D34_F3_far_misalign_A_gust_s2` (`H1`) | `5720 / 2752 / 19480` | `19465` | `14.48` | `arm_only` | `434.387 / +162.685` | `162.3` | `40.038` | `41.6` | `True` | `4219` (`False`) | `False` |
| `D34_F3_far_misalign_A_gust_s5` (`B1`) | `5800 / 2688 / 19240` | `19225` | `15.12` | `base_reposition` | `393.258 / +168.041` | `168.0` | `40.222` | `41.734` | `True` | `4233` (`False`) | `False` |
| `D34_F6_sideways_cube_nudge_s1` (`B1`) | `5775 / 2711 / 19330` | `19315` | `14.89` | `arm_only` | `421.004 / +2.054` | `0.4` | `38.25` | `40.12` | `True` | `4070` (`True`) | `False` |
| `D34_F7_late_time_infeasible_b_s1` (`B1`) | `5775 / 3071 / 21130` | `21115` | `11.29` | `arm_only` | `417.081 / +78.144` | `78.7` | `40.688` | `42.272` | `True` | `-1` (`False`) | `False` |
| `D34_F7_late_time_infeasible_b_s0` (`B1`) | `5750 / 3124 / 21370` | `21355` | `10.76` | `arm_only` | `412.752 / +83.766` | `88.8` | `40.828` | `42.302` | `True` | `-1` (`False`) | `False` |

- **First Window vs. 42 s Final Window**: For all 5 `[10.8, 15.5) s` rows, `first_window_end_s` (`36.986–40.688 s`) occurred strictly before the 42 s final window `[41.800, 42.000) s` (`at42 = 5/5`, `verified_claim42 = 2/5`).

---

## 2. Exact Per-Key Unrounded Travel Accounting & Signed World-Z HOLD Audit (`unrounded_paths_and_hold_z.csv`)

Computed directly by per-`case_key` join of unrounded `post_fork_path_m_unrounded` from `rescore_v2.csv` (matching `SYS0_R35_FOLLOWUP_REVIEW.md` to the last micrometer):

| Counterfactual Group (Non-Stacking Contrasts) | States | `at42` (`scoring35a_v3`) | Unrounded Extra Path vs. Extended `HOLD` |
|---|---:|---:|---:|
| Natural `ARM` (`h1_natural_route = arm_only`) | 7 | `0/7` | **`0.017857 m`** |
| Natural `BASE` (`h1_natural_route = base_reposition`) | 8 | `0/8` | **`2.766968 m`** |
| **Natural H1 route if D3 lifted once (total)** | **15** | **`0/15`** | **`2.784825 m`** (`185.655 mm/state`, `99.36%` from 8 natural `BASE`) |
| Forced `BASE` on all 15 states (overlaps 8 natural `BASE`; do not add to above) | 15 | `0/15` | **`4.389823 m`** |

- **HOLD 3D EE Displacement vs. Signed World-Z Change (15 extended `HOLD` runs, Table-B supported non-carrying)**:
  - `ee_drift_3d_max_mm` (`42 s` window): **`52.1646 – 53.4665 mm`** (3D Euclidean norm, NOT vertical drop!).
  - Signed `ee_dz_world_min_mm` (max downward world-Z change): **`-51.2367 mm`**; final `ee_dz_world_final_mm` upper bound: **`-49.7169 mm`**.
  - **Scope separation**: All 15 `orig_H1` short 120-step `HOLD` runs remain `NA:truncated` at 42 s; Table-B supported `HOLD` (`sup==4, pad==0`) is strictly separated from suspended-carry handover (`pad==3, sup==0`).
- **Deadline Boundary Audit**:
  - Historical `orig_B1` (`9` runs): **`44`** legacy post-4200 active commands (reproducing legacy `testbed34`).
  - Counterfactual `BASE`: `1` `tick == 4200` `submit` (`R35A_D34_F7_late_time_infeasible_b_s2_BASE`) and `3` `tick == 4201` `post_deadline_walk_stop` markers (`D34 F7 s3`, `L34 L3 s2`, `L34 L3 s3`); audited strictly separately from `[20900, 21000)`.

---

## 3. Historical FSM Snapshot Deterministic Reconstruction & Hidden-State Counts (`fsm_snapshot_audit.csv`)

- **Cause of stored length mismatch**: In G0-locked `policies35a.py`, `_capture_agent_checkpoint` stored a live list reference `"trace": self.trace`, hashed it immediately at `fork_tick`, and later mutated `self.trace` post-fork before writing `fork_checkpoint_agent.json` to disk.
- **Deterministic reconstruction result**: Filtering `trace` strictly to `entry[0] < fork_tick` and re-serializing canonically (`json.dumps(..., sort_keys=True)`) uniquely reproduced BOTH `captured_fsm_sha256` AND `agent_all_sha256` on **`52/52`** checkpoints (`status = reconstructed`; old archive files untouched and never re-signed).
- **Hidden-state table partition (`hidden_state_audit.csv`, `555` total component rows)**:
  - **`522`** pairs with identical 64-character SHA-256 hex digests,
  - **`33`** oracle entries explicitly labeled `NA:oracle_no_obs_filter`.

---

## 4. Causal Scorer v3 Re-Audit (`rescore_v3.csv`)

Re-scoring all 67 executed G2 runs with [`research/r35a/scoring35a_v3.py`](../../../research/r35a/scoring35a_v3.py) (enforcing full-trajectory step integrity, same-frame simultaneous `pad==3 & sup==0 & z>=0.580` lift strictly before the evaluated window, zero post-claim evidence, and strict active-recovery causal chain rejecting accidental slip) produced **`0` changes** relative to G2 primary outcomes (`ARM 0/7`, `BASE 0/15`, `HOLD 15/15`, `0` stops, `0` false claims).
