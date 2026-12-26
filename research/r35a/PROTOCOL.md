# SYS0-R35-A Pre-Registered Experimental Protocol (`research/r35a/PROTOCOL.md`)

- **Route / Owner**: `R35-A` (agy) on branch `research/r35a-agy`
- **Common Baseline SHA**: `f56f27d4dbbbdd56c860f34ba8a39629f308632b` (`origin/main`)
- **Charter References**: `NEXT.md`, `reports/SYS0_R34_AUDIT.md`, `docs/plans/R35A_AGY.md`, `reports/audit_r34/forks.csv`
- **Scope**: Hardware-free MuJoCo 3.2.7 simulation (`dt = 0.002 s`, 500 Hz physics, 100 Hz control IPC) on 100% frozen Go2-X5 controller (`N1_s29_175632`, `task_floating.info`, `WbcBridgeCore.cpp.o`, `BENCH/go2_x5.xml`, `arx5_ac1_floating.urdf`, read-only R34 scenes). Zero hardware or native I14 claims.

---

## 1. Scientific Questions & Causal Hypotheses

At the exact state `(case_key, origin_step, fork_k = origin + 5 * fork_tick)` where frozen R34 `H1` is about to refuse Table-B recovery due to `t_rem_s < t_need` (D3 time-veto):

1. **Direction 1 — Testing the D3 Time-Veto**: Compare extended `HOLD` against lifting ONLY this single D3 time-veto and letting `H1` execute its natural D1 route (`ARM` on Batch A; `BASE` on Batch B). Keep every other safeguard, recovery limit (`max_recoveries = 3`), manipulation skill (`G1`), disturbance, and downstream `H1` logic unchanged.
2. **Direction 2 — Testing Initial Route Choice (`ARM` vs. `BASE`)**: On the 7 Batch A states where BOTH `ARM` (`|dy_b| <= 0.165 m, dx_b in [0.360, 0.460] m, |dyaw| <= 0.35 rad`) and `BASE` are physically eligible, compare `ARM` vs. `BASE` from the identical pre-fork state under uniform downstream `H1` logic. Historical `orig_B1` serves strictly as a reproduction anchor (its downstream D1/D2 behavior can differ from `H1`).
3. **Direction 3 — Extended `HOLD` Stability**: Extend `H1`'s `OP_RELEASE (HOLD)` from the original 120-step (`0.24 s`) truncation to the full `42.0 s` deadline and `44.0 s` protective observation window, verifying that the first 120 steps match `orig_H1` bit-for-bit, that `ticks.bin` records the actual applied `hold_u` (`latch[0..5], dq=0`), and whether object support, 4-foot stance, and safety remain intact through `42.0 s` and `44.0 s`.
4. **Honest Outcome Neutrality**: Delivering higher pass counts is NOT a success criterion. Complete negative evidence (all alternative branches failing) or unstable `HOLD` evidence are equally valid scientific outcomes.

---

## 2. Pre-Registered Matrix (`research/r35a/matrix.json`, 15 States / 67 Cells)

Directly compiled from `reports/audit_r34/forks.csv` (`k = origin + 5 * tick`; excluding `D34 F7 s0/s1` which diverged earlier at D2):

- **Gate G1 — Batch A (7 Priority States, All Oracle Truth, 6 Parallel + 1 L-Station)**:
  - Execution order: `C34 F7 s0` (first anchor check), `C34 F7 s6`, `L34 L3 s0` (tightest margins), then `C34 F7 s1, s2, s5, s7`.
  - Branches per state (5): `orig_B1`, `orig_H1`, `HOLD`, `ARM`, `BASE` → `14` anchors + `21` counterfactual branches = **`35` cells**.
  - Stratification rule: `L34 L3 s0` (90° L-station) is reported in its own stratum; oracle results are NEVER generalized to deployable noisy perception.
- **Gate G2 — Batch B (8 Supplementary States: 2 Oracle Parallel, 2 Deployable Noisy Parallel, 4 Oracle L-Station)**:
  - States: `C34 F7 s3, s4`; `D34 F7 s2, s3`; `L34 L3 s1, s2, s3, s4`.
  - Branches per state (4): `orig_B1`, `orig_H1`, `HOLD`, `BASE` → `16` anchors + `16` counterfactual branches = **`32` cells**.
  - All 8 Batch B `ARM` branches are explicitly pre-registered in `ineligible_cells` (`dy_B_m = 167.0..285.9 mm > 165.0 mm`); never forced out of envelope and never miscounted as physical failures.
- **Total Pre-Registered Budget**: **`67` cells** (`30` anchors + `37` counterfactuals). Statistical unit is the **15 states** (`orig_B1`/`orig_H1` are anchors, not new candidate policies).

---

## 3. Single-Intervention Fork Rules & Same-State Proof

### 3.1 Exact Intervention Boundary (`policies35a.py` inside `VERIFY_TERMINAL`)
Triggered at the first Table-B `VERIFY_TERMINAL` check where `not placed_ok`, `not floor_drop`, `_on_table(Table B)`, and `t_rem_s < t_need`:
- **`orig_B1` / `orig_H1`**: Unchanged R34 controllers, `extra_cycles = 0`, `extend_hold = False`, `freeze_task_tick = 0` (`42.6 s` total, `120`-step `HOLD` truncation).
- **`HOLD`**: Identical `H1` `OP_RELEASE` command, `extend_hold = True`, `extra_cycles = 280` (`44.000 s` = `origin + 22000`), `freeze_task_tick = 4200`. Marks `HOLD_120_END` at exact step `+120` and records actual applied `hold_u` in `ticks.bin`.
- **`ARM`**: Re-checks physical eligibility (`|dy_b| <= 0.165 m`, `0.360 <= dx_b <= 0.460 m`, `|dyaw| <= 0.35 rad`, `recovery_attempts < 3`), lifts ONLY this single D3 time-veto (`intervention_used = True`), increments `recovery_attempts`/`recovery_actions`, and enters `REGRASP_B_OPEN` directly without initial base walk. Downstream `H1` logic (including `CHECK_ALIGN_B`, D2, subsequent D3, safety guards) remains unchanged. Any post-fork `OP_WALK` command sets `hybrid_walk_after_arm = True`; pure arm-only requires `post_fork_walk_cmds == 0`.
- **`BASE`**: Checks `recovery_attempts < 3`, lifts ONLY this single D3 time-veto (`intervention_used = True`), computes `dock_b`, and starts G1 base reposition (`WALK_EXEC -> REGRASP_B_OPEN`). Downstream `H1` logic remains unchanged.

### 3.2 Same-State Pre-Fork Verification (`prefix_checks.csv`)
Each branch runs cold-start from the identical seed (`phase, shift`, deterministic `DeployableObsFilter35A` seed hashed solely from `case_key`). At `k <= fork_k - 1` and right before command receipt at `tick == fork_tick`, we verify:
1. **Visible prefix**: Exact `0.0` maximum absolute difference across all 63 deterministic physics columns `0..62` of `states.bin` (`k < fork_k`) and identical `events.csv` (excluding wall-clock `mono_ns`) up to `tick < fork_tick`.
2. **Full hidden-state checkpoint (`fork_checkpoint_plant.bin/.json` + `fork_checkpoint_agent.json`)**: Exact SHA-256 identity across `orig_H1`, `HOLD`, `ARM`, `BASE` on:
   - `mujoco_qpos`, `mujoco_qvel`, `mujoco_ctrl`, `ocs2_u`, `ref7_step_latch`, `step_cmd`, `latch`,
   - `ocs2_solver_and_policy` (`calls`, `anchor_pose`, `expected` target trajectories, `mpcInitObservation_`, warm-start `PrimalSolution` policy trajectories),
   - `rl_history_and_phase` (`episode_length_buf`, `cmd_vx/vy/wyaw`, full 2640-float `history_obs`, `output_dof_pos/vel`),
   - `plant_exec_and_disturbances` (clock, mode, epoch, `used_ids.size`, gripper targets, walk/settle counters, all disturbance `armed/start/end` consumption bits),
   - `feed_pre_cmd` (zeroing wall-clock `mono_ns`),
   - Python FSM state (`fsm_sha256`) and `DeployableObsFilter35A` (`buf`, `last_vis`, full `rng.bit_generator.state`).
3. **Historical R34 Anchor Verification**: Compare `orig_B1` and `orig_H1` against read-only R34 historical `states.bin` cols `0..62` (reporting exact `max_abs_diff`, first differing step/col if any, and stopping historical causal attribution on any state whose anchor fails to reproduce).
4. **Extended `HOLD` First-120-Step Identity**: Verify `max_abs_diff == 0.0` on `states.bin` cols `0..62` between `HOLD` and `orig_H1` over `[fork_k, fork_k + 119]`.

---

## 4. Locked Clocks, Thresholds & Scoring Rules (`scoring35a.py`)

All non-protocol thresholds below were calibrated exclusively on disjoint R34 DEV runs (`dev_calib34_v2`, seed `(3, -10)`: `dev2_F1/F2/F3/F5_H1`, observed `ee_z_min = 0.619 m`, `ee_obj_min = 0.104 m`, `arm_dq_max = 0.0567 rad/s`, `base_spd_max = 0.0004 m/s`) — **ZERO tuning on the 15 target states**:

- **Clocks**: 500 Hz physics (`dt = 0.002 s`) and 100 Hz control ticks aligned at `origin_step = (origin_drive * 5) / 2`.
- **Strict 42.0 s Physical Endpoint (`at42`)**: Relative steps `20900..20999` (exact 100 consecutive frames = `200 ms`). Every frame must satisfy:
  - `(obj_support & 4) != 0` (Table B contact),
  - `pad_contacts == 0` (released),
  - `xy_err_mm <= 15.0` (inclusive),
  - `obj_spd < 0.015 m/s` (strict `<`),
  - plus global `ever_held_42` (`pad == 3`), `ever_lifted_42` (`obj_z >= 0.580 m`), and `safety_ok_42` (zero safety stops, zero self/table collision, `tilt <= 28°`, `0.16 < base_z < 0.50`, `solve_ms <= 100 ms`).
  - Missing frames (`n_post < 21000`) ⇒ `missing_window_42 = True`, `at42 = False` (never credited as success!).
- **Verified Closed-Loop On-Time Claim (`verified_claim42`)**: `claimed_success == True`, `0 <= claim_tick <= 4200` (inclusive), 100-frame physical qualification verified ending at `claim_tick * 5`, AND `at42 == True`. Late claims (`claim_tick > 4200`), physical-only unclaimed deliveries (`at42 and not verified_claim42`), false claims, and safety stops are reported in strictly separate columns.
- **Active Post-Fork Recovery Check**: Additionally verifies post-fork re-grasp dual-pad lift (`pad == 3 ∧ obj_z >= 0.580 m`), subsequent re-open (`pad == 0`), and first qualified 100-frame window after re-open (`first_qual_win_end_s`).
- **Retracted Timestamp (`retract_done_s`)**: First step after re-open with `ee_z >= 0.600 m`, `||ee - obj||_3D >= 0.085 m`, and `pad == 0` continuously for `50` steps (`0.100 s`).
- **Whole-Body Settled Timestamp (`whole_body_settled_s`)**: First step after re-open with `feet == 15`, `base_xy_spd < 0.015 m/s`, `arm_dq_norm < 0.100 rad/s`, `obj_spd < 0.015 m/s`, and `!loco_mode` continuously for `100` steps (`0.200 s`).
- **42.0–44.0 s Protective Observation Window**: Active task commands (`op in {1, 3, 5}`) are blocked by both controller and plant for `tick > 4200`, and any walk active at `tick > 4200` is smoothly braked (`post_deadline_walk_stop`). Never extends task budget or retroactively credits late completions.
- **Anonymous-First Scoring**: `extract_anonymous_physics()` reads raw plant files before joining target slot, branch label, or agent report.
