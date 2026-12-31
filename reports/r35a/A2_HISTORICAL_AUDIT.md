# SYS0-R35-A2 Historical Audit: Five R34 Deployable Events in `[10.8, 15.5) s` (+ `F7 s0` Check)

**Status**: **READ-ONLY HISTORICAL AUDIT — DEVELOPMENT / EXPLORATORY ONLY (NOT CONFIRMATORY)**  
**Source Archive**: Historical R34 deployable suite (`confirm34_deployable`, read-only; zero new simulations executed)  
**Machine-Readable Ledger**: [`reports/r35a/a2_historical_audit.csv`](a2_historical_audit.csv)  
**Audit Requirement**: `docs/plans/R35A_FOLLOWUP.md` §A2 (`origin/main` `e2156d9f18ea5fc6740f3489d0185a31cc163cec`)

> [!WARNING]
> All 5 events below were selected **post-hoc** from `reports/audit_r34/recoveries.csv` (`131` executed recoveries) by filtering `10.8 <= t_rem_s < 15.5` and lack the rejected-state denominator. Their outcomes are already known; they serve **exclusively** for developmental mechanism analysis and experimental design, never as confirmatory evidence or to estimate pass-through success rates.

---

## 1. Per-Event Physical State, Reachability, Contact, and Partner Divergence Audit

Every run was re-scored with step-indexed [`scoring35a_v2.py`](../../research/r35a/scoring35a_v2.py) and compared step-by-step (`states.bin` cols `0..62`) against its paired opposite-policy run (`B1` vs. `H1`) from the same seed.

| Event (Focus Arm) | `origin` / `rec_tick` / `rec_step` | `obs t_rem` (s) | Route | `obs dx / dy` (m) | `true dx / dy` (m) | `yaw` (rad) | Contact at `rec_step` (`sup / pad / feet`) | `at42` | `win_end` (s) | `retract` (s) | `claim_tick` (`verified42`) | First Partner Divergence (Tick & Point) | Pairable? |
|---|---|---:|---|---|---|---:|---|:---:|---:|---:|---|---|---|
| `D34 F2 s5` (`B1`) | `5790 / 2725 / 19415` | `14.75` | `arm_only` | `0.4078 / 0.0615` | `0.4150 / 0.0526` | `-0.0029` | `4 / 0 / 15` | **True** | `36.986` | `38.636` | `3921` (**True**) | `tick 1` (`D1_station_a`: `B1` base vs `H1` arm @ `tick 0`) | **No** |
| `D34 F3 s2` (`H1`) | `5720 / 2752 / 19480` | `14.48` | `arm_only` | `0.4344 / 0.1623` | `0.4397 / 0.1542` | `-0.0398` | `4 / 0 / 15` | **True** | `40.038` | `41.600` | `4219` (**False**, late) | `tick 2327` (`D2_pre_release`: `B1` @ `2327` vs `H1` @ `2462`) | **No** |
| **`D34 F3 s5` (`B1`)** | **`5800 / 2688 / 19240`** | **`15.12`** | **`base_reposition`** | **`0.3915 / 0.1680`** | **`0.4001 / 0.1577`** | **`-0.0252`** | **`4 / 0 / 15`** | **True** | **`40.222`** | **`41.734`** | **`4233` (False, late)** | **`tick 2303` (`D2_pre_release`: `H1` @ `2303` vs `B1` @ `2438`)** | **No** |
| `D34 F6 s1` (`B1`) | `5775 / 2711 / 19330` | `14.89` | `arm_only` | `0.4239 / 0.0004` | `0.4347 / -0.0026` | `-0.0033` | `4 / 0 / 15` | **True** | `38.250` | `40.120` | `4070` (**True**) | `tick 1` (`D1_station_a`: `B1` base vs `H1` arm @ `tick 0`) | **No** |
| `D34 F7 s1` (`B1`) | `5775 / 3071 / 21130` | `11.29` | `arm_only` | `0.4142 / 0.0787` | `0.4230 / 0.0722` | `-0.0040` | `4 / 0 / 15` | **True** | `40.688` | `42.272` | `-1` (**False**, none) | `tick 2775` (`D2_pre_release`: `H1` @ `2775` vs `B1` @ `2820`) | **No** |
| *Check*: `D34 F7 s0` (`B1`) | `5750 / 3124 / 21370` | `10.76` | `arm_only` | `0.4122 / 0.0888` | `0.4214 / 0.0782` | `-0.0048` | `4 / 0 / 15` | **True** | `40.828` | `42.302` | `-1` (**False**, none) | `tick 2786` (`D2_pre_release`: `H1` @ `2786` vs `B1` @ `2876`) | **No** |

### Key Structural Finding: Zero Same-State Pairability (`0/6`)
- **None of the 5 `[10.8, 15.5) s` events — nor `D34 F7 s0` — can expand the historical 15 same-state pairs**:
  - `D34 F2 s5` and `D34 F6 s1` diverged immediately at **`tick 0` (`D1_station_a`)** because `B1` repositioned the base (`|dy| > 0.095 m`) whereas `H1` executed `arm_only` (`|dy| <= 0.165 m`).
  - `D34 F3 s2`, `D34 F3 s5`, `D34 F7 s1`, and `D34 F7 s0` all diverged at **`D2_pre_release`** before Table-B recovery (`H1` either skipped or executed in-hand polish differently from `B1`'s `release_standard`), producing different release times, different Table-B disturbance contact states, and different remaining times at `D3_recover_b`.
  - In particular, on **`D34 F7 s0` and `D34 F7 s1`**, `H1` released early at `D2` (`ticks 2786 / 2775`), was nudged farther (`159.2 / 233.2 mm`), and refused at `ticks 3034 / 3019`, whereas `B1` released later (`ticks 2876 / 2820`), experienced a smaller final lateral displacement (`true dy = 78.2 / 72.2 mm`), and re-grasped via `arm_only` at `ticks 3124 / 3071`. Thus `F7 s0/s1` are strictly non-comparable across `B1` and `H1`.

---

## 2. Priority Mechanism Breakdown: Why `D34 F3 s5 B1` Reached Strict 42 s Physical Delivery via `BASE` at `t_rem = 15.12 s` Yet Claimed Late (`42.33 s`)

1. **Pre-Recovery State (`tick 2688`, `step 19240`, `origin = 5800`, `t_rem = 15.12 s`)**:
   - The cube was resting cleanly on Table B (`sup = 4`, `pad = 0`, `feet = 15`, `obj_spd = 0.00001 m/s`).
   - True lateral offset was `true_dy = 0.1577 m` (actually inside `H1`'s `0.165 m` `ARM` envelope!), while deployable observation noise shifted `obs_dy` by `+10.3 mm` to **`0.1680 m`**. `B1` (whose static threshold is `0.095 m`) chose `base_reposition` (`t_need = 15.5 s`, which `B1` does not enforce as a hard veto).
2. **Why Physical Delivery Completed Before `42.000 s` (`fork -> first_qual_win_end = 13.342 s < 15.12 s`)**:
   - **`WALK_EXEC` (`tick 2688 -> 2988`, `3.00 s`)**: Short 3-waypoint base shift to `[-0.0053, 1.0099]` (`~0.11 m`), leaving the cube well-aligned in front of the robot.
   - **`REGRASP_B` (`tick 2988 -> 3532`, `5.44 s`)**: `close_cmd` at `33.250 s` (`step 22425`), `first_dual_pad` at `33.458 s` (`step 22529`, `+6.578 s` after fork), `lift >= 0.580 m` at `34.558 s` (`step 23079`).
   - **`CHECK_ALIGN_B` (`tick 3532 -> 3533`, `0.01 s`)**: Measured `obs_dy = 0.0836 m <= 0.095 m`, so `B1` **did not trigger a second base walk**.
   - **`PRE_PLACE -> DESCEND_PLACE -> RELEASE` (`tick 3533 -> 3987`, `4.54 s`)**: `reopen_cmd` at `39.880 s` (`step 25740`), `pad_detach` at `40.024 s` (`step 25812`), and the **first 100-frame qualified window `[25812, 25911]` completed at `40.222 s` (`step 25911`)** — **`1.778 s` before `42.000 s`**, remaining continuously qualified through `[20900, 21000)` (`at42 = True`, `post4200_active_cmds = 0`).
3. **Why the Closed-Loop Claim Overshot `42.000 s` by `0.33 s` (`claim_tick = 4233`, `verified_claim42 = False`, `late_claim = True`)**:
   - After `RELEASE` (`tick 3987 -> 4022`, `0.35 s` fixed open dwell), `B1` executed **`RETRACT` (`tick 4022 -> 4198`, `1.76 s`)** — physical retract criteria were met at `41.734 s` (`step 26667`), and the FSM exited `RETRACT` at `41.98 s`, leaving only `0.02 s` before `42.00 s`.
   - `VERIFY_TERMINAL` (`tick 4198 -> 4233`, **`0.35 s`**) requires `35` ticks of filtered stability confirmation before emitting `DONE`, pushing the claim to **`42.33 s` (`tick 4233`)**.
   - Thus, the **post-release overhead (`0.35 s` release dwell + `1.76 s` retract + `0.35 s` verify = `2.46 s`, or `2.11 s` after `first_qual_win_end`)** separated **physical placement success (`13.34 s` from fork, `at42 = True`)** from **closed-loop on-time verified claim (`15.45 s` from fork, `verified_claim42 = False`)**!
4. **Why `D34 F3 s5 H1` Cannot Be Paired Against `B1`**:
   - `H1` released `1.35 s` earlier at `D2_pre_release` (`tick 2303` vs. `B1`'s `tick 2438`), encountered a larger Table-B displacement (`obs_dy = 0.2091 m`), and entered `D3_recover_b` at `tick 2556` (`t_rem = 16.44 s > 15.5 s`), where `H1` also attempted `base_reposition` and timed out unclaimed (`final_phase = VERIFY_TERMINAL`).

---

## 3. Implications for A2 Experimental Design

1. **Physical placement (`at42`) and closed-loop on-time claim (`verified_claim42`) diverge materially across `[10.8, 15.5) s`**: In `D34 F3 s2 H1` (`ARM`, `14.48 s`), `D34 F3 s5 B1` (`BASE`, `15.12 s`), and `D34 F7 s1 B1` (`ARM`, `11.29 s`), physical delivery finished between `40.038 s` and `40.688 s` (`at42 = True`), yet retract + terminal verification prevented an on-time claim (`verified_claim42 = False`). Therefore, **A2 MUST evaluate `at42` and `verified_claim42` as two distinct primary endpoints** and never infer remaining-time margins from geometric end-of-episode error.
2. **Fork insertion in A2 must cover BOTH H1-permitted (`ARM` with `t_rem >= 10.8 s`) and H1-refused (`BASE` with `t_rem < 15.5 s`) states** from identical cold-start prefixes under Parallel Two-Station Oracle truth (separating deployable observation noise and L-station geometry to future studies).
