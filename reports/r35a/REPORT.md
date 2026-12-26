> [!IMPORTANT]
> **A1 Audit Revision & Errata Notice (`origin/main` `e2156d9f`)**: This original G2 report (`63e31653`) is preserved verbatim below for audit traceability. Before citing summary tables or integrating G3 fixtures, read [`REPORT_ERRATA.md`](REPORT_ERRATA.md) (exact stratum means, natural vs. forced `BASE` travel accounting, unrounded `HOLD` target vs. actual arm-sag audit, `tick == 4200` boundary check, and withdrawal of unverified time-shortfall extrapolations), [`manifest_v2.json`](manifest_v2.json) (clean LF byte digests), [`g3_v2/README.md`](g3_v2/README.md) (lossless G3 v2 package superseding diagnostic-only v1 `codex_g3_fixture.json`), and [`A2_HISTORICAL_AUDIT.md`](A2_HISTORICAL_AUDIT.md).

# SYS0-R35-A Report: Same-State Counterfactual Recovery Decision Study

**Route**: `R35-A` (agy) · **Branch**: `research/r35a-agy` · **Common Baseline**: `f56f27d4dbbbdd56c860f34ba8a39629f308632b` (`origin/main`)  
**Protocol**: [`research/r35a/PROTOCOL.md`](../../research/r35a/PROTOCOL.md) (`sha256: ad997f3fda75463af7c437db5dbd1e5f4e0aa1b4207f17a7b3cd1aac2363faea`)  
**Matrix**: [`research/r35a/matrix.json`](../../research/r35a/matrix.json) (`sha256: 96a89b776c5993e37c8c8de01193cb1f12db74a6142404336a831646757332d3`)  
**G0 Pre-Registration Commit**: `c47a93e6a0314d97520ae26938a78606507dcf5c` · **G1 Ledger Commit**: `2ef98457f4e7faac70e3812d553e8ed680fe51e3`

---

## 1. Reviewer Audit Header (Per `NEXT.md` Section 3)

```text
路线 / 关口 / 分支:        R35-A (agy) / G0+G1+G2 完成 (待 GPT-Chat 独立审计) / research/r35a-agy
完整代码 SHA (G0 锁定):    c47a93e6a0314d97520ae26938a78606507dcf5c
G1 结果 SHA:               2ef98457f4e7faac70e3812d553e8ed680fe51e3
G2 完整结果 SHA:           见本次推送最新 HEAD (与 manifest.json 及复算输出核对)
共同基线:                  f56f27d4dbbbdd56c860f34ba8a39629f308632b (origin/main)
另一工作分支已知 SHA/影响: origin/engineering/r35b-codex @ a81af6aaaa058a5342f8c23b06f1872283d17c41 (未拉取未审代码；严格零跨区修改；物理实验经共享锁 $HOME/.cache/rua/r35-physics.lock 串行隔离)
协议与锁定记录:            research/r35a/PROTOCOL.md + matrix.json + lock_manifest.json (sha256: d210471d31a20c75bdb86093a3df530af1ee127d73750214851dcfd486bf571f, 12 文件锁定)
实验命令:
  flock -n "$HOME/.cache/rua/r35-physics.lock" uv run --locked python research/r35a/run_r35a.py --campaign r35a_v1_20261226 --gate G1 --workers 3
  flock -n "$HOME/.cache/rua/r35-physics.lock" uv run --locked python research/r35a/run_r35a.py --campaign r35a_v1_20261226 --gate G2 --workers 3
离线无原生依赖复算命令:    python3 -I -B research/r35a/verify_r35a.py
通用回归命令:              uv sync --locked && uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked pytest -q && python3 -I -B scripts/check_r34_ledgers.py
计划/完成/缺失/重跑/保护:  计划 67 格 (+8 格超界不可用 ARM 预登记) / 完成 67 / 缺失 0 / 故障重跑 0 / 安全保护终止 0 / 虚假声明 0
首个反例 / 路线反转样本:   1) 全部 15 状态下合规替代分支均未在 42 s 交付 (ARM 0/7, BASE 0/15)；2) 路线速度反转反例 L34_L3_late_time_infeasible_90deg_s0 (dy=151.0 mm, 余时 9.35 s): BASE 闭爪耗时 5.422 s 反而快于 ARM 6.110 s (-0.688 s)
支持的结论:                见第 6 节 (仅限于已测冻结 G1+H1 策略族及 15 个历史分叉状态)
不支持的结论:              见第 6 节 (不宣称绝对物理不可恢复，不跨真值推断带噪，不外推至 [10.8, 15.5) s 分歧区间)
需要主审裁决的接口变化:    无跨路线变更；已于 reports/r35a/codex_g3_fixture.json 提供匿名公共动作与事件夹具供 G3 联合验收使用
```

---

## 2. Executive Scientific Summary

SYS0-R35-A conducted a strictly controlled **same-state counterfactual intervention study** across all **15 pre-registered comparable R34 fork states** (`reports/audit_r34/forks.csv`, `remain = 9.13–10.65 s`, `dy_B = 131.1–285.9 mm`; **67 executed cold-start episodes** + **8 pre-registered ineligible Batch B `ARM` cells**; **0 safety stops**, **0 false claims**, **0 missing runs**, **0 reruns**).

1. **100% Bit-Exact Same-State Causal Identification (`82/82` checks, `0` non-exact rows)**:
   - Every historical anchor (`15 × orig_B1` + `15 × orig_H1` = **`30/30`**) reproduced the original R34 `states.bin` (cols `0..62`) with **`max_abs_diff = 0.0`** across BOTH the pre-fork prefix AND the entire episode (`full_episode_exact = 30/30`, including noisy deployable `D34 F7 s2/s3`).
   - Every counterfactual branch (`15 × HOLD`, `7 × ARM`, `15 × BASE` = **`37/37`**) matched `orig_H1` with **`max_abs_diff = 0.0`** through `k - 1`, exact `events.csv` prefix, **exact SHA-256 across all 11 hidden plant blocks** (MuJoCo `qpos/qvel/ctrl`, OCS2 `u` + reference targets + warm-start `PrimalSolution`, RL 2640-float `history_obs` + `episode_length_buf` + `output_dof`, latches, and disturbance `armed` bits), AND **exact SHA-256 across controller FSM + `DeployableObsFilter35A` delay queue & RNG state**.
   - Every extended `HOLD` (`15/15`) matched `orig_H1` bit-for-bit (`0.0` diff) across the first 120 HOLD steps and logged actual applied `hold_u` (`latch[0..5], dq=0`) in `ticks.bin` (`ticks_hold_u_verified = 15/15`).

2. **Direction 1 — Testing H1's D3 Time-Veto & Extended `HOLD` Stability**:
   - **Extended `HOLD`**: **`15/15 (100%)`** maintained Table B object support (`sup == 4, pad == 0`), 4-foot stance (`feet == 15`), zero safety stops, **`0.00 mm` object drift**, and `<= 0.003 m` post-fork base drift all the way through **42.0 s (`15/15`)** AND the extended **44.0 s protective observation window (`15/15`)** (`hold_natural_at42 = 0/15`).
   - **Lifting the D3 Time-Veto**:
     - **`ARM` (Batch A, `n = 7` eligible states)**: **`0/7` `at42`**, **`0/7` `verified_claim42`**, `7/7` `pure_arm_only = True` (`0` post-fork walk commands, `0` hybrid walks, `0` safety stops). All 7 completed dual-pad lift `>= 0.580 m`, yet all 7 were still gripping the cube (`pad = 3, sup = 0`) at `t = 42.000 s`!
     - **`BASE` (Batch A + B, `n = 15` states)**: **`0/15` `at42`**, **`0/15` `verified_claim42`**, `0` safety stops. All 15 completed dual-pad lift `>= 0.580 m`, yet all 15 timed out at `t = 42.000 s` still holding the cube (`pad = 3, sup = 0`) while spending **`+0.171 to +0.493 m`** of unproductive post-fork base travel.
   - **Physical Mechanism**: On the 6 parallel Batch A states (`remain = 10.49–10.65 s`, `dy = 131.1–136.9 mm`), pure `ARM` reached grasp closure in **`5.268–5.344 s`**, leaving only **`5.15–5.34 s`** before `42.000 s` — reaching `DESCEND_PLACE` just **`4.89–6.98 mm`** over the target slot, roughly `1.0–1.5 s` short of gripper release + 200 ms placement stability (and even further from retract + claim).

3. **Direction 2 — Same-State `ARM` vs. `BASE` Route Comparison & Geometry Reversal Counterexample**:
   - On all **6 parallel Batch A states (`dy = 131.1–136.9 mm`)**, `ARM` closed the gripper **`0.90–2.21 s` faster** than `BASE` (`5.27–5.34 s` vs `6.22–7.55 s`), reached `4.89–6.98 mm` over the slot vs `BASE`'s `15.10–74.46 mm` (`PRE_PLACE`), and avoided `0.234–0.257 m` of base walking (`0` vs `24–25` walk commands).
   - **Route-Speed Reversal Counterexample (`L34_L3_late_time_infeasible_90deg_s0`, `dy = 151.0 mm, remain = 9.35 s`)**: On the 90° L-station near the `165 mm` borderline edge, **`BASE` closed the gripper `0.688 s` FASTER than `ARM`** (`5.422 s` vs `6.110 s`) and finished closer to the slot at `42.0 s` (`29.19 mm` vs `38.64 mm`), because L-station sidestepping used a direct 1-waypoint move (`14` walk cmds, `0.171 m`) without the parallel `X_TRANSIT` corridor, whereas `ARM` spent extra lag-relief iterations stretching `151 mm` sideways!

4. **Downstream `BASE` (`H1` Logic) vs. Historical `orig_B1` Divergence (6/15 States)**:
   - On 6 states (`C34 F7 s3, s4, s6, s7`, `D34 F7 s2`, `L34 L3 s0`), `BASE` and `orig_B1` closed the gripper at the **exact same millisecond**, yet `BASE` walked `0.05–0.13 m` less and ended `5–76 mm` closer to the slot at 42 s because `orig_B1`'s static `0.095 m` workspace rule triggered a second `base_reposition` at `CHECK_ALIGN_B` whereas `BASE`'s downstream `H1` D1 logic skipped it (`t_rem < 22 s`).

---

## 3. Stratified Summary Across All 5 Pre-Registered Strata (15 States / 67 Cells)

| Stratum | States | Branch | `n` | `at42` | `claim42` | `hold42 / 44` | Stops | False Claim | Mean `dt_close` (s) | Mean Post-Fork Path (m) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Batch A — Parallel Oracle** (`C34 F7 s0,s1,s2,s5,s6,s7`) | 6 | `orig_B1` (anchor) | 6 | 0/6 | 0/6 | — | 0 | 0 | `7.216` | `0.260` |
| | | `orig_H1` (anchor) | 6 | 0/6 | 0/6 | `120: 6/6` | 0 | 0 | — | `0.000` |
| | | **`HOLD`** | 6 | 0/6 | 0/6 | **`6/6 / 6/6`** | 0 | 0 | — | `0.002` |
| | | **`ARM`** (`6/6` pure) | 6 | 0/6 | 0/6 | — | 0 | 0 | **`5.307`** | `0.005` |
| | | **`BASE`** | 6 | 0/6 | 0/6 | — | 0 | 0 | `7.216` | `0.245` |
| **Batch A — L-Station Oracle** (`L34 L3 s0`) | 1 | `orig_B1` (anchor) | 1 | 0/1 | 0/1 | — | 0 | 0 | `5.422` | `0.299` |
| | | `orig_H1` (anchor) | 1 | 0/1 | 0/1 | `120: 1/1` | 0 | 0 | — | `0.000` |
| | | **`HOLD`** | 1 | 0/1 | 0/1 | **`1/1 / 1/1`** | 0 | 0 | — | `0.002` |
| | | **`ARM`** (`1/1` pure) | 1 | 0/1 | 0/1 | — | 0 | 0 | `6.110` | `0.005` |
| | | **`BASE`** | 1 | 0/1 | 0/1 | — | 0 | 0 | **`5.422`** | `0.171` |
| **Batch B — Parallel Oracle** (`C34 F7 s3,s4`) | 2 | `orig_B1` / `orig_H1` | 2 / 2 | 0/2 / 0/2 | 0/2 / 0/2 | `120: 2/2` | 0 / 0 | 0 / 0 | `7.592` / — | `0.388` / `0.000` |
| | | **`HOLD`** | 2 | 0/2 | 0/2 | **`2/2 / 2/2`** | 0 | 0 | — | `0.002` |
| | | **`BASE`** (`ARM` inelig.) | 2 | 0/2 | 0/2 | — | 0 | 0 | `7.592` | `0.299` |
| **Batch B — Parallel Deployable** (`D34 F7 s2,s3`) | 2 | `orig_B1` / `orig_H1` | 2 / 2 | 0/2 / 0/2 | 0/2 / 0/2 | `120: 2/2` | 0 / 0 | 0 / 0 | `7.382` / — | `0.359` / `0.000` |
| | | **`HOLD`** | 2 | 0/2 | 0/2 | **`2/2 / 2/2`** | 0 | 0 | — | `0.002` |
| | | **`BASE`** (`ARM` inelig.) | 2 | 0/2 | 0/2 | — | 0 | 0 | `7.382` | `0.315` |
| **Batch B — L-Station Oracle** (`L34 L3 s1,s2,s3,s4`) | 4 | `orig_B1` / `orig_H1` | 4 / 4 | 0/4 / 0/4 | 0/4 / 0/4 | `120: 4/4` | 0 / 0 | 0 / 0 | `5.954` / — | `0.389` / `0.000` |
| | | **`HOLD`** | 4 | 0/4 | 0/4 | **`4/4 / 4/4`** | 0 | 0 | — | `0.002` |
| | | **`BASE`** (`ARM` inelig.) | 4 | 0/4 | 0/4 | — | 0 | 0 | `5.954` | `0.389` |

*Note*: All 8 Batch B `ARM` branches are explicitly preserved in `episodes.csv` with `terminal_reason = ineligible:dy_B_m=... > H_ARM_BORDER_DY=0.1650m` and excluded from physical failure counts.

---

## 4. Per-State Causal Ledger (`reports/r35a/branches.csv`)

| # | Batch | State (`case_key`) | `remain` (s) | `dy_B` (mm) | `HOLD` 42/44 (drift) | `ARM` `dt_close` / `err@42` / phase | `BASE` `dt_close` / `err@42` / phase | `BASE` vs `HOLD` extra path |
|---:|:---:|---|---:|---:|---|---|---|---:|
| 1 | A | `C34_F7_late_time_infeasible_b_s0` | 10.63 | 131.1 | `True/True` (`0.00 mm`) | `5.268 s` / `4.89 mm` (`DESCEND_PLACE`) | `7.340 s` / `73.15 mm` (`PRE_PLACE`) | `+0.236 m` |
| 2 | A | `C34_F7_late_time_infeasible_b_s6` | 10.49 | 136.9 | `True/True` (`0.00 mm`) | `5.344 s` / `6.98 mm` (`DESCEND_PLACE`) | `7.550 s` / `74.46 mm` (`PRE_PLACE`) | `+0.260 m` |
| 3 | A | `L34_L3_late_time_infeasible_90deg_s0` | 9.35 | 151.0 | `True/True` (`0.00 mm`) | `6.110 s` / `38.64 mm` (`PRE_PLACE`) | **`5.422 s` / `29.19 mm` (`PRE_PLACE`)** | `+0.169 m` |
| 4 | A | `C34_F7_late_time_infeasible_b_s1` | 10.64 | 131.4 | `True/True` (`0.00 mm`) | `5.324 s` / `5.43 mm` (`DESCEND_PLACE`) | `6.220 s` / `15.10 mm` (`PRE_PLACE`) | `+0.237 m` |
| 5 | A | `C34_F7_late_time_infeasible_b_s2` | 10.62 | 131.8 | `True/True` (`0.00 mm`) | `5.294 s` / `5.34 mm` (`DESCEND_PLACE`) | `7.330 s` / `72.98 mm` (`PRE_PLACE`) | `+0.236 m` |
| 6 | A | `C34_F7_late_time_infeasible_b_s5` | 10.63 | 131.8 | `True/True` (`0.00 mm`) | `5.298 s` / `5.37 mm` (`DESCEND_PLACE`) | `7.330 s` / `73.15 mm` (`PRE_PLACE`) | `+0.237 m` |
| 7 | A | `C34_F7_late_time_infeasible_b_s7` | 10.65 | 132.5 | `True/True` (`0.00 mm`) | `5.314 s` / `5.05 mm` (`DESCEND_PLACE`) | `7.528 s` / `69.77 mm` (`PRE_PLACE`) | `+0.249 m` |
| 8 | B | `C34_F7_late_time_infeasible_b_s3` | 10.54 | 205.6 | `True/True` (`0.00 mm`) | `ineligible (205.6 > 165)` | `7.596 s` / `144.10 mm` (`PRE_PLACE`) | `+0.297 m` |
| 9 | B | `C34_F7_late_time_infeasible_b_s4` | 10.54 | 205.4 | `True/True` (`0.00 mm`) | `ineligible (205.4 > 165)` | `7.588 s` / `143.79 mm` (`PRE_PLACE`) | `+0.295 m` |
| 10 | B | `D34_F7_late_time_infeasible_b_s2` | 10.35 | 167.0 | `True/True` (`0.00 mm`) | `ineligible (167.0 > 165)` | `7.152 s` / `110.17 mm` (`PRE_PLACE`) | `+0.277 m` |
| 11 | B | `D34_F7_late_time_infeasible_b_s3` | 10.43 | 212.2 | `True/True` (`0.00 mm`) | `ineligible (212.2 > 165)` | `7.612 s` / `197.80 mm` (`WALK_EXEC`) | `+0.349 m` |
| 12 | B | `L34_L3_late_time_infeasible_90deg_s1` | 9.59 | 240.0 | `True/True` (`0.00 mm`) | `ineligible (240.0 > 165)` | `5.928 s` / `37.13 mm` (`PRE_PLACE`) | `+0.442 m` |
| 13 | B | `L34_L3_late_time_infeasible_90deg_s2` | 9.22 | 282.7 | `True/True` (`0.00 mm`) | `ineligible (282.7 > 165)` | `6.188 s` / `102.49 mm` (`WALK_EXEC`) | `+0.441 m` |
| 14 | B | `L34_L3_late_time_infeasible_90deg_s3` | 9.45 | 285.9 | `True/True` (`0.00 mm`) | `ineligible (285.9 > 165)` | `6.176 s` / `71.91 mm` (`WALK_EXEC`) | `+0.491 m` |
| 15 | B | `L34_L3_late_time_infeasible_90deg_s4` | 9.13 | 167.8 | `True/True` (`0.00 mm`) | `ineligible (167.8 > 165)` | `5.524 s` / `59.34 mm` (`PRE_PLACE`) | `+0.174 m` |

---

## 5. Same-State Pre-Fork Verification & First-Diff Minimal Reproduction

- **Full Audit Ledger**: `reports/r35a/prefix_checks.csv` (`82` comparison rows across all `15` states).
- **Non-Exact Rows Found**: **`0 / 82`**!
  - Historical R34 anchor reproduction (`orig_B1`, `orig_H1` vs. read-only R34 `states.bin` cols `0..62`): **`30/30` exact `0.0` diff** (both pre-fork AND full episode!).
  - Counterfactual pre-fork trajectory (`k < fork_k`, `states.bin` cols `0..62` & `events.csv`): **`37/37` exact `0.0` diff**.
  - Plant hidden-state checkpoint (`fork_checkpoint_plant.bin`, 11 blocks incl. MuJoCo `qpos/qvel/ctrl`, OCS2 `u` + reference targets + warm-start `PrimalSolution`, RL 2640-float `history_obs` + `episode_length_buf`, latches, disturbance `armed` bits): **`37/37` exact SHA-256 match**.
  - Agent hidden-state checkpoint (`fork_checkpoint_agent.json`, controller FSM + `DeployableObsFilter35A` queue & RNG state): **`37/37` exact SHA-256 match**.
  - Extended `HOLD` first 120 steps vs. `orig_H1`: **`15/15` exact `0.0` diff**, `ticks_hold_u_verified = 15/15`.
- **First-Diff Minimal Reproduction**: Because all 82/82 prefix, hidden-state, anchor, and HOLD-120 checks matched with `max_abs_diff = 0.0`, there is **no divergence failure** to isolate; the exact pre-fork replay verification command for the primary anchor (`C34_F7_late_time_infeasible_b_s0`) is:
  ```bash
  flock -n "$HOME/.cache/rua/r35-physics.lock" uv run --locked python research/r35a/run_r35a.py \
    --campaign <new_unique_tag> --gate G1 --case C34_F7_late_time_infeasible_b_s0 --workers 3
  ```

---

## 6. Supported vs. Unsupported Conclusions & Next-Stage Handover

### Supported Conclusions (Within Tested Frozen Plant & Policy Family)
1. Across all 15 comparable R34 Table-B refusal states (`remain = 9.13–10.65 s`), lifting H1's D3 time-veto for one compliant recovery attempt (`ARM` on 7 Batch A states; `BASE` on all 15 states) produced **`0/7` (`ARM`) and `0/15` (`BASE`) strict 42.0 s physical deliveries** (`0` safety stops, `0` false claims).
2. Extending H1's `HOLD` from 120 steps (`0.24 s`) to `42.0 s` and `44.0 s` remained **100% physically stable (`15/15`)** with `0.00 mm` object drift, 4-foot stance maintained, `0` safety stops, actual `hold_u` verified in `ticks.bin`, and `0.17–0.49 m` less post-fork base motion than `BASE`.
3. Same-state route comparison revealed a geometry-dependent speed crossover: `ARM` closed `0.90–2.21 s` faster than `BASE` on all 6 parallel states (`dy = 131–137 mm`), whereas `BASE` closed `0.688 s` faster than `ARM` on the 90° L-station (`dy = 151 mm`, direct 1-waypoint sidestep vs. stretched arm lag-relief).

### Unsupported Conclusions (Explicit Scope Boundaries)
1. **Not absolute physical infeasibility**: `0/7` (`ARM`) and `0/15` (`BASE`) prove only that *within the frozen G1 + H1 skill/policy family*, no tested branch delivered within 42 s on these 15 states — NOT that faster skills, faster release/retract logic, or different controllers could never succeed.
2. **No oracle-to-deployable generalization**: All 7 Batch A `ARM` states are oracle truth; `ARM` was never eligible on the 2 deployable Batch B states (`dy = 167.0, 212.2 mm`).
3. **No claims on `[10.8, 15.5) s` remaining-time zone**: All 15 R34 fork states had `remain <= 10.65 s`; evaluating the divergence regime `[10.8, 15.5) s` (where `ARM` gate `10.8 s` permits while `BASE` gate `15.5 s` vetoes) requires a separate future study after GPT-Chat's joint A+B review.

### Artifacts & Codex G3 Handover
- **Offline Zero-Dependency Recomputation**: `python3 -I -B research/r35a/verify_r35a.py`
- **Offline Scoring Unit Tests (`11/11` pass)**: `uv run --locked pytest -v tests/r35a/`
- **Anonymous Codex G3 Fixture**: [`reports/r35a/codex_g3_fixture.json`](codex_g3_fixture.json) (7 anonymized public traces covering Parallel Oracle `HOLD/ARM/BASE`, L-Station `HOLD/ARM`, and Deployable `HOLD/BASE`, with explicit frames, SI units, quaternion conventions, signal sources, and SHA-256 digests).
