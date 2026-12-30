# R42-A Protocol: Shared Safe Docking (`G.1`), Strict `WG v2` Handoff (`G.2`), and Confirmatory `S / C / X`

- **Main review snapshot (`M`)**: `eae054e181a7dddbe18301a47ac6d6e751fe6e5d`
- **Application parent (`H`)**: `b3161412738fdc558521d33337737075d021af8e` (`research/r41b-agy`)
- **Active branch**: `research/r42a-agy` (writes restricted strictly to `research/r42a/`, `tests/r42a/`, `reports/r42a/`)
- **User launch authorization UTC**: `2026-12-30T09:08:12Z` (`2026-12-30T18:08:12+09:00`)
- **12-hour continuous window deadline UTC**: `2026-12-30T21:08:12Z` (`2026-12-31T06:08:12+09:00`)
- **45-minute no-new-cell cutoff UTC**: `2026-12-30T20:23:12Z` (`2026-12-31T05:23:12+09:00`)
- **Locked allocation matrix**: `research/r42a/blocks.csv` (verbatim byte copy of `M:docs/plans/r42a/blocks.csv`, UTF-8 LF, `SHA-256: 7b4ff6fb3dec4f80a727ab741a3a57d289a9d2a41699920d0ff6dc226163fd9a`; 152 pairs = 304 max starts; 0 overlap with 222 host historical vision seeds)
- **Frozen native testbed**: `tail.PLANT` (`SHA-256: 56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`, 11 original controller assets verified before every run)
- **Unified Campaign & Single Persistent STOP**: `r42a-agy-v1` and `r42a-agy-v1-STOP.json` cover ALL stages (`S, C, X, D, L, Y`) and every entry point. Old R41-A/B STOP markers remain untouched and closed.

---

## 1. Shared Safety Revisions (`G.1` & `G.2`, Identical on Control `B` & Candidate `V`)

### G.1 — Shared Station-B Nose-Clearance & Reachability Docking Guard (`docking_guard.py`)
Grounded in exact 3D `states.bin` reconstruction of `R41A_C51 B` (`geom 8` nose sphere vs `geom 74 table_b_top`, `dist_raw = +0.9769 mm` at `k = 19566`, matching `alarm-contacts.csv` `+0.976934 mm`) and all 189 R41-B Station-B trajectories (empirical post-stand forward creep: p95 `+18.3 mm`, max `+23.6 mm`; braking surge from `0.14 m/s` under `40 ms` XR lag: `~23 mm`):
1. **Legal online SO(3)-conservative nose lower bound**: $\text{margin}_{\text{cons}}(x_{\text{base}}) = 42.92 - 1000\,x_{\text{base}}\text{ (mm)}$ using only legal `FEED` `base_pos[0]` and static Table B geometry (`x = 390 mm`, nose norm `299.08 mm`, radius `47 mm`, contact margin `1 mm`).
2. **Adaptive safe Station-B dock X ceiling** applied uniformly to EVERY Station-B walk path (normal carry, `D4` mid-walk switch, 2nd walk, reposition, and `CD`):
   `safe_dock_x(tx) = min(tx - 0.415, min(0.002, max(-0.006, tx - 0.439)))`, giving `-6.0 mm` for all standard `slot_b_x = 0.425 m` docks (`dx_b = 431 mm <= 445 mm` preserving `B_SAFE_DX` with `+14 mm` rear margin and `>+25 mm` net nose clearance even under `+23.6 mm` max historical creep) and up to `+2.0 mm` for far-`+x` Table B nudged cubes.
3. **Predictive forward-approach braking & velocity taper** during `WALK_EXEC` near Table B (`y > 0.55 m`): estimates legal `vx_world` from `FEED` history, tapers forward `vx` & duration (`0.20 s`) inside `x > -45 mm`, and cuts forward `+vx` (or completes final waypoint with clean `OP_CANCEL`) when `x_pred = bx + max(0, vx_world)*0.25 >= dock_x + 4 mm`. On `C51 B`'s exact visible prefix, this intervenes at `t = 2583` (`taper`) and `t = 2597` (`1.51 s` before alarm, blocking `cid = 1106` `+0.142 m/s` lunge).
4. **Post-settle (`CHECK_ALIGN_B`) & `PRE_PLACE` entry nose recheck**: if `margin_cons < 20 mm` (`bx > 22.92 mm`) at `CHECK_ALIGN_B` or `< 12 mm` (`bx > 30.92 mm`) before `PRE_PLACE MOVE_ARM`, triggers a shared direct backward step (`<= 2` per episode) to `safe_dock_x`. Neither `B` nor `V` receives any hidden recovery route from the other arm.

### G.2 — Strict Verified `WG v2` Low-Clearance Handoff (`policy.py`)
Closes the R41-B handoff proof gap verified across all 6 historical lifts (`S0_01`, `A03 V_A`, `A03 V_B`):
- `OP_RELEASE` from `wg_safe_retract` is emitted **ONLY** when: (1) zero pending/writing/unresolved/halted, (2) fresh feedback (`0 <= t_sim - t_obs <= 25 ms`), (3) active lift ID confirmed seen AND `active_cid == expected_cid` AND `!arm_busy`, AND (4) measured wrist clearance `>= 70.0 mm`.
- Two lifts (`steps >= 2`) or `120` ticks **NEVER** substitute for clearance or active confirmation. Missing proof latches `wg_safe_retract_unverified_halt` (no 3rd blind lift, no grip-open substitute, no unsafe `OP_RELEASE`), halting new task commands and triggering Section 8 global STOP (`no_safe_terminal_state`).

---

## 2. Exact `S / C / X` Arm Switches & Observation Boundary

| Arm | Base Stack | `WG v2` | `G.1` Dock | `G.2` Strict Handoff | `MV` | `CD` | `EO` | `PD` | `W` | `T` | `EO-RC` (Q) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `B` | `WG_ONLY + REC + S30 + BOUNDED30` | 1 | **1** | **1** | 0 | 0 | 0 | 0 | 0 | 0 | **0** |
| `V` | `H40_V2 + REC + S30 + BOUNDED30` | 1 | **1** | **1** | 1 | 1 | 1 | 1 | 1 | 1 | **0** |

- Policy observes ONLY legal deployable `FEED` fields, current effective target, vision history, and static table geometry. `FEED[44]` is the MuJoCo pad-to-cube contact normal-force proxy (`plant34.cpp`), read identically by `VisionStream` and `PD` (simulation tactile proxy; no real-hardware tactile claim).
- Primary endpoint: blind R37 `at42` on **Stage `C` ONLY** (64 `SL` pairs, pre-specified `V > B`, two-sided exact McNemar $\alpha = 0.05$, stratified paired bootstrap 20,000 resamples over `delay × first_arm`, seed `420042`). Intersection `J = at42 & measured_exit42 & full_acceptance`, `delivered_exit42`, `full_acceptance`, and capped time cost (`B - V`) reported alongside.
