# SYS0-R35-A3 Critical-Budget Counterfactual Closeout Protocol (Pre-Launch Frozen)

**Charter**: `docs/plans/R35A_CLOSEOUT.md` · **Approval Grant**: `reports/audit_r35/A3_APPROVAL.json`  
**Grant ID**: `r35-a3-t1-03-05-v1` · **Approval Raw SHA-256**: `b513785bd7af2ea9e286e698cacea89175092e896ac30d1b5e70219dfc2760b9`  
**Base Results SHA**: `b51db13c5cb7a3ead4ec42137d5cb2811cf00643` · **Screen Execution SHA**: `7d81b20d3c0bcfbe1c373b44d685e769b88c0e90`  
**Frozen Plant Binary**: `testbed35a_a2` (`SHA-256 = c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a`)

---

## 1. Scientific Question & Strict 8-Cell Allocation

Tests whether H1's natural in-domain `permit_ARM` choice at ~11.7 s remaining budget (parallel two-station, oracle obs, after 1 Table-A recovery) achieves 42 s physical delivery, whether forcing `BASE` alters physical outcome, and whether retract + credible claim fit before tick 4200:

| Order | Cell ID | State | `origin / fork_tick / fork_k` | `t_rem` | Branch |
|---:|---|---|---|---:|---|
| 1–4 | `A3_T1S2_03_{orig_H1,ARM,BASE,HOLD}` | `T1S2_03` (Block 1, `q=0`, `y=1.18`, `-0.186 N·s`) | `5690 / 3028 / 20830` | `11.72 s` | `orig_H1`, `ARM`, `BASE`, `HOLD` |
| 5–8 | `A3_T1S2_05_{orig_H1,ARM,BASE,HOLD}` | `T1S2_05` (Block 2, `q=1`, `y=1.12`, `-0.186 N·s`) | `5820 / 3022 / 20930` | `11.78 s` | `orig_H1`, `ARM`, `BASE`, `HOLD` |

- `count = 8`, `reruns = 0`, `additional_screens = 0` (`2` states / `6` distinct state-action pairs; `orig_H1` vs `ARM` is natural parity check, never double-counted).
- Both states are strong-disturbance (`-0.186 N·s`) in-domain `T1_in`: no impulse comparison, no out-of-domain or `< 10.8 s` samples, no universal success-rate or premature-refusal claims.

---

## 2. Hardened Pre-Launch & Runtime Invariants

1. **Source Archive Pre-Verification (`prelaunch_a3_audit.json`)**: Verifies all 5 upstream SHAs in `A3_APPROVAL.json`, body-frame geometry, D3 eligibility, pre-RELEASE `used_ids` SET, independent `-1` derivation on `plant_exec_and_disturbances[7]` with exact `+1` reverse restoration, and `0/25` real flips on historical A2-CF under `v6`.
2. **Plant-Exact Judge v6 (`scoring_a3_v6.py`)**: Anchors `live_epoch = 1` from frame 0, marks `busy`/`outside`/`walk_outside` as consuming `used_ids` (rejecting subsequent ID reuse), checks unknown events, finite params, exact 4198/4199/4200 WALK first-RL-use (catching `T1S2_03` 4198 & 4199 -> `21000`, `T1S2_05` 4199 -> `21002`) vs pre-use cancel, and cross-checks raw 52-double `feed_raw_52d.bin` + 12-double `proposals_raw_12d.bin`.
3. **Full Loss-Free Per-Tick Recording**: Saves `feed_raw_52d.bin`, `obs_visible_52d.bin`, `proposals_raw_12d.bin` (masking `token` index 8 during comparison/hashing; never publishing raw tokens), `fsm_stream.csv`, and T1-S2-compatible `agent_stream_proj.csv`.
4. **Atomic Cross-Directory In-Lock Single Consumption**: Verifies clean git tree, `HEAD == origin/research/r35a-agy`, ancestor `b51db13c...`, live binary & 10 assets, and `origin/main:reports/audit_r35/A3_APPROVAL.json` verbatim bytes. Acquires self-held `$HOME/.cache/rua/r35-physics.lock`; **inside the lock**, re-reads the grant and atomically creates `$HOME/.local/state/rua/r35a-consumed-v1/r35-a3-t1-03-05-v1.json` via `O_CREAT | O_EXCL` + `fsync` + parent dir `fsync`.
5. **Exact Plant Env Flags**: `ASYNC_REALTIME=0`, `R35A_PREFIX_SCREEN_STOP=0`, `R35A_CHECKPOINT_TICK=<fork_tick>`, `R35A_FREEZE_TASK_TICK=4200`, `R35A_EXTRA_CYCLES=280`, `R35A_EXTEND_HOLD=1` ONLY for `HOLD` (`0` otherwise). Controller NEVER sees `fork_tick`, `candidate_id`, disturbances, or labels.
6. **Unique Launch Command** (only after execution commit CI is GREEN):
   ```bash
   uv run --locked python research/r35a/a3/run_a3.py --campaign v1_20261226
   ```
7. **Primary Endpoint & Stop Rule**: Primary endpoint is 42 s terminal physical delivery (`primary_phys_delivery_42`), reported alongside post-final-regrasp chain milestones, retract exit, causal `claim_time_credible`, `final_credible_delivery_42`, continuous 100-step low-speed, 44 s continuation, and `HOLD` drift. Safety stop, crash, unauthorized action, false claim, prefix/version mismatch, lock error, or contamination halts remaining cells immediately and seals evidence with zero reruns.
