# R36-A G1 Protocol (v2): Pure Local H2 Selector, Clock Separation & Offline Audit

**Stage**: `R36-G1` (CPU / Offline Read-Only Archives Only; `new_simulation_starts = 0`, `physical_authorized = 0`)  
**Parent Baseline**: `research/r36a-agy @ ccff4b01fd915f930f1a6473ce95b8f4941cc1c0` · **Main Gate**: `041a27f22999d2f000b165526c8cb35815063980`  
**Contract Version**: `2` (`rua.r36.selector_contract.v2`, aligned with `docs/plans/R36_JOINT.md#joint-v2` and `reports/audit_r36/G1_GATE.json`)

---

## 1. Architectural Separation (Pure Selector vs. Common Executor)

- **Frozen Baseline Policies (`B1`, `H1`)**: Executed directly through frozen `research/r34/policies34.py:EqualSkillDecisionController` (`skill="G1"`, `max_recoveries=3`, `duration_ticks=4200`) and common `decision_step`. Zero custom re-implementation of `B1` or `H1`.
- **Single Pure Selector Module (`research/r36a/g1/selector_h2_v2.py`)**:
  - Exports top-level pure functions `select(view)`, `select_h2_full(view)`, `select_h2_d2_only(view)`, `select_h2_d3_only(view)` (no closures, no default args, no mutable state, no packet/CID/epoch/FSM/transaction ownership).
  - Returns ONLY one string in `{"H1", "WAIT", "RELEASE", "POLISH", "ARM", "BASE", "HOLD"}` intersected with `view.available`.
  - Read-only diagnostics (`diagnose_h2_full`, `diagnose_h2_d2_only`, `diagnose_h2_d3_only`) return `SelectorDiagnosticsV2`.
  - All command numbering, `propose`/`commit`/`withdraw` rollback, epoch fencing, and retry counters are owned centrally by the common executor. Legacy v1 `VisibleObservation`/`R36PolicySession` objects are hard-rejected from entering the v2 path.

---

## 2. Clock Separation & Uncertainty Modeling

- **Proprioception Clock**: `sim_t_s = (origin_step + 5 * t) * 0.002` with `origin_step = (2300 + shift) * 5 // 2`; proprioception staleness gate `sim_t_s - proprio_capture_t_s <= 0.025 s` is NEVER replaced by vision clocks.
- **Vision Clocks**:
  - `vision_source_tick` (`s`): true feedback tick of the image; total source age = `t - s` (nominal steady-state = `3`).
  - `vision_last_update_tick` (`u`): most recent feedback tick when a **new usable** image was published; repeat/drop age = `t - u` (nominal steady-state = `0`; 1 dropped frame = `1`, etc.).
- **v2 Uncertainty Rule**: Nominal 3-tick camera pipeline lag is the common observation condition and incurs **zero** extra contraction. Extra reach contraction (`min(0.020, 0.004 * extra_age)` m) and extra time margin (`min(0.60, 0.10 * extra_age)` s) are driven strictly by `extra_age = max(0, vision_repeat_age_ticks)`. Sensitivity to total source age (`0/3/4/5`) is reported separately offline.

---

## 3. D2 Pre-Release Contact Stability & Unified 18-Tick Wait Budget

### 3.1 Four Explicit Contact States (Observable History Only)
1. `AIRBORNE`: `(obj_support_est & 4) == 0` or object outside Table B surface height (`obj_z > 0.545 m` or `< 0.49 m`). **Hard invariant**: H2 NEVER emits `RELEASE` on an airborne state (not on `sub_iters`, not on wait exhaustion, not ever).
2. `FIRST_TOUCH_OR_UNSETTLED`: `(obj_support_est & 4) != 0` on Table B, but fewer than `6` consecutive distinct usable visual source ticks satisfy `(obj_support_est & 4) != 0` and `||obj_vel|| < 0.025 m/s`, OR current `||obj_vel|| >= 0.025 m/s`. Dropped/repeated sources and missing frames NEVER increment the 6-sample counter.
3. `SUSTAINED_SUPPORT_MOVING`: `>= 6` consecutive distinct usable visual sources with B-table support and `||obj_vel|| < 0.025 m/s`, AND last actually applied descent still made `>= 2.0 mm` vertical downward progress (or descent origin is unknown/rejected/withdrawn).
4. `VERTICAL_STALL_ON_TABLE`: `>= 6` consecutive distinct usable B-support sources with `||obj_vel|| < 0.025 m/s`, fresh current vision (`vision_repeat_age_ticks == 0`), `sub_iters >= 2`, `ee_z <= 0.548 m`, horizontal error `<= 9.0 mm`, AND a verified `last_applied_descent` record (`status in {"applied", "accepted"}`, matching current `epoch`, `goal_version`, `sent_tick >= phase_enter_tick`, `target_ref_dz_m < -0.002 m`) whose downward progress `(start_ee_z_m - cur_ee_z_m) < 0.0020 m`.

### 3.2 Unified Wait Budget & Fallback Semantics
- Single window: `wait_elapsed = 0 if first_wait_tick is None else (tick - first_wait_tick)` bounded by `MAX_EXTRA_WAIT_TICKS = 18`.
- Stale-vision wait sub-cap: `MAX_STALE_WAIT_TICKS = 8`, counted **inside** the same `18`-tick window.
- Never reset by skipped ticks, busy spans, consecutive drops, retries, or withdrawals; reset ONLY on new placement round, new `goal_version`, or new authorization `epoch`.
- On budget exhaustion (`wait_elapsed >= 18`, `wait_count >= 18`, or stale `stale_wait_count >= 8`), selector explicitly returns `"H1"` (recording fallback reason, NEVER labeling timeout as stable and NEVER converting airborne timeout into an H2-initiated `RELEASE`).
- Two release classes are tracked separately: `inherited_h1_release` and `h2_early_stall_release`.
- **Common Guard Proposal (All Arms Equally)**: Frozen `H1` itself releases at `sub_iters >= 8` without checking `obj_support & 4`; H2 does NOT add a private skill to override common safety. If an airborne `sub_iters >= 8` release guard is desired, it must be submitted as an equal common guard applied symmetrically to `S`, `00`, `01`, `10`, `11`.

---

## 4. D3 Recovery Eligibility, Reach Envelope & Budgets

- Active override allowed ONLY in `VERIFY_TERMINAL` when common recovery eligibility holds (`attempts < 3`, `t < 4200`, `mode == 2`, not safety-stopped, proprioception fresh `<= 25 ms`, `pad_contacts == 0`, `(obj_support & 4) != 0` on Table B bounds, `vision_source_tick is not None`).
- Uses frozen body-frame transform `_body_rel_xy`, heading alignment (`|wrap_angle(station_b_yaw - base_yaw)| <= 0.35`), and frozen `_dock_for_target` clipped against safe parallel dock bounds (`dock_x in [-0.25, 0.010]`, `dock_y in [0.25, 1.35]`).
- **Pre-registered Physical Budgets (Primary Endpoint = 42 s Safe Physical Delivery)**:
  - `T_ARM_PHYS_S = 10.20 s` (+ `extra_time_margin_s`)
  - `T_BASE_1WP_PHYS_S = 11.20 s` (+ `extra_time_margin_s`, when 1-waypoint direct micro-walk `|dock_y - base_y| <= 0.08` and `base_x <= 0.03` and no 2nd carry walk needed)
  - `T_BASE_3WP_PHYS_S = 15.00 s` (+ `extra_time_margin_s`, when 3-waypoint corridor walk needed; `+2.50 s` if object-to-slot exceeds ARM reach requiring a second carry walk at `CHECK_ALIGN_B`)
- **Diagnostic-Only Claim Overhead**: `T_RETRACT_VERIFY_DIAG_S = 2.15 s` (`claim_budget_role = "diagnostic_only"`). Reported per action alongside `phys_budget_s`, `phys_margin_s`, `claim_margin_s`, and `rejection_reason`; NEVER presented as dual-objective optimization.
