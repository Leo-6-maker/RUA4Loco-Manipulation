# R45 Pre-Registered Experimental Protocol: Execution Progress-Aware Harness

- **Campaign**: `r45-agy-v1` (branch `research/r45-agy`, parent sealed R44 SHA `3dfd2ff71423ec03203de43df089755569ca2c13`)
- **Authorization Status**: **`LAUNCH_AUTHORIZED = False`** (`PENDING_R45_PHYSICAL_AUTHORIZATION`). R44 remains permanently stopped (`r44-agy-v1-STOP.json` untouched). ZERO physics runs permitted until explicit formal R45 authorization.
- **Frozen Assets**: `tail.PLANT` (`56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`), System0, WBC, RL gait policy, OCS2 MPC, G1 skills, and public XR chain.

## 1. Scientific Question & Single-Factor Scope

Can an Execution Harness that observes **actual physical execution progress** of atomic downward commands inside `REGRASP_B_DESCEND`—using strictly deployable observations (`ee_z = row[10]` + delayed noisy vision `row[30:38]`)—significantly improve **42-second safe physical delivery rate (`at42`)** under frozen System0 without sacrificing grasp quality or safety?

**Strict isolation**: Only `REGRASP_B_DESCEND` after `WG v2` returns `KEEP` and after at least 2 confirmed downward commands (`len(down_steps) >= 2`). Zero `RT/TV/MF` (`use_rt=False, use_tv=False, use_mf=False`), zero `DESCEND_GRASP` / `DESCEND_PLACE` edits.

## 2. Arms (`research/r45/policy.py`, SHA `e6fffa874dcc75730806712edc831f592f791770ae074a8e58c8b501bba322e1`)

| Arm | Stages | Decision Rule in `REGRASP_B_DESCEND` (strictly after `WG v2 == KEEP` and `n_down >= 2`) |
|---|---|---|
| **`V`** | `M, T, D` | Formal frozen baseline (0 interventions). |
| **`V_Cap2`** | `M, T, D` | Blind 2-command cap (`n_down >= 2` -> immediate `REGRASP_B_CLOSE`). |
| **`V_DS`** | `M, T, D` | Progress-aware stall early-close (`actual_drop_mm < 2.5` AND deployable `dz_vis <= 24 mm`, `xy_vis <= 22 mm`, `sup_vis == 4`, `pad == 0`). |
| **`V_DS_Ratio`** | `D` only | Command-gain stall early-close (`cmd_dz_mm >= 5.0` AND `actual_drop_mm / cmd_dz_mm < 0.25` AND same deployable vision geometry gate). |

## 3. Pre-Registered Matrices (`412` Max Cells, Zero Prior Seed Collisions)

| Stage | Transport | Blocks × Arms | Cells | Stratification / Purpose | Matrix SHA-256 |
|---|---|---:|---:|---|---|
| **`M`** (Main) | Async XR | `96 × 3` (`V, V_Cap2, V_DS`) | `288` | `2 delays (0/40 ms) × 4 relative_rl_phase (0..3) × 6 arm perms × 2 reps`, `SL` carry-slip | `fedce9d85ccd0db14d4382232b003e2ad5e3815bc9c49e95d1c068a9ba18943f` |
| **`T`** (Transfer) | Async XR | `20 × 3` (`V, V_Cap2, V_DS`) | `60` | `5 nominal templates (F1, F2, F3, F4, F6) × 2 delays × 2 reps` | `a4c49996b2e33c60415296c6deeb29202034db451c235494a1000fd42aab7077` |
| **`D`** (Mechanism) | Sync replay (`d_replay.py`) | `16 × 4` (`V, V_Cap2, V_DS, V_DS_Ratio`) | `64` | 16 clean R44 G2 `V` states (`8 @ 0 ms + 8 @ 40 ms`: 6 `stalled_at42_0`, 5 `stalled_at42_1` incl. `041/109` bounce-backs, 3 `moving_n3`, 2 `normal_n2`) | `ead005a5b9c1c86cb2e13dccb709033b2490e81e1533c13eb42aa63dba68f5c0` |

## 4. Endpoints, Statistical Plan & STOP Rules

- **Primary Endpoint**: Stage `M` paired contrast **`V_DS - V` on `at42`** (two-sided exact McNemar test + 20,000 stratified block bootstrap on `(delay_ms, relative_rl_phase)`, `seed=450045`).
- **Key Secondary Contrasts**:
  - `V_DS - V_Cap2` on `at42`, `b_relift`, and `J` (tests whether progress awareness outperforms blind capping on moving descents).
  - `V_Cap2 - V` on `at42`, `delivered_exit42`, `J`, and `b_relift`.
  - Stage `T`: non-degradation on nominal tasks (`V_DS` and `V_Cap2` should have `0` triggers on non-regrasp tasks).
  - Stage `D`: deterministic same-prefix causal attribution (`fork_max_abs_diff <= 1e-7`, `full_acceptance=NA`, `J=NA`, never pooled into `M`).
- **Hard STOP Criteria**: Any native `safety_stop`, `collision`, `false_public`, `active_accept_at_or_after_4200 > 0`, `dup_pending_cmds > 0`, `unauthorized`, or `technical_failure` writes `r45-agy-v1-STOP.json` and halts the campaign immediately.
