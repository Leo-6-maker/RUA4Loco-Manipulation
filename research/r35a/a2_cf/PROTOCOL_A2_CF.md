# SYS0-R35-A2-CF Pre-Launch Protocol: 7-State, 25-Cell Same-State Counterfactual Study

**Charter Authority**: `docs/plans/R35A_COUNTERFACTUAL.md` & `reports/SYS0_R35_A2_REVIEW.md` (`origin/main` `0f530536e57cb074020c9ce708fa5781ecd5817e`)  
**Frozen Matrix**: [`research/r35a/a2_cf/a2_cf_matrix.json`](a2_cf_matrix.json) (`SHA-256 = 6d3dd17d15e66d0236afb7ed8874b1be16b3a432dc0fa1918609d691cdf4f3ac`)  
**Lock Manifest**: [`research/r35a/a2_cf/a2_cf_lock_manifest.json`](a2_cf_lock_manifest.json)  
**Pre-Launch Homologous Audit**: [`reports/r35a/a2_cf/prelaunch_7state_table.csv`](../../../reports/r35a/a2_cf/prelaunch_7state_table.csv), [`reports/r35a/a2_cf/prelaunch_homologous_audit.json`](../../../reports/r35a/a2_cf/prelaunch_homologous_audit.json)  
**Pure-Stdlib Verifier**: `python3 -I -B research/r35a/a2_cf/verify_a2_cf.py`

---

## 1. Scientific Questions & Fixed Denominators

This study executes **exactly 25 independent cold-start runs** across the **7 admitted states** from A2-S (`910eb2bf`), representing **18 unique `(state, initial_action)` pairs + 7 natural parity checks** (never double-counting parity pairs as independent `n`), with **ZERO reruns**, **ZERO additional screening starts**, **ZERO T1 physical sampling**, and **ZERO modification** to frozen controllers, `G1`/`H1` thresholds, or the `42.0 s` (`tick = 4200`) task deadline:

- **Question 1 — Does `H1`'s `15.5 s` refusal gate cause premature refusal? (Denominator: 3 `out_of_domain` states: `A2C_01`, `A2C_07`, `A2C_22`; `t_rem = 13.39–14.15 s`)**
  - Branches per state: `orig_H1` (natural refusal, original 120-step short HOLD), `HOLD` (44 s extended HOLD safety/cost baseline), `BASE` (single intervention bypassing ONLY this D3 time veto). **Out-of-domain `ARM` is strictly forbidden.**
  - Even one compliant, active-recovery, causally verified `BASE` delivery (`final_credible_delivery_42 = True`) falsifies `15.5 s` as a universal necessary lower bound across tested states; physical `at42` vs. on-time `claim_time_credible` splits are reported separately.
- **Question 2 — When `H1` permits `ARM`, does `ARM` suffice and how does `BASE` compare? (Denominator: 4 `in_domain` states: `A2C_03`, `A2C_04`, `A2C_13`, `A2C_21`; `t_rem = 13.22–15.34 s`)**
  - Branches per state: `orig_H1` (natural `permit_ARM`), `HOLD` (44 s extended HOLD), `ARM` (single forced initial `ARM` — parity partner of `orig_H1`), `BASE` (single forced initial `BASE`).
  - Reports win / tie / loss / undecidable separately on physical `at42` and `final_credible_delivery_42`, distinguishes initial `ARM` from `arm_only_throughout` vs. secondary `CHECK_ALIGN_B` base walks, compares completion time only on jointly successful pairs, and reports unrounded path & risk across all allocated cells.

---

## 2. Three Mandatory Pre-Launch Conditions Satisfied

### Condition 1 — Same-State Homology & `used_ids.size()` Proof
- Read-only audit of host `v3_20261226` proves on **7/7 admitted states** that `v3`'s `R35A_PREFIX_SCREEN_STOP=1` dumped `fork_checkpoint_plant.bin` strictly after `used_ids.insert(release_cid)` and strictly before `mode = 3` / `++epoch` / `latch`, shifting ONLY `plant_exec_and_disturbances` double index `7` (`used_ids.size()`) by `+1` relative to pre-command state.
- On an independent copy per state, decrementing index `7` by `1` yields `pre_cmd_derived_all_blocks_sha256`, and reversing (`+1`) reproduces the original `v3` `all_blocks_sha256` bit-for-bit on **7/7** states.
- All 25 new cold-start cells set `R35A_CHECKPOINT_TICK = <fork_tick>` (capturing strictly pre-command), requiring:
  1. **Zero-exception intra-state match** across all branches of each state on `[0, fork_k)` cols `0..62` `<f8`, all 11 plant checkpoint blocks, and immutable pre-decision FSM snapshot;
  2. **Exact bit-for-bit match** against `v3`'s prefix SHA, FSM SHA, and back-derived pre-command 11-block plant SHA;
  3. **Exact parity pairs**: `orig_H1` vs `ARM` over full common horizon on `03, 04, 13, 21`; `orig_H1` vs `HOLD` over common 120 steps on `01, 07, 22`.

### Condition 2 — Independent Causal Scorer v4 (`scoring_a2_cf.py`)
- Preserves untouched `scoring35a_v2.py` and `scoring35a_v3.py`, running v2, v3, and v4 side-by-side per cell.
- **Strictly Causal Claim-Time Evaluation**: slices `< claim_abs_step` before evaluating `claim_time_credible` and `false_claim_at_claim_time`, guaranteeing post-claim loss, missing tails, or late stops NEVER retroactively alter claim-time judgments. Separates `unverifiable_missing_or_contradictory_evidence` from `false_claim_proven`.
- **Action-Bound Active Recovery Chain**: binds `active_recovery_required` to `initial_action in ("ARM", "BASE")` (covering in-domain `orig_H1`!), forbids `HOLD`/refusal from earning delivery acceptance, and verifies strictly post-fork ordered `close_grip -> new_pad3 -> single-frame suspended lift (pad==3, sup==0, z>=0.580) -> open_grip -> detach -> 100-frame stable place` with zero unintended slip.
- **Strict Event-Clock & Deadline Compliance**: requires `step == origin + 5 * tick`, monotonic timestamps, and unique accepted `cid`; rejects `final_credible_delivery_42` whenever `tick4200_active_cmds > 0` while reporting raw `at42` separately; audits `tick == 4199` commands and `prior_arm_motion_continuation`.
- All 7 probes in `reports/audit_r35/A2_PROBES.md` §2 and both matrix-tampering probes in §3 are automated in `tests/r35a/test_a2_cf.py`.

### Condition 3 — Hardened Execution & Self-Held Exclusive Lock
- `research/r35a/a2_cf/run_a2_cf.py` acquires and holds `fcntl.flock(LOCK_EX | LOCK_NB)` on `$HOME/.cache/rua/r35-physics.lock` **directly inside the runner process across all 25 child runs** until exit (or verifies an explicitly inherited lock fd matching inode/dev) — never merely probing lock-busy, and never double-wrapping with an outer `flock`.
- Live-hashes on-disk `testbed35a_a2` (`c5a5650126cb86e8...`) and all 10 frozen assets before launch.
- Explicit plant environment per cell: `ASYNC_REALTIME=0`, `R35A_PREFIX_SCREEN_STOP=0`, `R35A_FREEZE_TASK_TICK=4200`, `R35A_EXTRA_CYCLES=280` (44 s observation tail; deadline remains 4200), `R35A_CHECKPOINT_TICK=<fork_tick>`, `R35A_EXTEND_HOLD=1` ONLY for `HOLD` (`0` for `orig_H1`, `ARM`, `BASE`).

---

## 3. T1 Scope Boundary

`T1_in` and `T1_out` (`0/4` in A2-S) are **NOT** resampled or substituted in this campaign. A separate paper-only T1 design proposal grounded in `A2C_31` (`tick=2959`) is delivered alongside the 25-cell report for independent future review; no `10.8 s` threshold calibration is performed without real paired T1 data.
