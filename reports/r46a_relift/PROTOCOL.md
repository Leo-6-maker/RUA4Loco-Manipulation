# R46-A6 Pre-Registration Protocol: B-Table Post-Relift `LIFT_handoff` Sync Diagnostic Draft

**Status**: `OFFLINE_DRAFT_ONLY — ZERO_PHYSICAL_LAUNCH_AUTHORIZATION`
**Branch**: `research/r46a-agy-relift` (parent commit `4ca7c0fbf575f4e0c00643e37f5055ffa360e939`)
**Charter Reference**: `origin/review/r46-next-agy-codex:docs/plans/R46A_NEXT_AGY.md` (`72af1b1998f362dbd5773bbc3473e468e387e318`)
**Current New Physical / Hardware Launches**: `0` (does NOT share launch quota with Codex Table-A line)

---

## 1. Frozen Assets & Code Identity

Every physical substrate and safety contract remains 100% frozen: System0, RL gait controller, OCS2/MPC, MRT, WBC, arm PD, G1 skills, WG v2, stance/docking/nose-backoff guards, vision noise/delay streams, R1 task scoring, 42.0 s deadline, authority contract, and terminal evaluation. Zero modifications to Table A, regrasp early-close (`V_DS` / `V_Cap2`), release thresholds (`H` / `P` archived), RT/TV/MF, or speeds.

| Artifact | Path | SHA-256 |
|---|---|---|
| Frozen R46-A6 Policy | `research/r46a_relift/policy_a62.py` | `5c050963bb7a7af7eecde6c4d8d49c27370f11bdd72ad3d1d644b2f1f3786909` |
| A6.1 Timeline (260 V) | `reports/r46a_relift/b_timeline.csv` | `6b4a06fd65ba7f663969766aae79252e1ec55090c0db731bc3141776cdceb6a5` |
| A6.1 Loss Budget | `reports/r46a_relift/loss_budget.csv` | `bface21bcc44af248110ac995fb81214e5ffd742c2f2699f4f69b289cbd96f34` |
| A6.2 Pre-Decision Visible Votes | `reports/r46a_relift/visible_votes.csv` | `31459b4f13e7917fb01a325697ddcb8a87f48fad03aeb397d869065fc1f68e63` |
| A6.2 Pre-Outcome 12x2 Sync Draft | `reports/r46a_relift/sync_draft_candidates.csv` | `09a41422bdb9fe94220c44c39839fd0e182aa75080ef1ad0eb6b4ac3ea7a063d` |
| A6.2 Independent Outcome Score | `reports/r46a_relift/score_only.csv` | `c773df8743dd4dcde3b4b09fe9f2abc9937abf47ceb328429e2ff9b96623c891` |
| A6.3 Retract-Dip Events (372 rows) | `reports/r46a_relift/retract_events.csv` | `978909e220da73950b82054a55fd8b84088bedf4881c71d3228d210a55282f45` |
| A6.4 123-Run 3D Physical Margins | `reports/r46a_relift/lift_state_audit.csv` | `61dccb7d131bb5f05d661f0abf28f7dbd6ce86094626afc0690c943374872346` |
| A6.4 22 Uncovered Relifted Fails | `reports/r46a_relift/uncovered_relift_fails.csv` | `155f0ef64aaaf7a8842584ae5f08e5b36963173644da86d0bce0cc75fb4bb289` |
| A6.4 12-Source Packet-Exact Prefix Check | `reports/r46a_relift/prefix_check.csv` | `a8bbf507775f427c39ae385c4ece15ebbb27314464b3806b64a4f944e41ae46e` |
| A6.4 24-Cell Counterbalanced Sync Draft | `reports/r46a_relift/sync_draft_24cells.csv` | `d15de9b90623b2316028994dda46cd0d569db84dec559b541039a0e05de9a2fb` |

---

## 2. Single Recommended Candidate & Rejected / Archived Alternatives

1. **Recommended Single B-Table Candidate — `LIFT_handoff`** (`R46A6ReliftPolicy(req, "LIFT_handoff")`):
   - **Scope**: Strictly inside `REGRASP_B_LIFT`, ONLY AFTER at least 1 upward lift command has been confirmed `active -> idle` via dedicated `LiftStep` tracking keyed by `(epoch, version, scope, phase_enter_tick, cid)` (zero `sub_iters` reuse, zero CID/pending pollution).
   - **Frozen Trigger Rule** (derived & locked on `dev_r44_g2` before joining retrospective `R45 M/T`):
     When `V` proposes a subsequent upward move (`op == 1, dz > 0`), all native guards explicitly pass (`auth == 2`, `protected == 0`, `arm_busy == 0`, `pending/writing == None`, `unresolved == False`, `applied_version == goal_version`, `tick < DEADLINE_CMD_CUTOFF_TICK`, `eligible(row)`, `stance_clear(row)`, `margin_cons_mm >= HARD_ABORT_CONS_MM`), AND deployable visible lift qualification ALREADY holds:
     - `n_completed_lift >= 1`
     - `0.0 <= vis_age_ms <= 50.0` (unrounded float; integer source-tick age audited separately)
     - `vis_pad == 3` (dual-pad contact proxy)
     - `vis_sup == 0` (table-free)
     - `vis_obj_z >= 580.0 mm` (unrelaxed lift height threshold)
     - `tcp_z >= 600.0 mm` (clean table clearance margin before `PRE_PLACE`)
   - **Emitted Action**: Transition `phase = "CHECK_ALIGN_B"` with `IDLE` (`op == 0`) on the handoff tick; do NOT emit a movement packet on that tick, do NOT increment CID or pollute pending/history. The next tick re-observes fresh state and runs full native `CHECK_ALIGN_B`, nose guard, docking check, and `PRE_PLACE` (which immediately moves toward `PREGRASP_Z = 610 mm`).
   - **Offline Verification (`260/260` bit-exact `V` parity, `0` withdrawn)**:
     - Combined SL (`240` V): `113` accepted cmds changed, `15/240 (+6.25 pp)` `at42` rescue ceiling (`10/144` G2, `5/96` M), `98` exposed `at42=1`, `56/240 (+23.33 pp)` `J` ceiling, `470–520 ms` (med `510 ms`) saved before `CHECK_ALIGN_B`.
     - Nominal `T` (`20` V): `10` accepted cmds changed, `0` fails (`10` exposed `at42=1`).
     - Physical lift & 3D margin integrity: **`123/123 (100.0%)`** triggered runs ALREADY satisfy physical ground-truth lift (`min gt_obj_z = 582.45 mm`, `212–352 ms` continuous true lift banked on all 15 rescues), maintain **`min = 61.03 mm` (med `68.64 mm`) 3D OBB lowest-vertex clearance above Table B**, invert `PRE_PLACE` vertical motion from downward (`-11.43 mm` med under `V`, `123/123`) to gently upward (`+6.38 mm` med under `LIFT_handoff`, `123/123`), exhibit **2× lower residual cube speed** (`7.22` vs `15.66 mm/s` med) with identical grip lock (`15.80` vs `15.79 mm`), and have **0/217** float-vs-int-tick 50 ms age boundary diffs. Among the 22 uncovered relifted SL failures, **`19/22 (86.4%)`** were genuinely unlifted (`gt_lifted_ok == 0`) at cmd #1 completion (`15/18 = 83.33%` recall among physically lifted-after-cmd#1 failures).
2. **Falsified & Rejected — `W_entry`**: `CHECK_ALIGN_B -> PRE_PLACE` same-tick `W` handoff with unrelaxed `tcp_z >= 595 mm, xy_err <= 22 mm` only affects `10/240` SL runs (`3/240 = +1.25 pp` rescue ceiling: `G2_107`, `M_034`, `M_037`). Closed; thresholds NOT widened.
3. **Archived — `H` / `P`**: Single-site early-release expansion remains closed.
4. **Deferred / Unconfirmed — Retract-Dip**: Not recommended ahead of `LIFT_handoff`. If ever tested later under a separate single-factor authorization, the minimal clean control MUST compare the identical post-open state with ONLY `dx = 0, dy = 0` on the original first retract packet (preserving original `dz`, `dur`, acceptance tick, and closed loop — NOT `R44 RT`).

---

## 3. Pre-Registered Future Sync Diagnostic Draft (`12` Sources × `2` Arms = `24` Cells)

**Strictly pre-outcome deterministic selection** from `reports/r46a_relift/visible_votes.csv` (`ZERO` outcome, GT, or future columns present). Each independent `V` source's first `REGRASP_B_LIFT` evaluation with `n_completed_lift >= 1` is bucketed by `(vote_handoff, task_rel_ms >= 36500, delay_ms)` and ranked strictly by `SHA-256("R46A6-v1|" + run_id)` ascending:

| Stratum (Pre-Divergence Visible Only) | Quota | Role | Selected `block_id` (`candidate_id`) |
|---|---:|---|---|
| `handoff_ge36p5s__d0` | 3 | Late trigger, `0 ms` delay | `R44_G2_041` (`S_01`), `R44_G2_104` (`S_02`), `R44_G2_050` (`S_03`) |
| `handoff_ge36p5s__d40` | 3 | Late trigger, `40 ms` delay | `R44_G2_116` (`S_04`), `R44_G2_089` (`S_05`), `R44_G2_084` (`S_06`) |
| `handoff_lt36p5s_ctrl__d0` | 2 | Early normal trigger control, `0 ms` | `R45_M_091` (`S_07`), `R44_G2_052` (`S_08`) |
| `handoff_lt36p5s_ctrl__d40` | 2 | Early normal trigger control, `40 ms` | `R45_M_052` (`S_09`), `R44_G2_042` (`S_10`) |
| `no_handoff_ctrl__d0` | 1 | Non-trigger negative control, `0 ms` | `R45_M_045` (`S_11`, `vis_obj_z=576.97 mm`) |
| `no_handoff_ctrl__d40` | 1 | Non-trigger negative control, `40 ms` | `R45_M_039` (`S_12`, `vis_obj_z=550.83 mm`) |

*Note*: The `36.5 s` cut is solely a pre-divergence stratification boundary for the diagnostic matrix and is **NEVER** part of `LIFT_handoff` runtime logic.

### 3.1 Packet-by-Packet Clipped-Prefix Verification & Counterbalanced 24-Cell Schedule

- **Exact Pre-Fork Parity (`reports/r46a_relift/prefix_check.csv`)**: Replaying `V` and `LIFT_handoff` over clipped prefixes `[0 .. fork_tick]` verifies **`38,609` pre-fork packets** packet-by-packet across all 12 candidates (`12/12` byte-exact match across `V`, `LIFT_handoff`, and sealed archive; `12/12` real EOF clean with `real_exc_type = NONE`, zero hardcoded EOF constants).
- **Fork & Negative-Control Invariants**: All `10/10` triggered candidates emit distinct payloads at `fork_tick` (`V` matches sealed `events.csv` `OP_MOVE_ARM` cmd #2 to `< 1e-6`, `LIFT_handoff` emits `IDLE` -> `CHECK_ALIGN_B` with zero CID/pending/writing/sub_iters pollution). Both negative controls (`S_11` `R45_M_045`, `S_12` `R45_M_039`) stay **100% bit-exact from tick `0` through episode end (`4,025` & `3,267` packets)**.
- **Counterbalanced Schedule (`reports/r46a_relift/sync_draft_24cells.csv`)**: 24 cells alternating `(V, LIFT_handoff)` vs `(LIFT_handoff, V)` (`6/6` per arm × position), carrying `prefix_sha256`, `fork_payload_sha256`, `authorization = NONE`, `launches = 0`, `result = NOT_RUN`, and **ZERO outcome columns**. Source overlap with Codex `C7_DRAFT.csv` (`16` Table-A onset sources) is **`0 / 12`**.

---

## 4. Required Per-Cell Logging & Hard Go / No-Go Gates (Upon Future Authorization)

1. **Arms per source**: Paired same-state replay of frozen `V` vs `LIFT_handoff` from the identical sealed pre-divergence checkpoint (total `24` sync cells; `0` launched now).
2. **Mandatory logged fields per cell**:
   - Pre-divergence prefix parity hash & exact `fork_tick`
   - Actual emitted action & acceptance evidence (`IDLE` handoff vs `V` cmd #2, subsequent `CHECK_ALIGN_B` / `PRE_PLACE` / `DESCEND_PLACE` packets)
   - `last_open_accept_ms`, `last_detach_ms`, post-open recontact indicator & pad steps
   - Physical `at42` (42.0 s safe physical delivery)
   - `delivered_and_measured_retract` (delivery with verified post-release retraction)
   - Sync `J` MUST be recorded as **`NA`** (never fabricate async `J` from sync runs!)
3. **Hard Stop / No-Expansion Rules**:
   - Any native safety stop / protection trigger -> immediate global STOP.
   - Any divergence on the 2 `no_handoff_ctrl` pairs (`S_11`, `S_12`) -> STOP & audit before any further run.
   - If the 10 triggered sync pairs produce **zero attributable physical `at42` rescues**, **no net `at42` gain** (`wins <= losses`), OR **net regression in `delivered_and_measured_retract`** (`retract_losses > retract_wins`) -> **DO NOT EXPAND** to async main matrix; record negative physical result cleanly.
4. **Future Async Planning Power Reference** (exact two-sided McNemar binomial test, for reference only if sync diagnostic passes):
   - `6 wins / 0 losses`: `p = 0.03125`
   - `7 wins / 0 losses`: `p = 0.015625`
   - `8 wins / 1 loss`: `p = 0.039062`
   - `9 wins / 1 loss`: `p = 0.021484`
   - `10 wins / 2 losses`: `p = 0.038574`

---

## 5. Pure-Stdlib Reproducibility Command

```bash
python3 -S -B -m research.r46a_relift.recount | diff -u reports/r46a_relift/recount.json -
uv run --locked pytest -q tests/r46a_relift
```
