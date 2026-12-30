# R40 Protocol: Reference-Windup Safety, Coupled Recovery Docking, and Post-Active Overlap Handoff

**Branch**: `research/r40-agy`  
**Parent baseline**: `origin/research/r39-overlap-codex` (`bbeffdefffb93abc5ad9198b2e4c23d9a751e219`)  
**Frozen native testbed**: `tail.PLANT` (`SHA-256: 56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`, identical to R38/R39)  
**Frozen controller & skills**: System0 OCS2 DDP/MRT + WbcBridgeCore + RL locomotion (`policy.pt`), `G1`, `H1`, `C2`, `R1`, async XR (`0 / 40 ms`), native MuJoCo safety protections, and `ENDPOINTS.md` independent 42 s scorer — **100% unchanged**.

---

## 1. Core Scientific Question

Under a strictly frozen low-level robot controller, motion skill library (`G1`), pre-write arbitrator (`R1`), deployable noisy perception, and native safety protections, can an Execution Harness that monitors **closed-loop reference windup**, plans **coupled dual-envelope recovery docking**, verifies **multi-frame terminal stability**, and executes **post-active early-overlap recovery handoff** significantly improve:

1. **Physical safety** (eliminating native first-pick wrist-to-table collisions without sacrificing grasp/lift reliability), and
2. **42-second strict independent physical delivery** (`at42`) and **safe delivery with measured exit** (`delivered_exit42`)?

---

## 2. Mechanistic Taxonomy Grounded in R36–R39 Empirical Failures

Across R37, R38, and R39 (76 started episodes, 23 non-deliveries), 22/23 (95.7%) of all non-deliveries fall into five concrete mechanisms:

| Mechanism | Historical Share (R37–R39) | R40 Harness Component (Deployable Inputs Only) |
|---|---:|---|
| 1. First-pick reference-windup wrist-table collision | 2/23 (+3 in R34; caused R37 & R39 halts) | **`WG`** (`windup.py`): tracks confirmed downward reference vs measured TCP drop (`windup_debt_mm`), progress stall, and deployable wrist capsule clearance; transitions stalled wound-up graspable descents to `CLOSE_GRIP` (or safe abort if ungraspable). |
| 2. Table B BASE recovery double-reposition timeout/refusal | 10/23 (43.5%) | **`CD`** (`docking.py`): docks at the shared reach-envelope midpoint whenever both `grasp_xy` and `slot_b` lie within safe arm envelope (`|dy| <= 135 mm`, `dx in [380, 445] mm`), eliminating the 3.24 s second base reposition and calibrating single-dock BASE budget to `12.8 s` (`12.0 s` with REC). |
| 3. Tight-margin SL ARM recovery timeout | 6/23 (26.1%) | **`EO`** (`overlap_v2.py`): fixes R39's same-tick guard bug (requires 1st `RETRACT` confirmed active and idle before consuming the one-shot overlap opportunity) and skips redundant `GRIP_OPEN` in `REGRASP_B_OPEN` when `grip_q.mean() >= 0.040`. |
| 4. Single-frame noisy vision false time refusal | 3/23 (13.0%) | **`MV`** (`verify.py`): delays irreversible `unrecoverable_time_infeasible_b` by up to 15 ticks (150 ms) until >= 2 fresh unique-source frames confirm `xy_err > 15 mm` and median > 15 mm (never relaxes `placed_ok`). |
| 5. Transient pre-grasp stance exception | 1/23 (4.3%; halted R38) | **`S30`** (`research/r39/stance.py`, common baseline for all R40 arms). |

---

## 3. Composable Arms for Single-Factor Ablation

All arms share identical frozen `System0`, `G1`, `H1`, `C2`, `R1`, `S30`, async XR transport, noisy deployable camera stream, and `ENDPOINTS.md` independent physical scoring:

| Arm | Enabled Components | Scientific Role |
|---|---|---|
| `BASE` | `H1 + C2 + S30` | Serial baseline without REC (matches R39 `S30`) |
| `BASE_REC` | `H1 + C2 + S30 + R38_REC` | Serial control with REC (matches R39 `P01`) |
| `WG_ONLY` | `BASE_REC + WG` | Isolates Reference-Windup Grasp Guard (`WG`) |
| `CD_ONLY` | `BASE_REC + WG + MV + CD` | Isolates Coupled Dual-Envelope Docking (`CD`) + Multi-Frame Verify (`MV`) |
| `EO_ONLY` | `BASE_REC + WG + EO` | Isolates Fixed Post-Active Early-Overlap Handoff (`EO`, fixed R39 `P11`) |
| `H40` | `BASE_REC + WG + MV + CD + EO` | Full R40 Execution Harness |

---

## 4. Strict Information, Safety, and Experimental Boundaries

1. **Zero ground truth in policy**: All four new mechanisms consume only deployable `FEED` rows (`row[8:17]` proprioception, `row[30:38]` noisy vision/proxies, `row[41:46]` locomotion status) plus confirmed command history from `sent()` / `ingest()`.
2. **Zero controller or protection changes**: `tail.PLANT` SHA-256 and all 11 original controller assets are verified before every batch; native MuJoCo collisions always terminate the episode with `safety_stop = 1, at42 = 0`.
3. **Strict Dev vs Held-Out separation**:
   - **Stage `40M1` (Mechanistic Proof Pairs)**: Targeted historical failure regimes (`39G0-05 F1`, `R37-V17 SL`, `R37-D05 F3`, `39G0-02 F3`, `39G0-03 F3`, `R38-NR02 SL`, nominal `F1`) — explicitly labeled DEV / mechanistic proof, NEVER pooled into held-out confirmation statistics.
   - **Stage `40H1` (Held-Out Paired Confirmation, 24 blocks = 48 cells)**: `H40` vs `BASE_REC` on 100% never-executed `(phase, shift)` pairs in `[-40, +40]` even and 100% brand-new SHA-256-derived `vision_seed`s disjoint from all 162 R36–R39 seeds, balanced across `0 / 40 ms` delay and arm order, frozen in git prior to cell 1.
   - **Stage `40A1` (Held-Out Single-Factor Ablation, 12 blocks = 24+ cells)**: Fresh disjoint blocks isolating `WG_ONLY`, `CD_ONLY`, and `EO_ONLY` against `BASE_REC` on F3, SL, F2/F4/F6, and F1 strata.
4. **Episode-level vs Batch-level Stop Policy**:
   - Episode native safety stops terminate that episode immediately, verify via `protective_prefix()` and `alarm-contacts.csv`, and score `at42 = 0, safety_stop = 1` without hiding or retrying — enabling fair paired A/B evaluation of safety mechanisms against an unguarded control.
   - Any system-integrity violation (unauthorized write, `false_public`, replay mismatch, lock/asset drift, archive error, or technical exception) halts the entire batch immediately.
5. **Primary Endpoint**: Strict 42 s independent physical delivery (`at42`, relative steps `[20900, 21000)` all Table B support, 0 pad contact, XY <= 15 mm, speed < 15 mm/s, valid grasp-lift-detach chain, safe). Secondary endpoints: `delivered_exit42`, `signed_success`, `full_acceptance`, `safety_stop`, `min_wrist_a_mm`, recovery count, wall/sim cost per delivery.
6. **Statistics**: Exact two-sided McNemar test on discordant pairs, stratified paired bootstrap 95% CI (10,000 resamples, seed 40024), worst/best bounds for any unknown/unstarted cells, and full independent zero-native-dependency recount (`python3 -S -B -m research.r40.recount`).

---

## 5. Protocol Addendum (Post-`40H1` Mechanistic Discovery -> `H40_V2`, `40M2`, `40H2`, `40A1`)

The original Sections 1–4 above were frozen before cell 1 of `40M1` / `40H1`. Two empirical observations during execution led to transparently separated follow-up commits (every stage remained frozen in git prior to its first physical cell):

1. **Universal Pre-Write Stance Hold (`R40_STANCE_HOLD`, frozen prior to `40M1`/`40H1`)**:
   - A 4-cell pre-`40M1` diagnostic hit an uncaught `ValueError("stance gate")` in `mobile.py` at tick 4162 (`DESCEND_PLACE`) when arm-table contact sway momentarily reached `38.7 mm/s > 35 mm/s` (R39 `S30` only guarded the first `PRE_GRASP`).
   - Adding a universal pre-write stance hold (`MAX_STANCE_HOLD_TICKS = 30`, applied identically across all R40 arms including `BASE_REC`) resolved this system exception cleanly with zero controller or threshold changes; the diagnostic output was preserved unaltered outside the repository.
2. **Two New Physical Failure Mechanisms Discovered in `40H1` (`H40` v1 vs `BASE_REC`, 20 fresh pairs)**:
   - `40H1` tied on `at42` (`17/20` vs `17/20`) while improving `delivered_exit42` (`16/20` vs `15/20`) and speed (`+0.975 s`, `p = 0.0386`).
   - Forensic inspection of all three `H40` v1 non-deliveries (`R40H1_07`, `R40H1_10`, `R40H1_12`) uncovered two previously unrecognized execution bottlenecks:
     - **Phantom-drop from frozen `VisionStream` 26.0 mm jaw proxy ceiling (`R40H1_07`, `R40H1_12`)**: on sideways 44 mm cube grasps, the robot physically lifted the cube to `604.6 mm` with `16.0 N` pad force, yet jaw width read `26.918 mm` and `26.047 mm` (exceeding frozen `VisionStream`'s `26.0 mm` ceiling by `0.918 mm` and `0.047 mm`), triggering a false `unrecoverable_drop_off_table` abort. Motivated **`PD`** (`grasp_verify.py`: multi-modal grasp-hold cross-verification requiring `force >= 5.0 N`, `jaw in [8, 36] mm`, `obj_z >= 575 mm`, `tcp-obj <= 55 mm`).
     - **Mid-air waypoint polishing overhead (`R40H1_10`)**: `2.67 s` spent polishing `PRE_PLACE` / `REGRASP_B_PRE` high above the table caused a ~0.6 s miss at 42 s. Motivated **`WH`** (`grasp_verify.py`: early waypoint-to-descent handoff at `tcp_z >= 595 mm`, `xy <= 22 mm` in `PRE_PLACE` / `18 mm` in `REGRASP_B_PRE`), paired with a calibrated D3 recovery time budget (`8.2 s` ARM / `11.0 s` coupled BASE) forming **`H40_V2`**.
3. **Disjoint Validation & Ablation Matrix (130 Total Sealed Cells)**:
   - **`40M1`** (12 cells, DEV): targeted historical mechanism proof pairs (`BASE_REC`, `WG_ONLY`, `CD_ONLY`, `EO_ONLY`, `H40`).
   - **`40H1`** (40 cells = 20 fresh pairs, Held-Out #1): `BASE_REC` vs `H40` (v1).
   - **`40M2`** (6 cells = 3 pairs, DEV): `H40` vs `H40_V2` mechanism check on the three `40H1` SL failures (`R40H1_07/10/12`) — strictly DEV, never pooled into held-out metrics.
   - **`40H2`** (40 cells = 20 brand-new disjoint pairs, Held-Out #2): `BASE_REC` vs `H40_V2` on frozen post-calibration SHA, disjoint in both `(phase, shift)` and `vision_seed` from R36–R39 and `40H1`.
   - **`40A1`** (32 cells = 8 brand-new disjoint blocks × 4 arms `{BASE_REC, WG_ONLY, H40, H40_V2}`, Held-Out Ablation): single-factor ablation ladder on frozen post-calibration SHA, disjoint from R36–R39, `40H1`, and `40H2`.
   - **Pre-specified Pooled Fresh Held-Out `H40_V2` Contrast**: `40H2` (20 pairs) + `40A1` (`BASE_REC` vs `H40_V2`, 8 pairs) = **28 strictly disjoint pairs** evaluated on the identical frozen execution commit. DEV stages (`40M1`, `40M2`) are always reported separately.
