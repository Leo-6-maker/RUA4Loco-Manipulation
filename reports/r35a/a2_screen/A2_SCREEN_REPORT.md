# SYS0-R35-A2-S Prefix Screening Feasibility & Partial-Coverage Report

**Status**: **PREFIX SCREENING COMPLETE (`36/36`) — PARTIAL COVERAGE (`7/12` ADMITTED) — STOPPED BEFORE 42-CELL COUNTERFACTUAL EXECUTION (AWAITING GPT-CHAT AUDIT)**  
**Campaign Tag**: `v3_20261226` · **A-PRE Code SHA**: `fcc0a317958cc7c9dd819b96e0663c3927c7cc31` · **Binary `testbed35a_a2` SHA**: `c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a`  
**Scanned Candidates**: **`36/36`** · **Admitted States**: **`7/12`** (`4 in_domain` + `3 out_of_domain`) · **42-Cell Branches Executed**: **`0`**  
**Safety Stops**: **`0`** · **`yaw_only_mismatch`**: **`0`** · **Natural-Choice Mismatch**: **`0`** · **D4 Switch Parity**: **`16` switched / `20` non-switched**  
**Machine-Readable Artifacts**: [`a2_prefix_screen.csv`](a2_prefix_screen.csv), [`a2_disturbance_telemetry.csv`](a2_disturbance_telemetry.csv), [`a2_admitted_states.json`](a2_admitted_states.json), [`a2_screen_manifest.json`](a2_screen_manifest.json)

---

## 1. Six-Stratum Coverage Summary (First-Qualified-Wins, Zero Outcome Peeking)

| Stratum Cell | `t_rem_s` Window | `fork_tick` Closed Interval | Quota | Admitted | Admitted Candidate IDs | Status |
|---|---|---|---:|---:|---|---|
| `T1_in` | `[10.8, 12.0)` | `3001–3120` | 2 | **0** | *(none)* | Empty (0/2 — shortfall) |
| `T1_out` | `[10.8, 12.0)` | `3001–3120` | 2 | **0** | *(none)* | Empty (0/2 — shortfall) |
| `T2_in` | `[12.0, 14.0)` | `2801–3000` | 2 | **2** | `A2C_13`, `A2C_21` | Full (2/2) |
| `T2_out` | `[12.0, 14.0)` | `2801–3000` | 2 | **2** | `A2C_07`, `A2C_22` | Full (2/2) |
| `T3_in` | `[14.0, 15.5)` | `2651–2800` | 2 | **2** | `A2C_03`, `A2C_04` | Full (2/2) |
| `T3_out` | `[14.0, 15.5)` | `2651–2800` | 2 | **1** | `A2C_01` | Partial (1/2) |

- **Strict Stop-Gate & No-Substitution Compliance**: All 36 locked candidates (`A2C_01..A2C_36`) were scanned once in exact locked rank order, halting immediately before any D3 recovery action via protective `OP_RELEASE` (`R35A_PREFIX_SCREEN_STOP=1`, 10-step isolated tail). Because `T1_in` (`0/2`), `T1_out` (`0/2`), and `T3_out` (`1/2`) did not reach full quota after candidate 36, screening stopped cleanly at a **feasibility & partial-coverage report** with **zero** post-hoc candidate additions, **zero** threshold/window shifts, and **zero** counterfactual branches executed.
- **Next-Stage Budget If Approved As-Is**: `4 × 4 + 3 × 3 = 25` cold-start counterfactual branches across the `7` admitted states (`<= 42` cap; `orig_H1` vs. matching natural branch logged strictly as parity check and never double-counted as independent `n`).

---

## 2. Locked Admitted States (`7/12`, Unrounded Body-Frame Telemetry & Snapshot Digests)

| # | Candidate (Rank) | Design -> True | `origin` | `fork_tick` (`fork_k`) | `t_rem_s` | `dx_b` (m) | `dy_b` signed (m) | `dyaw` (rad) | `rec_att` | `H1` Natural | Effective Slot B | Planned Next Branches | Prefix / FSM / Plant SHA (12-hex) |
|---:|---|---|---:|---|---:|---:|---:|---:|---:|---|---|---:|---|
| 1 | `A2C_01` (#1) | `T1_in` -> **`T3_out`** | `5710` | `2785` (`19635`) | `14.15` | `0.402981` | `+0.168362` | `0.025552` | `1` | `refuse_HOLD` | `[0.425, 0.78]` | 3 | `0c052985cc17` / `cd3e3ff9ab0e` / `df17ae7b5c7a` |
| 2 | `A2C_03` (#3) | `T2_in` -> **`T3_in`** | `5730` | `2666` (`19060`) | `15.34` | `0.433077` | `+0.095799` | `0.016232` | `0` | `permit_ARM` | `[0.425, 0.86]` | 4 | `8fa8d2123fda` / `8500a0fc033a` / `93b1902c5fde` |
| 3 | `A2C_04` (#4) | `T2_out` -> **`T3_in`** | `5790` | `2668` (`19130`) | `15.32` | `0.408158` | `+0.150373` | `0.015544` | `0` | `permit_ARM` | `[0.425, 0.86]` | 4 | `ef23e8c7b203` / `b0b91dd20d85` / `365549118666` |
| 4 | `A2C_07` (#7) | `T1_in` -> **`T2_out`** | `5795` | `2839` (`19990`) | `13.61` | `0.453762` | `+0.192463` | `0.019511` | `1` | `refuse_HOLD` | `[0.425, 0.8]` | 3 | `faa8e6a198d3` / `4bae15f94bc0` / `03f1703220ba` |
| 5 | `A2C_13` (#13) | `T1_in` -> **`T2_in`** | `5785` | `2817` (`19870`) | `13.83` | `0.393127` | `+0.153139` | `0.017678` | `1` | `permit_ARM` | `[0.425, 0.82]` | 4 | `e2a887e59dab` / `417dc6dccf76` / `2be645498752` |
| 6 | `A2C_21` (#21) | `T2_in` -> **`T2_in`** | `5805` | `2878` (`20195`) | `13.22` | `0.417164` | `+0.069303` | `0.005457` | `1` | `permit_ARM` | `[0.425, 0.86]` | 4 | `63cd78390285` / `2d816b244270` / `86a4cc4858e1` |
| 7 | `A2C_22` (#22) | `T2_out` -> **`T2_out`** | `5700` | `2861` (`20005`) | `13.39` | `0.408930` | `+0.263520` | `0.018184` | `1` | `refuse_HOLD` | `[0.425, 0.86]` | 3 | `068875537b81` / `e899eac38d8e` / `d6e44ea52c72` |

---

## 3. Full 36-Candidate Disposition & Mechanism Feasibility Diagnosis

| Disposition | Count | Candidate IDs |
|---|---:|---|
| `aborted_before_table_b:unrecoverable_floor_drop` | 5 | `A2C_02`, `A2C_08`, `A2C_14`, `A2C_32`, `A2C_34` |
| `admitted:T2_in#1` | 1 | `A2C_13` |
| `admitted:T2_in#2` | 1 | `A2C_21` |
| `admitted:T2_out#1` | 1 | `A2C_07` |
| `admitted:T2_out#2` | 1 | `A2C_22` |
| `admitted:T3_in#1` | 1 | `A2C_03` |
| `admitted:T3_in#2` | 1 | `A2C_04` |
| `admitted:T3_out#1` | 1 | `A2C_01` |
| `ineligible:time_ge_15_5` | 9 | `A2C_09`, `A2C_10`, `A2C_15`, `A2C_16`, `A2C_19`, `A2C_20`, `A2C_25`, `A2C_26`, `A2C_30` |
| `placed_no_recovery_needed` | 1 | `A2C_35` |
| `quota_full:T2_in` | 2 | `A2C_28`, `A2C_33` |
| `quota_full:T2_out` | 2 | `A2C_27`, `A2C_31` |
| `quota_full:T3_in` | 10 | `A2C_05`, `A2C_06`, `A2C_11`, `A2C_12`, `A2C_17`, `A2C_18`, `A2C_23`, `A2C_24`, `A2C_29`, `A2C_36` |

### By Mechanism Family (Why `T1` Ended `0/4` and `T3_out` Ended `1/2`)

| Mechanism | Candidates | Reached Table-B Decision | Observed `fork_tick` Range | Observed `t_rem_s` Range | Floor Drops | Placed Clean | Admitted |
|---|---:|---:|---|---|---:|---:|---:|
| `carry_slip_core_a_regrasp` | 6 | 5 | `2844–2884` | `13.16–13.56 s` | 1 | 0 | 2 |
| `carry_slip_mild_short_b` | 6 | 3 | `2785–2839` | `13.61–14.15 s` | 3 | 0 | 3 |
| `carry_slip_zero_wrench_far_b` | 2 | 1 | `2959–2959` | `12.41–12.41 s` | 1 | 0 | 0 |
| `far_a_extended_b_gust` | 6 | 6 | `2677–2767` | `14.33–15.23 s` | 0 | 0 | 0 |
| `far_a_late_switch_gust` | 4 | 4 | `2387–2564` | `16.36–18.13 s` | 0 | 0 | 0 |
| `far_a_mid_switch_gust` | 6 | 6 | `2566–2668` | `15.32–16.34 s` | 0 | 0 | 2 |
| `far_a_modest_switch_gust` | 6 | 5 | `2641–2720` | `14.80–15.59 s` | 0 | 1 | 0 |

1. **Why `T1` (`3001–3120`, `[10.8, 12.0) s`) was `0/4`**:
   - Every `far_a_*` mechanism (22 candidates, including all 16 `D4` mid-walk slot-switching candidates) reached `VERIFY_TERMINAL` significantly earlier than `T1`: `fork_tick = 2387–2767` (`t_rem_s = 14.33–18.13 s`), producing `9` `ineligible:time_ge_15_5`, `12` `T3_in` (`2` admitted + `10` `quota_full:T3_in`), and `1` `placed_no_recovery_needed` (`A2C_35`). Frozen `H1`'s verbatim `D4` `in_corridor_redirect` avoided a stop-and-rebuild penalty, leaving `15.6–18.1 s` remaining on the 9 late-switch designs (`A2C_09, 10, 15, 16, 19, 20, 25, 26, 30`).
   - Every `carry_slip_*` mechanism (14 candidates, each incurring 1 Table-A recovery so `recovery_attempts_before = 1 < 2`) reached Table-B decision at `fork_tick = 2785–2959` (`t_rem_s = 12.41–14.15 s`). The closest candidate to `T1` was `A2C_31` (`fork_tick = 2959`, `t_rem_s = 12.41 s`, `0.41 s` above the `12.0 s` boundary). Thus `carry_slip` filled `T2_in` (`2/2`), `T2_out` (`2/2`), and `T3_out` (`1/2`), but never delayed arrival past tick `3001`.
2. **Why `T3_out` (`2651–2800`, `out_of_domain`) was `1/2`**:
   - On `far_a_*` candidates arriving in `T3`, the `release_b` cube wrench (`1.24–1.52 N`) left the cube inside `|dy_b| <= 0.165 m` (`max |dy_b| = 0.1504 m` on `A2C_04`), so all 12 `far_a_*` `T3` decisions classified as `T3_in`.
   - On `carry_slip_*` candidates with higher Table-B `release_b` impulse (`A2C_02, 08, 14, 32, 34`), the cube was knocked off Table B to the floor (`aborted_before_table_b:unrecoverable_floor_drop`, `5/36`, all cleanly detected and safely aborted). Only `A2C_01` (`tick=2785`, `t_rem_s=14.15 s`, `dy_b=+0.168362 m > 0.165 m`) landed cleanly on Table B in `T3_out`.

---

## 4. Disturbance Telemetry Audit (`84` Rules Across `36` Candidates)

- **All `84/84` scheduled disturbance rules fired** (`0` unfired rules; complete per-rule telemetry in [`a2_disturbance_telemetry.csv`](a2_disturbance_telemetry.csv)).
- **`GRIP_SLIP` Zero-Offset Verification**: All **`14/14`** `ON_EVENT carry_walk_start 0 <dur> GRIP_SLIP` rules fired via `op_walk_carry` and empirically ran for **`dur - 1` active physics steps** (`174/175` (n=2), `179/180` (n=2), `184/185` (n=2), `209/210` (n=4), `219/220` (n=2), `229/230` (n=2)), directly confirming the plant step ordering where disturbances apply before `handle_pkt` on the trigger step.
- **Cancel-Triggered `walk_stop_b` Verification**: All **`22/22`** (`100%`) `ON_EVENT walk_stop_b` base-gust rules were triggered by **`cancel_walk`** (`OP_CANCEL` upon waypoint arrival with `base_y > 0.45`), and `0` by `walk_end`.

---

## 5. Preserved Pre-Physics Startup Failure Records & Causal Boundaries

- **Preserved Non-Physics Startup Attempts (Outside Repo)**: Prior to `v3_20261226`, two runner startup attempts failed before any physics step ran (`0` `states.bin`, `0` steps) and remain preserved unmodified outside the Git repository:
  1. `a2_screen_v1_20261226`: `screen_a2.py` passed `R35A_SOCK` instead of `AF_UNIX/SOCK_SEQPACKET` `CHANNEL`/`TOKEN`/`OCS2_CODEGEN_DIR` (fixed in A-PRE commit `fcc0a317958cc7c9dd819b96e0663c3927c7cc31` with offline mock-IPC unit test).
  2. `a2_screen_v2_20261226`: launched without sourcing ROS 2 Jazzy + `wbc_mujoco_minimal/install/setup.bash` (`ROS_PACKAGE_PATH`), exiting in Pinocchio mesh init before `for (int k = 0; ...)`.
- **Design-Coupling Caveat**: Because design target strata correlate with initial phase, `D4` switching, and nominal impulse, cross-stratum averages MUST NOT be used to infer independent causal effects of geometry or remaining time; only same-state paired counterfactual differences (in an approved next stage) are causal.
- **Independent Verification Command**:
  ```bash
  python3 -I -B research/r35a/a2/verify_a2_screen.py --require-screen
  ```
