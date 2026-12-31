# SYS0-R35-A2-CF Same-State Counterfactual Recovery Report (7 States, 25 Cells)

**Status**: **25/25 COMPLETED — 7/7 HOMOLOGY EXACT — 7/7 PARITY EXACT — 0 SAFETY STOPS — STOPPED FOR GPT-CHAT AUDIT**  
**Route / Stage**: `R35-A / R35-A2-CF` · **Branch**: `research/r35a-agy` · **Campaign Tag**: `v1_20261226`  
**Baseline SHA**: `f56f27d4dbbbdd56c860f34ba8a39629f308632b` · **A2-S Screen SHA**: `910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc` · **Pre-Launch Frozen Code SHA**: `9a62f7bdcce3af094e9732d29c0e3e32ddbe57dd`  
**Frozen Matrix SHA-256**: `6d3dd17d15e66d0236afb7ed8874b1be16b3a432dc0fa1918609d691cdf4f3ac` · **Binary `testbed35a_a2` SHA-256**: `c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a`  
**Allocation**: `25` allocated / `25` executed / `0` missing / `0` reruns / `0` additional screen starts (`18` unique state-action pairs + `7` parity checks)  
**Physics Lock**: `self_held_flock_ex` (self-held inside runner across all 25 child runs, `dirty_at_launch = False`)  
**Machine-Readable Artifacts**: [`episodes_a2_cf.csv`](episodes_a2_cf.csv), [`paired_7state_summary.csv`](paired_7state_summary.csv), [`homology_and_parity_audit.csv`](homology_and_parity_audit.csv), [`events_a2_cf.jsonl`](events_a2_cf.jsonl), [`a2_cf_manifest.json`](a2_cf_manifest.json), [`prelaunch_7state_table.csv`](prelaunch_7state_table.csv), [`prelaunch_homologous_audit.json`](prelaunch_homologous_audit.json), [`T1_PAPER_DESIGN.md`](T1_PAPER_DESIGN.md)

---

## 1. Executive Scientific Summary

### Question 1 — Does `H1`'s `15.5 s` Refusal Gate Cause Premature Refusal? (`n = 3` `out_of_domain` states: `A2C_01`, `A2C_07`, `A2C_22`; `t_rem = 13.39–14.15 s`)
- **Result**: **`BASE` succeeded on `0/3` physical `at42` AND `0/3` `final_credible_delivery_42`.**
- Overriding `H1`'s `15.5 s` refusal on all 3 tested `out_of_domain` states produced **no counterexample** (`0/3`): every forced `BASE` run spent significant extra base travel (`+1.286234 m` total, `+428.74 mm/state`, including a secondary `CHECK_ALIGN_B` base walk on `A2C_22` totaling `+0.707876 m`) and timed out at `42.0 s` still holding the cube suspended in midair (`still_grasped_at_42s = 3/3`, `0` releases, `0` drops).
- **Boundary of Claim**: Zero successes on `13.39–14.15 s` (`1.35–2.11 s` below `15.5 s`) shows `H1`'s refusal avoided futile late-stage grasping on these 3 tested states, **not** that `15.5 s` is tight across `(14.15, 15.5) s` or small offsets (indeed, on `in_domain` `A2C_21` with `dy = +69.3 mm`, `BASE` completed in `13.20 s`, proving `BASE` duration depends strongly on offset geometry and whether a secondary `CHECK_ALIGN_B` reposition is triggered).

### Question 2 — When `H1` Permits `ARM`, Does `ARM` Suffice & How Does `ARM` Compare to `BASE`? (`n = 4` `in_domain` states: `A2C_03`, `A2C_04`, `A2C_13`, `A2C_21`; `t_rem = 13.22–15.34 s`)
- **Physical 42 s (`at42` + Active Recovery Chain)**: **`ARM` (`== orig_H1`) = `4/4`** vs. **`BASE` = `3/4`** (Paired `ARM` vs. `BASE`: **Win = `1`** [`A2C_13`], **Tie = `3`**, **Loss = `0`**, **Undecidable = `0`**).
- **Final Credible On-Time Delivery (`final_credible_delivery_42`, `claim_tick <= 4200`)**: **`ARM` (`== orig_H1`) = `3/4`** vs. **`BASE` = `2/4`** (Paired `ARM` vs. `BASE`: **Win = `1`** [`A2C_04`], **Tie = `3`**, **Loss = `0`**, **Undecidable = `0`**).
- **Does `BASE` Rescue Any `H1`-Permitted Failure?**: **`0/1`**. On the single state where `orig_H1` (`== ARM`) missed on-time claim (`A2C_13`, `t_rem = 13.83 s`, `dy = +153.14 mm`), `ARM` achieved physical placement (`at42 = True` at `+12.24 s`, retracted at `+13.68 s`) and only missed the 35-tick `VERIFY_TERMINAL` claim before `4200`; `BASE` performed strictly worse (`at42 = False`, stuck in `DESCEND_PLACE` without opening the gripper).
- **Jointly-Successful Completion Speed & Path Cost**:
  - Physical `at42` (3 joint successes): `A2C_03`: `ARM=10.050 s` vs `BASE=12.160 s` (`ARM - BASE = -2.110 s`); `A2C_04`: `ARM=12.122 s` vs `BASE=14.580 s` (`ARM - BASE = -2.458 s`); `A2C_21`: `ARM=9.080 s` vs `BASE=11.078 s` (`ARM - BASE = -1.998 s`) — `ARM` was **`2.00–2.46 s` faster** on every jointly successful state.
  - Credible claim (2 joint successes): `A2C_03`: `ARM=12.19 s` vs `BASE=14.30 s` (`ARM - BASE = -2.11 s`); `A2C_21`: `ARM=11.23 s` vs `BASE=13.20 s` (`ARM - BASE = -1.97 s`) — `ARM` was **`1.97–2.11 s` faster**.
  - Pure arm vs. base travel: **`4/4` `ARM` runs were `arm_only_throughout = True`** (`0` post-fork base walks, total extra path `+0.017537 m` vs. `HOLD`), while `BASE` consumed `+0.842031 m` (**`48.0×`** more post-fork base travel!).
- **Physical-vs.-Claim Split Counterexamples (`at42 = True` yet `final_credible_delivery_42 = False`)**:
  1. **`A2CF_13_orig_H1` / `A2CF_13_ARM`** (`T2_in`, `t_rem = 13.83 s`): physically placed & verified active chain at `+12.24 s`, retracted at `+13.68 s`, whole-body settled at `+14.06 s` (0.23 s after 42.0 s) — missed on-time claim due to retract + verify overhead.
  2. **`A2CF_04_BASE`** (`T3_in`, `t_rem = 15.32 s`): physically placed & verified active chain at `+14.58 s` (`at42 = True`), still in `RETRACT` at `42.0 s` — missed on-time claim.

---

## 2. Paired Results Tables

### 2.1 Question 1 — `H1`-Refused `out_of_domain` States (`n = 3`)

| State | Stratum | `fork_tick` (`t_rem`) | `dy_b` (mm) | `orig_H1` (`at42` / `cred42`) | `HOLD` 44 s Drift / EE `dz` | `BASE` `at42` | `BASE` Chain42 | `BASE` Cred42 | `BASE` Final Phase / 42 s Grasp | `BASE` Extra Path vs HOLD | `BASE` Secondary Walk |
|---|---|---|---:|---|---|---|---:|---:|---|---:|---|
| `A2C_01` | `T3_out` | `2785` (`14.15 s`) | `+168.36` | `NA` / `False` | `4.24e-11 mm` / `-50.08 mm` | **`False`** | `False` | **`False`** | `DESCEND_PLACE` / `grasp42=True` | `+0.283742 m` | `False` |
| `A2C_07` | `T2_out` | `2839` (`13.61 s`) | `+192.46` | `NA` / `False` | `2.48e-10 mm` / `-50.36 mm` | **`False`** | `False` | **`False`** | `DESCEND_PLACE` / `grasp42=True` | `+0.294616 m` | `False` |
| `A2C_22` | `T2_out` | `2861` (`13.39 s`) | `+263.52` | `NA` / `False` | `4.84e-09 mm` / `-50.19 mm` | **`False`** | `False` | **`False`** | `PRE_PLACE` / `grasp42=True` | `+0.707876 m` | `True` |

### 2.2 Question 2 — `H1`-Permitted `in_domain` States (`n = 4`)

| State | Stratum | `fork_tick` (`t_rem`) | `dy_b` (mm) | `ARM` (`==orig_H1`) `at42` / `cred42` | `ARM` `qual` / `claim` s | `ARM` Pure Arm / dPath | `BASE` `at42` / `cred42` | `BASE` `qual` / `claim` s | `BASE` dPath | Paired (`at42` / `cred42`) |
|---|---|---|---:|---|---|---|---|---|---:|---|
| `A2C_03` | `T3_in` | `2666` (`15.34 s`) | `+95.80` | **`True` / `True`** | `10.05` / `12.19` | `True` / `+0.005244 m` | **`True` / `True`** | `12.16` / `14.3` | `+0.218468 m` | `Tie` / `Tie` |
| `A2C_04` | `T3_in` | `2668` (`15.32 s`) | `+150.37` | **`True` / `True`** | `12.122` / `14.22` | `True` / `+0.004384 m` | **`True` / `False`** | `14.58` / `-` | `+0.252656 m` | `Tie` / `ARM Win` |
| `A2C_13` | `T2_in` | `2817` (`13.83 s`) | `+153.14` | **`True` / `False`** | `12.24` / `-` | `True` / `+0.004312 m` | **`False` / `False`** | `-` / `-` | `+0.252026 m` | `ARM Win` / `Tie` |
| `A2C_21` | `T2_in` | `2878` (`13.22 s`) | `+69.30` | **`True` / `True`** | `9.08` / `11.23` | `True` / `+0.003597 m` | **`True` / `True`** | `11.078` / `13.2` | `+0.118881 m` | `Tie` / `Tie` |

---

## 3. Same-State Homology, Parity Pairs & `v2 / v3 / v4` Scorer Audit

- **Intra-State Homology (Zero Exceptions)**: **`25/25`** cells matched within their state group with **`0.0` diff** across `[0, fork_k)` (`states.bin` cols `0..62` `<f8`), all **11 plant checkpoint blocks** (`R35A_CHECKPOINT_TICK = fork_tick` pre-command), and immutable pre-decision FSM snapshots.
- **Bit-Exact Alignment with `v3_20261226`**: **`25/25`** cells matched `v3`'s prefix SHA-256, `v3`'s immutable FSM SHA-256, AND `v3`'s **back-derived pre-command 11-block plant checkpoint SHA-256** (`0` mismatched blocks across `25 × 11 = 275` block comparisons!).
- **Natural Parity Pairs (Not Counted as Independent `n`)**: **`7/7` EXACT (`0.0` diff)**:
  - `out_of_domain` `orig_H1` vs. `HOLD` over common 120-step short HOLD (`01`: 19755 steps; `07`: 20110 steps; `22`: 20125 steps).
  - `in_domain` `orig_H1` vs. `ARM` over full 44 s horizon (`03`: 27730 steps; `04`: 27790 steps; `13`: 27785 steps; `21`: 27805 steps).
- **Scorer `v2` / `v3` / `v4` Comparison**:
  - `v4` vs. `v3`: **`0` differences across all 25 cells** (`v4_vs_v3_diff = none`).
  - `v4` vs. `v2`: differs ONLY on the 3 short-HOLD `orig_H1` cells (`01, 07, 22`) where `v4` reports `at42 = NA` (`NA:missing_window(0/100)`) instead of `v2`'s boolean `False` placeholder.
- **Clock & Boundary Compliance**: **`0/25`** safety stops, **`0/25`** event-clock mismatches, **`0/25`** `tick == 4199` active commands, **`0/25`** `tick >= 4200` active commands, **`0/25`** `post_deadline_blocked` events, and **`6`** cells (`01_BASE, 04_BASE, 07_BASE, 13_orig_H1/ARM, 13_BASE, 22_BASE`) cleanly marked `prior_arm_motion_continuation = True` (in-flight pre-4200 arm motion continuing past tick 4200 with zero new commands).

### 3.1 Extended `HOLD` 44 s Baseline Stability (Table-B Supported, Non-Carrying)

| State | 44 s Covered | Obj 3D Drift Max (mm) | EE 3D Drift Max (mm) | EE World-Z Min / Max / Final (mm) |
|---|---|---:|---:|---|
| `A2C_01` | `True` | `4.243e-11` | `52.824` | `-50.65` / `+0.00` / `-50.08` |
| `A2C_03` | `True` | `2.554e-12` | `53.618` | `-51.75` / `+0.01` / `-51.31` |
| `A2C_04` | `True` | `1.473e-10` | `53.681` | `-51.84` / `+0.00` / `-51.41` |
| `A2C_07` | `True` | `2.481e-10` | `53.337` | `-51.08` / `+0.00` / `-50.36` |
| `A2C_13` | `True` | `1.008e-11` | `52.694` | `-50.51` / `+0.00` / `-50.11` |
| `A2C_21` | `True` | `4.299e-11` | `52.963` | `-50.88` / `+0.00` / `-50.50` |
| `A2C_22` | `True` | `4.840e-09` | `53.125` | `-50.92` / `+0.00` / `-50.19` |

---

## 4. Full 25-Cell Milestone & Outcome Ledger

| # | `run_id` | `init` | `at42` (v4/v2) | `chain42` | `claim_cred` / `final42` (v4/v3) | `first_qual` (step / +s) | `retract` (step / +s) | `claim` (step / +s) | `settled` (step / +s) | `last_obs` (step / +s) | `grasp42` / `cont4200` | `dPath` (m) |
|---:|---|---|---|---|---|---|---|---|---|---|---|---:|
| 1 | `A2CF_01_orig_H1` | `HOLD` | `NA`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `19754` (`+0.238s`) | `NA` / `False` | `-0.001760` |
| 2 | `A2CF_01_HOLD` | `HOLD` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27709` (`+16.148s`) | `False` / `False` | `+0.000000` |
| 3 | `A2CF_01_BASE` | `BASE` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27709` (`+16.148s`) | `True` / `True` | `+0.283742` |
| 4 | `A2CF_03_orig_H1` | `ARM` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `24085` (`+10.05s`) | `24854` (`+11.588s`) | `25155` (`+12.19s`) | `25020` (`+11.92s`) | `27729` (`+17.338s`) | `False` / `False` | `+0.005244` |
| 5 | `A2CF_03_HOLD` | `HOLD` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27729` (`+17.338s`) | `False` / `False` | `+0.000000` |
| 6 | `A2CF_03_ARM` | `ARM` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `24085` (`+10.05s`) | `24854` (`+11.588s`) | `25155` (`+12.19s`) | `25020` (`+11.92s`) | `27729` (`+17.338s`) | `False` / `False` | `+0.005244` |
| 7 | `A2CF_03_BASE` | `BASE` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `25140` (`+12.16s`) | `25897` (`+13.674s`) | `26210` (`+14.3s`) | `26065` (`+14.01s`) | `27729` (`+17.338s`) | `False` / `False` | `+0.218468` |
| 8 | `A2CF_04_orig_H1` | `ARM` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `25191` (`+12.122s`) | `25936` (`+13.612s`) | `26240` (`+14.22s`) | `26116` (`+13.972s`) | `27789` (`+17.318s`) | `False` / `False` | `+0.004384` |
| 9 | `A2CF_04_HOLD` | `HOLD` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27789` (`+17.318s`) | `False` / `False` | `+0.000000` |
| 10 | `A2CF_04_ARM` | `ARM` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `25191` (`+12.122s`) | `25936` (`+13.612s`) | `26240` (`+14.22s`) | `26116` (`+13.972s`) | `27789` (`+17.318s`) | `False` / `False` | `+0.004384` |
| 11 | `A2CF_04_BASE` | `BASE` | `True`/`True` | `True` | `False`/`False` (`v3=False`) | `26420` (`+14.58s`) | *(none)* | *(none)* | *(none)* | `27789` (`+17.318s`) | `False` / `True` | `+0.252656` |
| 12 | `A2CF_07_orig_H1` | `HOLD` | `NA`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `20109` (`+0.238s`) | `NA` / `False` | `-0.002621` |
| 13 | `A2CF_07_HOLD` | `HOLD` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27794` (`+15.608s`) | `False` / `False` | `+0.000000` |
| 14 | `A2CF_07_BASE` | `BASE` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27794` (`+15.608s`) | `True` / `True` | `+0.294616` |
| 15 | `A2CF_13_orig_H1` | `ARM` | `True`/`True` | `True` | `False`/`False` (`v3=False`) | `25990` (`+12.24s`) | `26710` (`+13.68s`) | *(none)* | `26900` (`+14.06s`) | `27784` (`+15.828s`) | `False` / `True` | `+0.004312` |
| 16 | `A2CF_13_HOLD` | `HOLD` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27784` (`+15.828s`) | `False` / `False` | `+0.000000` |
| 17 | `A2CF_13_ARM` | `ARM` | `True`/`True` | `True` | `False`/`False` (`v3=False`) | `25990` (`+12.24s`) | `26710` (`+13.68s`) | *(none)* | `26900` (`+14.06s`) | `27784` (`+15.828s`) | `False` / `True` | `+0.004312` |
| 18 | `A2CF_13_BASE` | `BASE` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27784` (`+15.828s`) | `False` / `True` | `+0.252026` |
| 19 | `A2CF_21_orig_H1` | `ARM` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `24735` (`+9.08s`) | `25501` (`+10.612s`) | `25810` (`+11.23s`) | `25693` (`+10.996s`) | `27804` (`+15.218s`) | `False` / `False` | `+0.003597` |
| 20 | `A2CF_21_HOLD` | `HOLD` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27804` (`+15.218s`) | `False` / `False` | `+0.000000` |
| 21 | `A2CF_21_ARM` | `ARM` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `24735` (`+9.08s`) | `25501` (`+10.612s`) | `25810` (`+11.23s`) | `25693` (`+10.996s`) | `27804` (`+15.218s`) | `False` / `False` | `+0.003597` |
| 22 | `A2CF_21_BASE` | `BASE` | `True`/`True` | `True` | `True`/`True` (`v3=True`) | `25734` (`+11.078s`) | `26485` (`+12.58s`) | `26795` (`+13.2s`) | `26655` (`+12.92s`) | `27804` (`+15.218s`) | `False` / `False` | `+0.118881` |
| 23 | `A2CF_22_orig_H1` | `HOLD` | `NA`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `20124` (`+0.238s`) | `NA` / `False` | `-0.002491` |
| 24 | `A2CF_22_HOLD` | `HOLD` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27699` (`+15.388s`) | `False` / `False` | `+0.000000` |
| 25 | `A2CF_22_BASE` | `BASE` | `False`/`False` | `False` | `False`/`False` (`v3=False`) | *(none)* | *(none)* | *(none)* | *(none)* | `27699` (`+15.388s`) | `True` / `True` | `+0.707876` |

---

## 5. Supported vs. Unsupported Conclusions & Independent Verification

- **Supported**:
  1. Across all 3 tested `out_of_domain` states (`13.39–14.15 s`), `H1`'s `15.5 s` refusal avoided 3/3 suspended 42 s timeouts and `+1.286 m` wasted base travel (`0/3` `BASE` deliveries).
  2. Across all 4 tested `in_domain` states (`13.22–15.34 s`), `ARM` strictly dominated `BASE` in physical delivery (`4/4` vs. `3/4`), credible on-time delivery (`3/4` vs. `2/4`), speed (`2.0–2.5 s` faster), and base path (`48×` less travel), and `BASE` rescued `0/1` `H1`-permitted claim misses.
  3. Physical placement (`at42`) and closed-loop verified claim (`final_credible_delivery_42`) split by `~1.8–2.2 s` on real same-state executions (`A2CF_13_ARM` and `A2CF_04_BASE`), validating the necessity of reporting both endpoints separately.
- **Unsupported (Explicit Non-Claims)**:
  - Does **not** prove `15.5 s` is a universal tight lower bound for `BASE` (small-offset `A2C_21_BASE` succeeded in `13.20 s`, and `(14.15, 15.5) s` `out_of_domain` was not sampled).
  - Does **not** calibrate or validate `H1`'s `10.8 s` `ARM` threshold (zero `T1` `[10.8, 12.0) s` states existed in A2-S; see paper-only [`T1_PAPER_DESIGN.md`](T1_PAPER_DESIGN.md)).
  - Does **not** generalize to L-station 90° or deployable observation noise (Parallel Two-Station Oracle only).
- **Independent Verification Command (Pure-Stdlib, Clean Checkout)**:
  ```bash
  python3 -I -B research/r35a/a2_cf/verify_a2_cf.py --require-results
  ```
