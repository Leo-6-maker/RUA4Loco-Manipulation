# SYS0-R35-A Errata & A1 Evidence Revision Addendum

**Applies to**: [`reports/r35a/REPORT.md`](REPORT.md) (originally sealed at G2 commit `63e3165356f6c0236a58b0e4326d15a4e66d7e21`)  
**Audit Basis**: `origin/main` commit `e2156d9f18ea5fc6740f3489d0185a31cc163cec` (`reports/SYS0_R35_G2_AUDIT.md`, `reports/audit_r35/RECOUNT.md`, `reports/audit_r35/decisions.csv`, `docs/plans/R35A_FOLLOWUP.md`)  
**Revised Manifest**: [`reports/r35a/manifest_v2.json`](manifest_v2.json) (preserving original [`reports/r35a/manifest.json`](manifest.json) untouched)  
**Re-run Policy**: Zero matrix re-runs. All revised tables were generated strictly read-only from the untouched G2 physical archive (`campaign_r35a_v1_20261226`, 67 executed cold-start runs).

---

## 1. Outcome Stability Under Step-Indexed `scoring35a_v2.py`

Re-scoring all 67 executed G2 runs from the raw immutable archive using [`research/r35a/scoring35a_v2.py`](../../research/r35a/scoring35a_v2.py) (indexed strictly by physical integer step column `states.bin[:, 0]` rather than row count; full ledger in [`reports/r35a/rescore_v2.csv`](rescore_v2.csv)) produced **0 changes** across all primary outcomes (`at42`, `verified_claim42`, `false_claim`, `safety_stop`, `terminal_reason`):

- Step-clock integrity across all 67 runs: **`67/67` contiguous (`0` missing gaps, `0` duplicate steps, `0` out-of-order steps, `0` residual frames after stop)**.
- Primary endpoints remain unchanged: **`ARM = 0/7` `at42` (`0/7` `verified_claim42`)**, **`BASE = 0/15` `at42` (`0/15` `verified_claim42`)**, **`orig_B1 = 0/15`**, **`orig_H1 = 0/15`** (all 15 `orig_H1` short 120-step `HOLD` runs explicitly marked `at42_window_status = NA:truncated`, `hold_42_status = NA:truncated`, `hold_44_status = NA:truncated`), **`HOLD` extended = `15/15` stable at 42 s and 44 s** (`0` safety stops, `0` false claims).

---

## 2. Explicit Errata Table (Old G2 Statement vs. Corrected A1 Value)

| # | Location in G2 `REPORT.md` / Artifacts | Original G2 Statement or Defect | Corrected A1 Value / Action | Reason / Verification Source |
|---:|---|---|---|---|
| 1 | `manifest.json` + 3 CSVs (`episodes.csv`, `branches.csv`, `prefix_checks.csv`) | `manifest.json` recorded CRLF SHA-256s; Git committed LF blobs, causing `verify_r35a.py` to fail on clean checkout. | Original `manifest.json` preserved untouched. All 3 CSVs re-exported with explicit `lineterminator="\n"`, `encoding="utf-8"`, `newline=""` into new staging dir, verified byte-identical to `63e31653` Git LF blobs (zero numeric change), and bound in [`manifest_v2.json`](manifest_v2.json). `verify_r35a.py` enforces strict raw-byte SHA-256 with no CRLF fallback. | `RECOUNT.md` §1; `A1.1` |
| 2 | `verify_r35a.py` prefix & outcome assertions | Verifier printed prefix counts without hard-failing if a prefix row was mutated to `False` and its file hash updated. | Upgraded `verify_r35a.py` now asserts all 82 prefix rows, all 555 hidden-state digests, all 635 events, clock alignment, unique IDs/seeds, and cross-table invariants with non-zero exit on any violation; covered by 8+ fixed negative tests in [`tests/r35a/test_verify_r35a.py`](../../tests/r35a/test_verify_r35a.py). | `SYS0_R35_G2_AUDIT.md` A-2; `A1.1` |
| 3 | `REPORT.md` §2 & §5 (`82/82` prefix checks) | Summary lumped 82 prefix checks together and mentioned 15 HOLD-120 checks alongside without explicitly partitioning subsets. | Explicitly partitioned into **30 historical anchors** (`15 orig_B1` + `15 orig_H1` vs. R34 archive), **37 counterfactuals vs. `orig_H1`** (`15 HOLD`, `7 ARM`, `15 BASE`), and **15 `orig_B1` vs. `orig_H1`** pre-fork parity checks (`30 + 37 + 15 = 82`). The **15 HOLD first-120-step checks are a strict subset of the 37 counterfactuals** (never double-counted). Canonical little-endian float64 byte SHA-256s published for all 82 pairs in [`prefix_audit_v2.csv`](prefix_audit_v2.csv); actual per-block SHA-256s for all 555 hidden-state components published in [`hidden_state_audit.csv`](hidden_state_audit.csv) + [`hidden_state_coverage.json`](hidden_state_coverage.json). | `SYS0_R35_G2_AUDIT.md` A-2; `A1.2(1)` |
| 4 | `REPORT.md` §2.4 (`BASE` vs `orig_B1` end42 improvement) | Stated `5–76 mm` closer to slot on 6 divergent states. | Exact range is **`3.688–75.714 mm`** (`L34 L3 s0`: `3.688 mm`; `C34 F7 s4`: `4.325 mm`; `C34 F7 s3`: `5.020 mm`; `D34 F7 s2`: `29.397 mm`; `C34 F7 s7`: `58.633 mm`; `C34 F7 s6`: `75.714 mm`). | `decisions.csv`; `natural_vs_forced_v2.csv` |
| 5 | `REPORT.md` §3 table (`orig_B1` mean post-fork path) | Listed `0.260 m` for Batch A Parallel Oracle (6 states) and `0.388 m` for Batch B Parallel Oracle (2 states). | Exact means from `episodes.csv` are **`0.26575 m`** (Batch A Parallel Oracle, `n=6`) and **`0.38940 m`** (Batch B Parallel Oracle, `n=2`). Also Batch A L-Station `orig_B1`: `0.29850 m`; Batch B Deployable `orig_B1`: `0.35935 m`; Batch B L-Station `orig_B1`: `0.388825 m`. | `SYS0_R35_G2_AUDIT.md` A-4; `episodes.csv` |
| 6 | `REPORT.md` §2.3 (Parallel Batch A `BASE` vs `ARM` extra path) | Stated `0.234–0.257 m` avoided walking. | Exact 4-decimal range from `episodes.csv` is **`0.2336–0.2571 m`** (`BASE - ARM`), distinct from `BASE - HOLD` which is **`0.2361–0.2598 m`**. | `SYS0_R35_G2_AUDIT.md` A-4; `natural_vs_forced_v2.csv` |
| 7 | `REPORT.md` §2.2 (unverified `~1.0–1.5 s short` claim) | Asserted Parallel Batch A `ARM` was "roughly `1.0–1.5 s` short of gripper release + 200 ms placement stability". | **WITHDRAWN.** No continuation experiment past 42.0 s active execution was run; time shortfall cannot be extrapolated from terminal geometric error. | `SYS0_R35_G2_AUDIT.md` A-4; `A1.2(4)` |
| 8 | `REPORT.md` §2–4 (`dt_fork_to_close_s` naming) | Referred to `dt_fork_to_close_s` as "gripper closure" without separating command vs. mechanical pad contact. | `dt_fork_to_close_s` in G2 measured **first dual-pad contact** (`pad == 3`), which lags the `OP_GRIP` close command (`close_cmd_k`) by **`0.186–0.242 s`** across the 15 `orig_B1` anchors. [`natural_vs_forced_v2.csv`](natural_vs_forced_v2.csv) and [`rescore_v2.csv`](rescore_v2.csv) now report `close_cmd_k`, `first_dual_pad_k`, `lift_580_k`, `reopen_cmd_k`, `pad_detach_k`, `first_qual_win_end_k`, `retract_done_k`, `claim_tick`, and `whole_body_settled_k` separately. | `SYS0_R35_G2_AUDIT.md` A; `A1.2(4)` |
| 9 | `REPORT.md` §2.2 (`HOLD` travel savings framing) | Contrasted `HOLD` primarily against `BASE` (`+0.171 to +0.493 m`), conflating natural-route cost with forced-BASE cost. | Separated explicitly per `decisions.csv` (Section 3 below): **Natural-route extra travel vs. HOLD** = **`2.7847 m` total (`185.65 mm/state`)**, of which **`2.7669 m`** comes from the 8 natural-`BASE` states (`345.86 mm/state`) and only **`0.0178 m`** (`2.54 mm/state`) from the 7 natural-`ARM` states. **Forced-`BASE` across all 15 states** = **`4.3899 m` total (`292.66 mm/state`)**. | `SYS0_R35_G2_AUDIT.md` A; `decisions.csv` |
| 10 | `REPORT.md` §2.3 (`L34 L3 s0` route reversal explanation) | Attributed `L34 L3 s0` reversal (`BASE` `0.688 s` faster to dual-pad contact than `ARM`) to L-station corridor geometry + lateral stretch. | Narrowed to **single-case reversal observation**; the distinct contributions of layout geometry, heading, and lateral reach margin were not isolated experimentally. | `SYS0_R35_G2_AUDIT.md` A |
| 11 | `REPORT.md` §2.2 (`0.00 mm` object drift & `HOLD` semantics) | Reported rounded 2D `0.00 mm` drift to 42 s without separating 3D drift, 44 s tail, target vs. actual arm joint motion, or Table-B support scope. | Full unrounded 42 s and 44 s extrema published in [`hold_audit_v2.csv`](hold_audit_v2.csv) (Section 4 below). Explicitly clarifies: **A's Table-B supported non-carrying `HOLD` does NOT imply whole-body zero motion and does NOT generate or substitute for B's suspended-carry `HOLD` success label.** | `SYS0_R35_G2_AUDIT.md` A-3 & B-4; `A1.2(3)` |
| 12 | `codex_g3_fixture.json` (v1) | 7 traces with source IDs/outcomes, 6-decimal rounding, 160-row truncation (dropping late `BASE` events after ticks 4014/3859), mixed non-G3 cases, and post-exec epoch. | Retained strictly as **legacy diagnostic-only** artifact. Superseded for Gate G3 by the lossless, separated [`reports/r35a/g3_v2/`](g3_v2/README.md) package (`contract.json`, `inputs.json`, `judge.json`, `trace_hashes.csv`). | `SYS0_R35_G2_AUDIT.md` A-5; `A1.3` |

---

## 3. Natural-Route vs. Forced-`BASE` Travel Accounting (Cross-Checked Against `decisions.csv`)

Full per-state breakdown (both rounded-column parity with `reports/audit_r35/decisions.csv` and unrounded raw `float64` values) is published in [`reports/r35a/natural_vs_forced_v2.csv`](natural_vs_forced_v2.csv).

| Counterfactual Contrast | Paired States | `at42` Delivery | Extra Post-Fork Base Path vs. `HOLD` (Rounded Total / Mean) | Unrounded Raw Total / Mean |
|---|---:|---:|---:|---:|
| Natural `ARM` (`h1_if_released = arm_only`) | 7 | `0/7` | `0.0178 m` / `2.54 mm` | `0.017838 m` / `2.55 mm` |
| Natural `BASE` (`h1_if_released = base_reposition`) | 8 | `0/8` | `2.7669 m` / `345.86 mm` | `2.766941 m` / `345.87 mm` |
| **Lift D3 once, keep natural H1 route (total)** | **15** | **`0/15`** | **`2.7847 m` / `185.65 mm`** | **`2.784779 m` / `185.65 mm`** |
| Force `BASE` on all 15 states (8 natural + 7 forced) | 15 | `0/15` | `4.3899 m` / `292.66 mm` | `4.389795 m` / `292.65 mm` |

---

## 4. Rigorous `HOLD` Target-Command vs. Actual Motion Audit (`hold_audit_v2.csv`)

Across all **30** `HOLD` runs (`15` extended `HOLD` + `15` `orig_H1` short 120-step `HOLD`):
- **Commanded targets in `ticks.bin` (`30/30` exact)**: Component-by-component target arm angles `ticks[:, 12:18]` match the latched joint angles `states[hold_k, 27:33]` with **`max_abs_err = 0.0` across all 6 joints (`j0..j5`)**, and target arm joint velocities `ticks[:, 18:24]` equal **`0.0` across all 6 joints (`max_abs_err = 0.0`)**.
- **Actual physical arm motion & 3D drift extrema (15 extended `HOLD` runs, unrounded)**:

| Metric (Unrounded Extrema Across 15 Extended `HOLD` Runs) | 42.0 s Window `[hold_k, origin+21000)` | 44.0 s Window `[hold_k, origin+22000)` |
|---|---|---|
| Table-B support (`sup & 4`), pad clear (`pad == 0`), 4-foot stance (`feet == 15`) | `15/15` (`100%`) | `15/15` (`100%`) |
| Object 3D drift (`max \|\|p_obj(t) - p_obj(hold_k)\|\|_3D`, mm) | `3.811e-11 – 1.787e-08 mm` | `3.811e-11 – 1.787e-08 mm` |
| Object XY / Z drift (mm) | XY `2.28e-11–1.14e-08` / Z `3.05e-11–1.37e-08` | XY `2.28e-11–1.14e-08` / Z `3.05e-11–1.37e-08` |
| Max object speed (m/s) | `7.752e-13 – 3.514e-10 m/s` | `7.752e-13 – 3.514e-10 m/s` |
| **Actual arm joint angle drift** (`max \|q_actual - latch_q\|`, rad) | **`0.077205 – 0.077489 rad`** | **`0.077205 – 0.077489 rad`** |
| **Actual arm joint peak velocity** (`max \|dq_actual\|`, rad/s) | **`0.494046 – 0.499495 rad/s`** | **`0.494046 – 0.499495 rad/s`** |
| **Actual EE 3D drift** (`max \|\|p_ee(t) - p_ee(hold_k)\|\|_3D`, mm) | **`52.1646 – 53.4665 mm`** | **`52.1646 – 53.4665 mm`** |
| Actual base 3D drift (mm) / max base speed (m/s) | `1.780–2.780 mm` / `0.00146–0.00214 m/s` | `1.854–2.891 mm` / `0.00146–0.00214 m/s` |
| Max body tilt (deg) | `0.964 – 1.278 deg` | `0.964 – 1.278 deg` |

> [!IMPORTANT]
> **Physical Scope Distinction (Table-B Supported `HOLD` vs. Suspended-Carry `HOLD`)**: Even though `hold_u` commands zero velocity at the latched joint angles, switching from OCS2 to pure PD position hold causes the unloaded arm to sag by **`~0.077 rad` (`52.2–53.5 mm` EE 3D drift)**. Object drift remained `< 2e-8 mm` strictly because the cube was **already resting on Table B (`sup == 4, pad == 0`)**. This directly explains why A's Table-B supported `HOLD` stability **must never** be conflated with or used as a success label for B's suspended-carry `HOLD` (where the same PD gravity sag produces `32–46 mm` vertical payload drop). All 15 `orig_H1` short 120-step `HOLD` runs are explicitly recorded as `NA:truncated` at 42 s and 44 s.

---

## 5. Boundary Tick `4200` & Post-Deadline Active Command Audit (`rescore_v2.csv`)

Auditing `events.csv` and `markers.csv` across all 67 executed G2 runs revealed two concrete boundary-tick findings in G0-locked `plant35a.cpp` (which gated with `tick > freeze_task_tick` rather than `tick >= freeze_task_tick`):

1. **Active Command at Exact Boundary `tick == 4200` (1 counterfactual run)**:
   - **`R35A_D34_F7_late_time_infeasible_b_s2_BASE`** accepted `1` `OP_MOVE_ARM` (`submit`, `cid=1164`, `epoch=5`) at `tick == 4200`, `step == 26720` (`origin_step = 5720`, `rel_step = 21000`).
   - Impact on `at42`: **None** — `rel_step = 21000` occurs strictly after the `[20900, 21000)` strict 42 s window had ended, and the episode had already timed out (`end42_xy_err_mm = 110.17 mm`, `pad = 3`, `sup = 0`).
2. **Walk Freeze Triggered 1 Tick Late (`tick == 4201`) in Protective Tail (3 counterfactual runs)**:
   - `R35A_D34_F7_late_time_infeasible_b_s3_BASE` (`step 26790`), `R35A_L34_L3_late_time_infeasible_90deg_s2_BASE` (`step 26725`), and `R35A_L34_L3_late_time_infeasible_90deg_s3_BASE` (`step 26790`) fired `post_deadline_walk_stop` at `rel_step = 21005` (`tick == 4201`) rather than `rel_step = 21000` (`tick == 4200`). Again, zero impact on `[20900, 21000)` (`at42 = False` on all 3).
3. **Legacy `orig_B1` Anchors (`9` runs)**:
   - `R35A_FREEZE_TASK_TICK` was intentionally `0` on `orig_B1` anchors to maintain bit-exact parity (`30/30`) with legacy `testbed34` (`duration_ticks + 60 = 4260`); those 9 runs logged `1–6` legacy commands in ticks `4203..4257` as expected.
4. **Action for Future A2 Runs**: Any new A2 counterfactual runner will enforce `tick >= 4200` blocking for active task commands (`submit`, `walk`, `grip`) and walk freeze at `tick == 4200`, while keeping G0-locked `plant35a.cpp` unmodified for G2 archive reproducibility.
