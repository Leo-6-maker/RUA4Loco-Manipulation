# SYS0-R35-A2 T1-S2 Natural-Budget Prefix Screening Protocol (Pre-Launch Frozen)

**Charter**: `docs/plans/R35A_T1_REVIEWED.md` §A2  
**Official Fixed Matrix**: `research/r35a/t1_s2/t1_s2_matrix.json`  
**Official Matrix Raw SHA-256**: `c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef`  
**Frozen Plant Binary**: `testbed35a_a2` (`SHA-256 = c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a`)  
**Frozen Controller**: Unmodified R34 `H1` / `G1` (`A2PrefixScreenController`, `prefix_screen_mode=True`, `obs_mode="oracle"`, `init_grip=0.044`)

---

## 1. Scientific Scope & Strict Stop Boundary

1. **Prefix Screen Only**: Executes strictly the 16 fixed cells (`T1S2_01..T1S2_16`, 4 Latin-balanced `(phase, shift)` blocks × 4 `(slot_b_y, release_b_Fy)` combinations) in exact rank order.
2. **Zero Counterfactuals / Zero Reruns**: `max_prefix_starts = 16`, `reruns = 0`, `counterfactual_starts = 0`. Execution stops immediately at the first Table-B D3 decision point via protective `OP_RELEASE` + 10-step isolation tail (`R35A_PREFIX_SCREEN_STOP=1`), submitting **ZERO** Table-B recovery actions.
3. **No Quota Early Stopping & No Outcome Peeking**: All 4 fixed blocks execute in rank order unless an explicit stop condition triggers. Controller inputs contain strictly `public_task` (`slot_b_xy`), `phase`, `shift`, `duration_ticks=4200`, `obs_mode="oracle"`, and `init_grip=0.044` — never disturbance tables, future states, ranks, or target strata.
4. **Honest Block Denominator**: Because 4 `(phase, shift)` blocks are crossed with 2 distances (`y = 1.12, 1.18 m`) and 2 negative-y impulses (`-1.25 N / -0.150 N·s`, `-1.55 N / -0.186 N·s`), results are reported by all 4 blocks and NEVER claimed as 16 independent random seeds. This is an independent screening campaign, never pooled with A2-S (`a2_screen_v3_20261226`).

---

## 2. Frozen Runtime & Lock Controls

- **Exact Plant Environment Flags**:
  - `ASYNC_REALTIME=0`
  - `R35A_PREFIX_SCREEN_STOP=1`
  - `R35A_FREEZE_TASK_TICK=4200`
  - `R35A_EXTRA_CYCLES=0`
  - `R35A_EXTEND_HOLD=0`
  - `R35A_CHECKPOINT_TICK` **UNSET** (no pre-known fork tick; plant dumps 11-block checkpoint naturally upon `OP_RELEASE`).
- **Live On-Disk Integrity**: Live SHA-256 check of `testbed35a_a2` (`c5a5650126cb86e8...`), all 10 frozen R34 assets + `scene_two_station.xml`, `a2_candidates.json` (`489afa7e...`), and `t1_s2_matrix.json` (`c583c9c1...`).
- **Self-Held Shared Exclusive Lock**: Runner holds `fcntl.flock(LOCK_EX | LOCK_NB)` on `$HOME/.cache/rua/r35-physics.lock` continuously across all 16 child processes until exit (never outer-wrapped with duplicate `flock`).
- **Single Consumption & Clean Tree**: Refuses launch if git tree is dirty, campaign directory already exists, or global receipt `t1_s2_consumption_receipt.json` already exists. Writes per-cell `intent.json` prior to each child launch.

---

## 3. Full Per-Tick Telemetry & Per-Block Prefix Verification

- **Per-Tick Agent Stream (`agent_stream.csv`)**: Every 100 Hz tick records raw visible observation (`obj`, `base`, `ee`, `pad_contacts`, `obj_support`, `feet_mask`, `arm_busy`, `walk_busy`, `plant_epoch`), `phase_before`, `phase_enter_tick_before`, `phase_after`, `phase_enter_tick_after`, and exact agent-proposed command `(cmd_op, cmd_cid, cmd_epoch, cmd_v0..v3, cmd_grip)`.
- **Disturbance Timing Telemetry (`t1_s2_disturbance_telemetry.csv`)**: Uses actual fired steps and effective impulses from `disturbance_log.csv`, recording `open_grip -> release_b_first_active -> detach / re-contact` timing.
- **Per-Block Same-Distance Prefix Audit (`t1_s2_pair_prefix_audit.csv`)**: After completing each block, compares `(y=1.12: -1.25N vs -1.55N)` and `(y=1.18: -1.25N vs -1.55N)` strictly before `min(release_b first_active_abs_step)` across `states.bin` cols `0..62`, `ticks.bin` non-wall cols, `events.csv` non-wall cols, exact `used_ids` SET, and `agent_stream.csv` visible obs + proposals; pending `release_b` parameters are listed separately. Any unexplained pre-`release_b` prefix divergence halts immediately and seals evidence.

---

## 4. Exact Boundary Rules, Candidate Selection & Watchlist

- **T1 Closed Integer Window**: `3001 <= fork_tick <= 3120` (`t_rem_s in [10.80, 11.99]`).
  - `fork_tick <= 3000`: outside T1 (early; `T2`/`T3` or earlier) — NOT admitted to T1.
  - `fork_tick >= 3121` (`t_rem_s <= 10.79 s < 10.80 s`): outside T1 — NEVER merged into T1. In-domain natural refusals (`h1_natural_action == "refuse_HOLD"`) are logged separately in `t1_s2_below10_8_watchlist.csv`.
- **A2 Eligibility**: Standard A2 criteria (`decision_point_reached`, `recovery_attempts_before <= 1`, `base_dock_feasible`, `not yaw_only_mismatch`, `(obj_support & 4) != 0`, `pad_contacts == 0`, `obj_z >= 0.45`, zero safety stops).
- **Distinct-Block Future Candidate Selection**: Independently for `T1_in` and `T1_out`, select up to 2 qualified rows earliest by `rank` with **distinct `block`**, retaining ALL other qualified rows in full. Empty strata remain explicitly empty.
- **Stop Conditions (Seal & Halt Without Retry)**: Safety stop, unexplained pre-`release_b` prefix divergence, lock failure, asset/binary drift, abnormal write/crash, or evidence contamination.
