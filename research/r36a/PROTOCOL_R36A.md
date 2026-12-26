# R36-A Execution Decision Protocol & H2 Candidate Specification (Offline G0 — ZERO R36 Physics)

**Charter**: `docs/plans/R36_JOINT.md` · `docs/plans/R35A_CLOSEOUT.md` §4  
**Pilot Reference (Read-Only, `physical_authorized = 0`)**: `reports/audit_r36/PILOT32.csv` (`SHA-256 = 41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a`)  
**Scope**: Offline physical mechanism analysis, deterministic online `H2` candidate (with `H2_D2_only`, `H2_D3_only`, `H2_full` ablations alongside `B1` and `H1`), shared `propose`/`commit`/`withdraw` transaction interface, and Codex-consumable label-free fixtures. **ZERO R36 physical runs executed.**

---

## 1. Strict Online Input Whitelist & Forbidden Fields

Every call to `R36PolicySession.propose(obs, intent, prior_outcome)` validates inputs against a closed whitelist:

| Field | Type / Unit | Source |
|---|---|---|
| `tick` | `int` (100 Hz control tick, `0..4200`) | Active runtime clock |
| `sim_t_s`, `obs_t_s` | `float` (seconds) | Plant / perception timestamp |
| `obs_age_ticks` | `int >= 0` (ticks since latest non-dropped vision update) | Explicit perception age |
| `obs_dropped` | `bool` | Explicit perception dropout flag |
| `mode`, `epoch` | `int` | Plant execution state |
| `arm_busy`, `walk_busy` | `bool` | Plant execution state |
| `ee_xyz_m`, `base_xyz_m`, `obj_xyz_m` | `tuple[float, float, float]` (meters, world frame) | Online proprioception + deployable vision |
| `obj_vel_ms` | `tuple[float, float, float]` (m/s) | Deployable vision velocity |
| `base_yaw_rad` | `float` (radians) | Proprioceptive yaw |
| `pad_contacts`, `obj_support`, `feet_mask` | `int` bitmasks | Online contact indicators |
| `loco_settled_steps` | `int` (500 Hz steps) | Proprioceptive settling counter |
| `active_slot_b_xy_m`, `target_version`, `station_b_yaw_rad` | `tuple[float, float]`, `int`, `float` | **Currently effective** task intent ONLY |
| `remaining_budget_s`, `recovery_limit` | `float` (s), `int` (`3` in R36 vs `2` in R34) | Public task budget |
| `prior_cmd_status` | `"none" \| "accepted" \| "busy" \| "cancelled" \| "withdrawn" \| "rejected"` | Public outcome of previous command |

**Hard-Rejected Forbidden Keys** (runtime `ValueError`): `disturbances`, `release_b`, `seed`, `vision_seed`, `block_id`, `candidate_id`, `sample_id`, `future_slot_b_xy`, `slot_shift_tick`, `ground_truth`, `outcome`, `at42`, `label`, `fork_tick`.

---

## 2. Shared `propose` / `commit` / `withdraw` & Rollback Semantics

- **Pending Non-Reissue**: While a non-NOOP `CandidateProposal` is pending, subsequent `propose()` calls return `NOOP` (`reason="pending_proposal_inflight"`) and NEVER re-submit or mutate committed state.
- **Atomic `withdraw(proposal_id, reason)`**: Restores exact pre-proposal `PolicySnapshot` (`phase`, `phase_enter_tick`, `sub_iters`, `d2_wait_ticks`, `d2_contact_settle_ticks`, `recovery_attempts`, `base_reposition_count`, `inhand_polish_count`, `cid`, `last_cmd_tick`) with zero leaked side effects.
- **Deterministic `commit(proposal_id, accepted_epoch, plant_event)`**: Promotes the staged post-proposal state and updates `last_committed_epoch` and `prior_cmd_status`.
- **Canonical Snapshot (`snapshot()` / `restore()`)**: Pure UTF-8 canonical JSON serialization of all mutable fields; identical inputs produce bit-identical proposals and snapshots.

---

## 3. H2 Decision Logic & Separate D2 / D3 Ablations

### A. `D2_H2` — Contact-Aware, Stall-Aware & Noise-Aware Pre-Release (`DESCEND_PLACE`)
Addresses the exact physical failure modes observed in R34 (`F3 s0/s1/s4`, `F6 s5`) and R35 (`A2CF_13_BASE`):
1. **Table-Contact Vertical Jamming (`F3 s0/s1/s4` & `A2CF_13_BASE`)**: `H1` required `|ee_z - 0.530| <= 6.5 mm` for up to `sub_iters = 8` even after `(obj_support & 4) != 0` blocked further descent (`ee_z = 0.537..0.545 m`), wasting `0.90–1.35 s` and causing `SAFETY_STOP:lost_foot_support` on `F3 s0`. `D2_H2`:
   - Caps `DESCEND_PLACE` micro-steps at `MAX_D2_SUB_ITERS = 5` (matching `B1`'s safe upper bound).
   - Tracks `prev_ee_z_m` across micro-steps: once `(obj_support & 4) != 0`, `sub_iters >= 3`, `|ee_z - prev_ee_z_m| < 0.0025 m` (vertical stall on rigid table!), `ee_z <= 0.552 m`, `obj_err_mm <= 10.5 mm`, and settled (`d2_contact_settle_ticks >= 6` or `d2_wait_ticks >= 12`), releases cleanly (`release_table_supported_stall`) instead of ramming the table!
2. **Premature First-Touch Release & Observation Staleness (`F6 s5`)**: `H1` released on the first noisy frame with `ee_z_err <= 6.5 mm` (`sub_iters = 2`), even when the cube had just touched Table B (`obj_z` still compressing, `xy_err = 6.7 mm`). `D2_H2`:
   - If `obs_dropped` or `obs_age_ticks > 4`, waits for fresh observation up to `MAX_OBS_WAIT_TICKS = 8` ticks (`0.08 s`), then falls back cleanly to latest estimate (never livelocks!).
   - Requires `d2_contact_settle_ticks >= 6` (0.06 s consecutive table contact with `obj_spd < 0.025 m/s`) OR `sub_iters >= 3` before `release_now`, strictly bounded by `MAX_D2_WAIT_TICKS = 18` ticks (`0.18 s` worst-case wait cap!).
   - Permits existing `inhand_polish` micro-step ONLY when `obj_err_mm > 10.5 mm`, `sub_iters < 5`, and `(obj_support & 4) == 0` (airborne) or first-touch adjustment (`sub_iters == 2`) with fresh observation (`obs_age_ticks <= 4`).

### B. `D3_H2` — Split Physical vs. Claim Budget & Uncertainty-Aware Reach (`VERIFY_TERMINAL`)
1. **Body-Frame Reach Margin with Observation-Age Contraction**:
   - Nominal ARM reach envelope: `dx in [0.365, 0.455] m`, `|dy| <= 0.160 m`, `|dyaw| <= 0.35 rad`.
   - Under delayed/dropped vision (`obs_age_ticks > 0`), contracts lateral reach margin by `margin = min(0.024, 0.004 * obs_age_ticks)` (`m`) so borderline noisy states safely fall back to `BASE` instead of attempting a fragile edge grasp.
2. **Split Physical Delivery vs. Retract+Verify Budget**:
   - `t_obs_pad = min(1.2, 0.25 * obs_age_ticks)`
   - `t_phys_arm = 10.2 + t_obs_pad`, `t_claim_arm = t_phys_arm + 2.15` (reflecting empirical `1.75–1.80 s` retract + `0.35 s` verify wait)
   - `t_phys_base = 13.0 + t_obs_pad`, `t_claim_base = t_phys_base + 2.15`
   - Primary-endpoint aware selection (`recovery_attempts < recovery_limit`, where `recovery_limit = 3` in R36 vs `2` in R34):
     - If in contracted ARM envelope and `t_rem_s >= t_phys_arm`: select `ARM` (tag whether `claim_feasible = t_rem_s >= t_claim_arm`).
     - Else if `base_dock_feasible` and `t_rem_s >= t_phys_base`: select `BASE` (out-of-domain / borderline-age fallback!).
     - Else: safe `HOLD` refusal (`OP_RELEASE`).
