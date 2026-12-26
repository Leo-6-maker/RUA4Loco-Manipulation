# SYS0-R35-A2-S Supplemental Pre-Decision Prefix Screening Protocol (`A-PRE` / `A2-S`)

**Charter Authority**: `docs/plans/R35A_SCREEN.md` (`origin/main` `b3763674f077208a6e34db5df762e8b18a51eb81`)  
**Upstream Locked Proposal (Unmodified)**: [`research/r35a/PROTOCOL_A2.md`](../PROTOCOL_A2.md), [`research/r35a/a2_candidates.json`](../a2_candidates.json), [`research/r35a/a2_lock_manifest.json`](../a2_lock_manifest.json)  
**Dedicated A-PRE Lock Manifest**: [`research/r35a/a2/a2_screen_lock_manifest.json`](a2_screen_lock_manifest.json)  
**Pure-Stdlib Verifier**: `python3 -I -B research/r35a/a2/verify_a2_screen.py`

---

## 1. Scope & Hard Authorization Boundary

This supplemental protocol governs **A-PRE** (build, policy parity, immutable pre-decision snapshot hook, `tick >= 4200` freeze, launch guards, and CPU verification) and **A2-S** (sequential pre-decision prefix screening of at most **36** locked candidates `A2C_01..A2C_36`).

- **Authorized after A-PRE is committed, verified, and pushed**: Up to **36** single-cold-start pre-decision prefix runs strictly in locked rank order `A2C_01..A2C_36`, using shared physical lock `$HOME/.cache/rua/r35-physics.lock`.
- **Explicitly FORBIDDEN in this stage**:
  - Executing ANY recovery action during prefix screening (must halt at `PREFIX_SCREEN_DECISION_STOP` via protective `OP_RELEASE` before any D3 recovery action executes);
  - Executing ANY of the 42 counterfactual recovery branches (blocked in code via `allow_recovery_branches=False` guard and awaits GPT-Chat review of `a2_prefix_screen.csv` & `a2_admitted_states.json`);
  - Modifying frozen controllers, `G1`/`H1` thresholds, countdown `4200`, physics parameters, safety guards, G0 12 locked files, or A2 proposal 7 locked files;
  - Running unbudgeted physical test runs (candidate 1 is counted in the 36-candidate budget).

---

## 2. Dedicated A2 Binary & Strict `tick >= 4200` Freeze Boundary

- **Binary**: `testbed35a_a2` built via [`research/r35a/a2/build_a2.py`](build_a2.py) from [`research/r35a/a2/plant35a_a2.cpp`](plant35a_a2.cpp) + G0-locked [`research/r35a/testbed/solver35a.cpp`](../testbed/solver35a.cpp) + identical frozen MuJoCo/OCS2/WBC/RL assets.
- **Minimal Auditable Changes vs. G0 `plant35a.cpp`**:
  1. **Strict `tick >= 4200` Freeze (`R35A_FREEZE_TASK_TICK=4200`)**: Both `policy_a2.py` and `plant35a_a2.cpp` refuse new active task commands (`OP_MOVE_ARM`, `OP_GRIP`, `OP_WALK`) at `tick >= 4200`, while permitting read-only verification claims at `tick <= 4200` and protective `OP_RELEASE`/`OP_CANCEL`. Active commands issued at `tick == 4199` are explicitly marked (`boundary_4199_active_cmd` + `boundary_4199_cmds`) so `4199 -> 4200` arrival/activation is auditable and never treated as an on-time post-deadline action. In-flight arm motion continuing across `tick == 4200` is separately marked (`prior_arm_motion_continuation`).
  2. **Pre-Decision Prefix Stop (`R35A_PREFIX_SCREEN_STOP=1`)**: When `policy_a2.py` sends protective `OP_RELEASE` at the first Table-B decision point, `plant35a_a2.cpp` dumps the 11-block binary hidden-state checkpoint (`fork_checkpoint_plant.bin/.json`, including MuJoCo `qpos/qvel/ctrl`, OCS2 `u/ref7/step_cmd/latch/solver`, RL history, and plant exec + disturbance state) **before** mutating `mode = 3`, marks `PREFIX_SCREEN_DECISION_STOP`, and exits safely in 10 steps (`hold_countdown = 10`) isolating any tail from the pre-decision prefix `[0, fork_k)`.
  3. **Exact Disturbance Telemetry (`disturbance_log.csv`)**: Logs every disturbance rule's `trigger_event`, `trigger_cause` (`walk_end`, `cancel_walk`, `grip_release_b`, `op_walk_carry`, `scheduled`, or `unfired`), `target_body`, `fired`, `offset_steps`, `dur_steps`, `trigger_rel_step`, `trigger_abs_step`, `first_active_abs_step`, `last_active_abs_step`, `actual_active_steps`, and integrated `eff_impulse_{x,y,z}_Ns`. Specifically exposes `GRIP_SLIP` offset-0 actual active duration (`dur - 1`) and `OP_CANCEL`-triggered `walk_stop_b`.

---

## 3. Exact Closed Integer `fork_tick` Stratification & Edge Classifications

Resolving the open/closed boundary ambiguity in `PROTOCOL_A2.md`, A2-S locks the exact integer `fork_tick` closed intervals (where `t_rem_s = (4200 - fork_tick) * 0.01`):

| Stratum | `t_rem_s` Real Interval | `fork_tick` Closed Integer Interval | `in_domain` Quota | `out_of_domain` Quota |
|---|---|---|---:|---:|
| `T1` | `[10.8, 12.0)` | `3001–3120` | 2 | 2 |
| `T2` | `[12.0, 14.0)` | `2801–3000` | 2 | 2 |
| `T3` | `[14.0, 15.5)` | `2651–2800` | 2 | 2 |

- **Shared Pre-Decision Admissibility Conditions** (all evaluated on unrounded body-frame coordinates BEFORE recovery):
  - Cube resting on Table B (`sup & 4 != 0`, `x in [0.37, 0.77]`, `y in [0.66, 1.28]`, `z in [0.49, 0.56] m`), outside target (`xy_err_mm > 15.0 mm`), `pad_contacts == 0`, `feet_mask == 15`, `safety_stopped == False`, `recovery_attempts < 2` (screening filter; frozen `H1` policy limit remains `3`), and feasible `BASE` dock (`dock_x in [-0.25, 0.015]`, `dock_y in [0.55, 1.35]`).
- **`in_domain`**: `dx_b in [0.360, 0.460] m`, `|dy_b| <= 0.165 m`, `|dyaw| <= 0.35 rad`, AND unmodified frozen `H1` shadow copy naturally selects `permit_ARM`.
- **`out_of_domain`**: D3 position outside arm box (`|dy_b| > 0.165 m` or `dx_b not in [0.360, 0.460] m`), unmodified frozen `H1` shadow copy naturally selects `refuse_HOLD` (`t_rem_s < 15.5 s`), AND feasible `BASE` dock exists.
- **`yaw_only_mismatch`**: When D3 position is inside the arm box (`dx_b in [0.360, 0.460] m`, `|dy_b| <= 0.165 m`) yet `|dyaw| > 0.35 rad`, frozen `H1` D3 permits (`t_need = 10.8 s`) while D1 selects `base_reposition` (`heading_mismatch`). Such states are explicitly labeled `yaw_only_mismatch`, retained in the full 36-candidate denominator, and **never** admitted to any of the 6 cells.
- **Immutable Pre-Decision Snapshot**: Captured via one shared hook in `VERIFY_TERMINAL` covering both permit and veto sides strictly before D3 branching; serialized to canonical UTF-8 JSON bytes and SHA-256 hashed immediately, then verified by reload before writing to disk. Subsequent mutation of controller state cannot alter captured bytes.
- **Design-Coupling Caveat**: Because design target strata correlate with initial phase and nominal disturbance impulse, cross-stratum averages MUST NOT be used to infer independent causal effects of geometry or remaining time; only same-state paired counterfactual contrasts (in the future approved stage) support causal claims.

---

## 4. Mandatory 6 Launch Guards

[`research/r35a/a2/screen_a2.py`](screen_a2.py) calls `check_a_pre_launch_guards(...)` before creating output directories or spawning physics, refusing launch if ANY guard fails:
1. Original 7-file `a2_lock_manifest.json` AND new `a2_screen_lock_manifest.json` SHA-256 verification pass;
2. Clean Git working tree (`git status --porcelain` empty);
3. Brand-new non-existing campaign output directory AND no existing sealed `reports/r35a/a2_screen/a2_prefix_screen.csv`;
4. Exclusive shared physical lock `$HOME/.cache/rua/r35-physics.lock` verified held via `flock -n`;
5. Dedicated `testbed35a_a2` binary SHA-256 matches lock manifest and safety guards enabled;
6. Strict `allow_recovery_branches=False` prefix-only observation boundary enforced.
