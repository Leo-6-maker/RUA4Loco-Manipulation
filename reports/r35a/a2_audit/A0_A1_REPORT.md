# R35-A2-CF Supplemental Raw Archive Audit (A0) & Historical Budget Sensitivity (A1)

**New Physics Runs**: **`0`** · **Real Main-Endpoint Flips (`v5` vs `v4`)**: **`0/25`**  
**Raw `[0, fork_k)` Prefix Exact Match (`v3` + 25 branches)**: **`25/25`** (`states.bin` 0..62, `ticks.bin` non-wall, `events.csv` non-wall, exact pre-RELEASE `used_ids` **SET**, `disturbance_log.csv`, 11/11 intra-state raw plant blocks, immutable FSM snapshot)  
**Raw Parity Pairs Exact**: **`7/7`** (4 full-horizon natural ARM pairs + 3 common 120-step refusal pairs)  
**Rebuilt Summary Check (`verify_a2_audit.py`)**: **`episodes_a2_cf.csv` -> `paired_7state_summary.csv` exact match** (`Q1 BASE 0/3 at42 / 0/3 cred`; `Q2 ARM 4/4 at42 / 3/4 cred` vs `BASE 3/4 at42 / 2/4 cred`)

---

## 1. First Verdict Check: Zero Real Flips Under Hardened Scorer v5 (A0.3)

Running supplemental scorer `v5` (`research/r35a/a2_audit/scoring_a2_v5.py`, resolving all 9 CPU probes in `A2CF_RECOUNT.md`: `epoch_back`, `bad_time`, `late_walk`, `at4200`, `no_prefix`, `gap`, `missing_lift`, `after_claim`, `control`) across all 25 real A2-CF raw trajectories produces **`0` verdict flips** relative to `v4` (`at42`, `active_recovery_chain_complete_42`, `claim_time_credible`, `final_credible_delivery_42`, `false_claim_at_claim_time` are 25/25 identical). Across all 25 runs:
- `prefix_coverage_ok = 25/25`, `integrity_ok = 25/25`, `event_time_consistent = 25/25`, `event_epoch_consistent = 25/25`, `walk_first_use_past_deadline_count = 0`, `tick4200_active_cmds = 0`, `safety_stop = 0/25`.
- Explicitly comparing `at42` across `v2/v3/v4/v5` reveals the exact `3` short-HOLD missing-window differences (`A2CF_01_orig_H1, A2CF_07_orig_H1, A2CF_22_orig_H1`): `v5/v4 = NA` vs `v3/v2 = False` (preserving `NA` on short refusals).

---

## 2. A0.1 Export Errata & 80 Reconstructed Decision Records

- **True `wall_s` Restored** ([`a0_episodes_errata.csv`](a0_episodes_errata.csv)): True per-cell wall clock from each run's independent `agent_report.json` spans **`17.453 s` to `28.050 s`** (fixing `run_a2_cf.py`'s outer-loop `26.276 s` copy bug). Every row links back via `run_id`, `source_evidence_sha256`, and `source_episodes_row_sha256`.
- **80 Reconstructed Decisions** ([`a0_events_reconstructed.jsonl`](a0_events_reconstructed.jsonl), [`a0_events_summary.csv`](a0_events_summary.csv)): `old_final_phase` is separated from true `decision_tick_phase`, `phase_enter_tick`, and `post_decision_phase` (reconstructed from raw `agent_report.json:trace`). Requests emitted at the decision tick (`release`, `cancel`, `inhand_polish` `submit`, and `CHECK_ALIGN_B -> PRE_PLACE` same-tick fallthrough `submit`) carry raw `request_id`, `epoch`, and `plant_sim_time` from `events.csv`; pure FSM decisions returning `noop_pkt` leave `request_id` and `epoch` explicitly empty/null with provenance `none_pure_fsm_decision_noop_at_tick`.

---

## 3. A0.2 Raw `[0, fork_k)` Prefix, `used_ids` Set & Parity Audit

Full cell-by-cell proof in [`a0_prefix_raw_audit.csv`](a0_prefix_raw_audit.csv) and [`a0_prefix_raw_audit.json`](a0_prefix_raw_audit.json):
- **25/25 Exact Raw Prefix**: Comparing every branch against `v3_20261226` on `[0, fork_k)` confirms zero divergence (`max_abs_diff = 0.0`) on `states.bin` cols `0..62`, `ticks.bin` cols `0..2, 4..23`, `targets.csv` `< fork_sim_time`, `events.csv` non-wall cols, **exact pre-RELEASE `used_ids` SET equality** (not merely set size), `disturbance_log.csv`, and `fork_checkpoint_agent_immutable.json`.
- **Raw vs Derived Plant Checkpoint (11 Blocks)**: Among A2-CF branches of each state, **11/11 raw blocks** match identically (excluding only `feed_pre_cmd[3]` wall-clock `mono_ns`). Against `v3_20261226`, **10/11 raw blocks** match directly, and the sole raw difference in `plant_exec_and_disturbances` is index 7 (`used_ids.size()`) being `+1` in `v3` because `v3` dumped after `used_ids.insert(cid)` on `OP_RELEASE`; pre-command derived match is 11/11.
- **7/7 Raw Parity Pairs**: All 4 natural ARM pairs (`03, 04, 13, 21`) match bit-for-bit across full horizon (`states.bin` 0..62, `ticks.bin` non-wall, `events.csv` non-wall, `used_ids` set, `markers.csv`, `disturbance_log.csv`); all 3 refusal pairs (`01, 07, 22`) match across the common 120-step post-fork segment `[0, fork_k + 120)`.
- **Explicitly Unlogged Fields in `v1_20261226` Archive**: Per-tick agent-side `visible_obs` and pre-IPC `non_empty_proposals` for `0 <= tick < fork_tick` were **`not_logged_in_v1_archive`** (raw-logged only at `fork_tick` in `fork_checkpoint_agent_immutable.json` + `feed_pre_cmd`, and plant-received commands in `events.csv`). No reconstructed stream is mislabeled as raw archive data; full per-tick `agent_stream.csv` logging is enabled in `T1-S2`.

---

## 4. A0.4 Micro-Anatomy of the 6 Key Trajectories

Full milestone and 42 s vs 44 s table in [`a0_anatomy_6runs.csv`](a0_anatomy_6runs.csv):

| Run | `close` | `lift` | `open` | `place100` | `exit_RET` | `claim` | `low100` | 42 s `(phase, busy, pad, sup, xy_mm, ee_z)` | 44 s `(phase, pad, sup, xy_mm, ee_z)` |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `A2CF_13_ARM` | `5.640` | `6.948` | `11.810` | `12.240` | `—` | `—` | `14.260` | `(RETRACT, arm=True, p=0, s=4, 3.647, 0.616)` | `(RETRACT, p=0, s=4, 3.647, 0.6241)` |
| `A2CF_04_BASE` | `6.740` | `8.090` | `14.180` | `14.580` | `—` | `—` | `—` | `(RETRACT, arm=True, p=0, s=4, 2.493, 0.5762)` | `(RETRACT, p=0, s=4, 2.493, 0.5973)` |
| `A2CF_13_BASE` | `6.280` | `7.742` | `—` | `—` | `—` | `—` | `—` | `(DESCEND_PLACE, arm=True, p=3, s=4, 0.855, 0.5371)` | `(DESCEND_PLACE, p=3, s=4, 1.171, 0.5369)` |
| `A2CF_21_BASE` | `5.270` | `6.658` | `10.680` | `11.078` | `12.850` | `13.200` | `13.178` | `(DONE, arm=False, p=0, s=4, 3.37, 0.6219)` | `(DONE, p=0, s=4, 3.37, 0.6229)` |
| `A2CF_03_ARM` | `4.310` | `5.700` | `9.700` | `10.050` | `11.840` | `12.190` | `12.188` | `(DONE, arm=False, p=0, s=4, 1.125, 0.6234)` | `(DONE, p=0, s=4, 1.125, 0.623)` |
| `A2CF_03_BASE` | `6.140` | `7.524` | `11.810` | `12.160` | `13.950` | `14.300` | `14.210` | `(DONE, arm=False, p=0, s=4, 0.937, 0.6233)` | `(DONE, p=0, s=4, 0.937, 0.6233)` |

- **Exact Physical Diagnosis of `A2CF_13_BASE`**: At 42 s (`origin + 20999`), the cube is **already resting on Table B (`obj_support = 4`, `obj_z = 0.5185 m`, `xy_err = 0.855 mm`)**, while **still clamped between both gripper pads (`pad_contacts = 3`, `grip_q = 0.0270 m`)**. `still_grasped_at_42s` reported `False` strictly because that boolean checked suspended midair (`pad == 3 and sup == 0`), NOT table-supported clamping. `open_grip` never triggered because at `tick == 4200` the controller was still in `DESCEND_PLACE` with `arm_busy = True`, `sub_iters = 3 (< 8)`, and `ee_z = 0.5371 m` (`7.10 mm` above `PLACE_Z = 0.530 m`, `0.60 mm` outside `D2`'s `<= 6.5 mm` gate) when active commands froze.
- **Right-Censoring of `A2CF_13_ARM` & `A2CF_04_BASE`**: Neither exited `RETRACT` into `VERIFY_TERMINAL` before tick 4200. On `A2CF_13_ARM`, `ee` had reached `13.186 mm` 3D error (`<= 15 mm` tol, `ee_z = 0.6160 m`), **but `arm_busy = True`** on the 2nd retract spline (`sub_iters = 2`), so `_move_toward` could not exit `RETRACT` before tick 4200 (the prior spline finished by 44 s at `ee_z = 0.6241 m`, `4.77 mm` error). On `A2CF_04_BASE`, `arm_busy = True` with `ee_z = 0.5762 m` (`56.119 mm` 3D error vs `15 mm` gate). By contrast, `A2CF_21_BASE` exited `RETRACT` at `12.850 s` (tick 4163) and claimed at `13.200 s` (tick 4198, exact 35-tick verify wait, 20 ms slack).

---

## 5. A1 Historical Budget Sensitivity (`1320` Cutoffs on `11` Deduplicated Runs / `7` States)

> **Scope Caveat**: Fixed-trajectory historical sensitivity analysis across `b = 1080..1199` ticks (`10.80..11.99 s`, all strictly `< min(b_42) = 1322`), evaluated blind to action first (`evaluate_cutoff_blind_v5`) then joined with action and actual claims ([`a1_budget_cutoffs_1320.csv`](a1_budget_cutoffs_1320.csv), [`a1_anchor_cutoffs.csv`](a1_anchor_cutoffs.csv), [`a1_state_intervals.csv`](a1_state_intervals.csv)). Denominator remains **`7` states (`4` in-domain pairs + `3` out-of-domain)** — NEVER 11 independent states, NOT new T1 success rates, and invalid whenever a policy changes recovery actions.

### Exact Window-by-Window Cutoff Transitions (`b = 1080..1199`)

| Budget `b` (ticks / s) | In-Domain Phys+Chain (ARM / BASE of 4) | In-Domain Credible Claim (ARM / BASE of 4) | Out-of-Domain BASE (of 3) |
|---|---:|---:|---:|
| `1080` (`10.80 s`) | `2/4` vs `0/4` | `0/4` vs `0/4` | `0/3` |
| `1108` (`11.08 s`) | `2/4` vs `1/4` | `0/4` vs `0/4` | `0/3` |
| `1123` (`11.23 s`) | `2/4` vs `1/4` | `1/4` vs `0/4` | `0/3` |

- **Out-of-domain BASE (`3` states)**: `0/3` across all `360` out-of-domain cutoffs (`ood_any_ok = False`).
- **Window Stability & Re-Failure Check**:
  - Inside `b = 1080..1199`: all 3 qualifying trajectories (`A2CF_03_ARM`, `A2CF_21_ARM`, `A2CF_21_BASE`) stayed continuously qualified through `b = 1199` with **zero re-failures** and **zero missing-evidence gaps**.
  - Across the extended horizon `b = 1080..b_42`: **`A2CF_03_BASE`** first qualified at `b = 1216` (`12.160 s`), then **transiently re-failed at `b = 1232..1253`** (`12.32..12.53 s`) due to an 11-frame (`k = 25216..25226`) micro-speed excursion (`0.01623..0.08352 m/s > 0.015 m/s` while `xy_err <= 1.005 mm`, `pad = 0`, `sup = 4`, `feet = 15`), and **permanently recovered from `b = 1254..1534`** (`12.54..15.34 s`) well ahead of its `14.30 s` claim and 42 s cutoff. No other trajectory exhibited any re-failure or missing-evidence interval.
- **Phase-Duration Decomposition (4 In-Domain Pairs)**:

| Run | Domain | `b_42` | `1080..1199` OK | Re-fail (`1080..b_42`) | `fork->close` | `close->place` | `place->exit_RET` | `VERIFY->claim` |
|---|---|---:|---|---|---:|---:|---:|---:|
| `A2CF_01_BASE` | `out_of_domain` | `1415` | `—` | `none` | `7.290` | `—` | `—` | `—` |
| `A2CF_03_ARM` | `in_domain` | `1534` | `1080..1199` | `none` | `4.310` | `5.740` | `1.790` | `0.350` |
| `A2CF_03_BASE` | `in_domain` | `1534` | `—` | `1232..1253` | `6.140` | `6.020` | `1.790` | `0.350` |
| `A2CF_04_ARM` | `in_domain` | `1532` | `—` | `none` | `5.080` | `7.042` | `1.748` | `0.350` |
| `A2CF_04_BASE` | `in_domain` | `1532` | `—` | `none` | `6.740` | `7.840` | `—` | `—` |
| `A2CF_07_BASE` | `out_of_domain` | `1361` | `—` | `none` | `6.960` | `—` | `—` | `—` |
| `A2CF_13_ARM` | `in_domain` | `1383` | `—` | `none` | `5.640` | `6.600` | `—` | `—` |
| `A2CF_13_BASE` | `in_domain` | `1383` | `—` | `none` | `6.280` | `—` | `—` | `—` |
| `A2CF_21_ARM` | `in_domain` | `1322` | `1080..1199` | `none` | `3.330` | `5.750` | `1.800` | `0.350` |
| `A2CF_21_BASE` | `in_domain` | `1322` | `1108..1199` | `none` | `5.270` | `5.808` | `1.772` | `0.350` |
| `A2CF_22_BASE` | `out_of_domain` | `1339` | `—` | `none` | `7.390` | `—` | `—` | `—` |

- On the 3 mutually placing in-domain pairs (`03`, `04`, `21`), ARM reaches `first_100step_stable_place` earlier by `2.110`, `2.458`, `1.998 s` (sum `6.566 s`), of which `1.830`, `1.660`, `1.940 s` (sum `5.430 s` = **`82.7%`**) already occurred before `close_grip`. On all 5 claiming trajectories, `place100 -> exit_RETRACT` is `1.748..1.800 s` and `enter_VERIFY -> claim` is a rock-steady **`0.350 s`** (exact 35-tick verify wait).
