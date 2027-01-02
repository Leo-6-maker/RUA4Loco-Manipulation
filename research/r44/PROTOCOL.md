# R44 Pre-Lock Protocol (`research/r44-agy`)

- **Authorization Status**: **`LAUNCH_AUTHORIZED = False`**（本分支仅完成 H0–1.5 离线设计与代码/矩阵锁定，**0 次新物理启动**；待项目负责人与主审签发正式 R44 启动授权书后，由单次授权提交写入窗口、总额、执行 SHA、矩阵 SHA、非劣容差与 STOP 路径，方可启动任何物理回合）
- **Branch / Base**: `research/r44-agy` branched cleanly from `origin/main` (`c7c431bb9d079955a9359122d8ea334ea92f6b14`), referencing R43 PR #3 errata (`dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0`)
- **Frozen Invariants**: `tail.PLANT` (`56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`), frozen G1 skills, native safety protection, stance/deadline `4192`, `byaw = row[42]`, XR/R1, deployable observation boundary, blind physical grader.

## 1. Experimental Matrix Locks (Total Max = 556 Starts)

| Stage | Design | Blocks × Arms | Max Starts | Matrix File & Locked SHA-256 |
|---|---|---:|---:|---|
| **G1** | Historical same-prefix mechanism study (`V`, `V_RT`, `V_TV_MF`, `R2`); deterministic sync replay (`ASYNC_REALTIME=0`) up to `fork_tick`, closed-loop post-fork; **never pooled into G2** | `16 × 4` | **64** | `blocks_g1.csv` (`c4530a96822f10db1e65574b09a279119cbdce22f557108d3a48c48ed0eb1b13`) |
| **G2** | Fresh-seed real-async `SL` confirmatory 3-arm study (`B`, `V`, `R2`): `2 delays (0/40 ms) × 4 RL phases × 6 arm perms × 3 reps` | `144 × 3` | **432** | `blocks_g2.csv` (`cb1d258b541ec1f3a61c006f3633777634f9011d758742208a29c694b893ac29`) |
| **G3** | Fresh-seed nominal migration screening (`F1, F2, F3, F4, F6 × 2 delays × 2 reps`, arms `B`, `V`, `R2`) | `20 × 3` | **60** | `blocks_g3.csv` (`32ddc4136cf762218bf47efc7a482a32c31bdd60bf7abe9811a644f99e799f0c`) |
| **Total** | Priority preserves **G2** under remaining-time whole-block check | **180 blocks** | **556** | **0 seed collisions with R41/R42/R43** |

## 2. Locked Switches & Adoption Criteria (Confirm Pre-Launch)

- **Switches (`research/r44/policy.py`)**:
  - `B`: shared-fix baseline (`byaw=42`, `4192`, `R42B_SAFE_DOCK_V2`, `R42A_STRICT_WG_V2`)
  - `V`: frozen enhanced baseline (`RT=False, TV=False, MF=False`)
  - `V_RT`: `V` + `t >= 3940` urgent 0.72 s vertical retract ONLY (`RT=True, TV=False, MF=False`)
  - `V_TV_MF`: `V` + `TV` (`skip_ret2` and `fast_done` logged separately!) + `MF` ONLY (`RT=False, TV=True, MF=True`, `dist >= 86 mm`)
  - `R2`: complete combination (`RT=True, TV=True, MF=True`), bit-identical constants to R43 `R2`.
- **G2 Primary Endpoint & Adoption Rule (Proposed for Pre-Launch Lock)**:
  - Primary comparison: **`R2 − V` on `J`** over full 144-block denominator (`two-sided exact McNemar p < 0.05` AND positive point estimate).
  - Non-inferiority on `at42`: `R2 − V` `at42` point estimate `≥ 0` AND one-sided 95% stratified block bootstrap lower bound **`> -5.0 pp`** (proposed margin; adjust ONLY before formal launch lock).
  - Safety / integrity gate: `0` added safety stops and `0` false public claims; any safety stop, unauthorized write, false public claim, truth leak, or integrity fault triggers immediate global STOP (`r44-agy-v1-STOP.json`) across all physical stages.
  - Secondary checks: `V − B` and `R2 − B` verify prior enhancement and total system gain; `0/40 ms` stratified deltas, physical vs control-tick vs IPC wall clocks, and `skip_ret2` vs `fast_done` reported separately.

## 3. Formal Launch Authorization Fields Required Before Unlocking

Before switching `LAUNCH_AUTHORIZED = True`, formal authorization must explicitly lock:
1. Exact 12-hour UTC / Beijing window and no-new-block cutoff (`>= 45 min` settlement reserve).
2. Maximum total physical starts (`<= 556`, with explicit G1/G2/G3 caps and G2 priority rule).
3. Locked execution commit SHA (containing `policy.py`, `design.py`, `runtime.py`, `g1_replay.py`, `runner.py`).
4. Locked SHA-256 of `blocks_g1.csv`, `blocks_g2.csv`, `blocks_g3.csv`.
5. Confirmed `NON_INFERIORITY_AT42_MARGIN_PP` (`-5.0 pp` proposed).
6. Shared lock path (`$HOME/.cache/rua/r35-physics.lock`) and STOP marker (`$HOME/rua-experiments/r44-agy-v1-STOP.json`).
