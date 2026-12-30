# R41-A Protocol: Handoff vs Time-Budget Decomposition & Confirmatory Comparison

- **Main review snapshot (`M`)**: `1de93ea9a5d56d63f2a821f0389ea2b9d232efbe`
- **Application parent (`H`)**: `e038d25bbe85c941774b815d5f92ee5de6204d91` (`research/r40-agy`)
- **Active branch**: `research/r41a-agy` (writes restricted strictly to `research/r41a/`, `tests/r41a/`, `reports/r41a/`)
- **User launch authorization UTC**: `2026-12-30T04:25:48Z` (`2026-12-30T13:25:48+09:00`)
- **Locked allocation matrix**: `research/r41a/blocks.csv` (verbatim byte copy of `M:docs/plans/r41a/blocks.csv`, UTF-8 LF, `SHA-256: d253f151f85333140d351b4ef6eb2064f560e76604a1c757f171eb250e945eec`)
- **Frozen native testbed**: `tail.PLANT` (`SHA-256: 56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`, identical to R38–R40; all 11 original controller assets verified before every run)

---

## 1. Core Scientific Question

When both control and candidate share identical first-pick windup protection (`WG`), identical frozen skills (`G1`), identical pre-write arbitration (`R1`), identical noisy perception (`VisionStream`), identical bounded stance handling (`S30 + R41A_BOUNDED30`), and identical native MuJoCo protections, does adding the higher-level Execution Harness handoff, verification, docking, and recovery-budget rules (`V` vs `B`) increase strict 42-second independent safe delivery (`at42`)—and where does the saved time actually go (regrasp, settling, or measured retreat)?

---

## 2. Exact Shared Stance Fix (`R41A_BOUNDED30`)

First `PRE_GRASP` keeps original R39 `S30` unchanged. For any subsequent non-initial arm/grip/release proposal blocked by `not standing(row)`:
1. Clock starts at `t0` = physical tick of the first blocked proposal; the stale candidate packet is discarded (never cached or resent).
2. At any tick `t <= t0 + 30` (including exact boundary `t == t0 + 30`), if `eligible(row)` and `standing(row)` recover, the policy recomputes once from fresh current feedback and records `(phase, phase_enter_tick, sub_iters)` so repeated flickering cannot reset `t0`.
3. At `t == t0 + 30` if still not standing, OR at any `t > t0 + 30` (including skipped ticks jumping over `t0 + 30`, even if standing now), refusal is permanently locked (`ABORTED`, `r41a_stance_expired`), emitting `OP_RELEASE` only when `eligible(row)` and `standing(row)` hold.
4. Native protection, revocation, or 4200-tick deadline always take precedence over stance wait.

---

## 3. Composable Arms & Exact Switch Table

All arms share `allow_rec=True`, `WG=True`, `S30`, `R41A_BOUNDED30`, `C2`, `R1`, `G1`, `H1`, and frozen `System0`.

| Stage | Arm | `effective_arm` | `WG` | `MV` | `CD` | `EO+Skip` | `PD` | `W` (Waypoint) | `T` (Time Budget) | Role |
|---|---|---|---|---|---|---|---|---|---|---|
| A (8) | `V_A`, `V_B` | `W1T1` | 1 | 1 | 1 | 1 | 1 | 1 | 1 | Identical effective policy; measures pure async variance |
| F (64) | `W0T0` | `W0T0` | 1 | 1 | 1 | 1 | 1 | 0 | 0 | 2×2 baseline (retains `PD=1`; NOT old `H40`) |
| F (64) | `W1T0` | `W1T0` | 1 | 1 | 1 | 1 | 1 | 1 | 0 | Waypoint handoff ONLY (`z>=595`, `xy<=22/18 mm`), `H` `use_wh=False` times |
| F (64) | `W0T1` | `W0T1` | 1 | 1 | 1 | 1 | 1 | 0 | 1 | `H` `use_wh=True` time thresholds ONLY (EO, CD, `WH_ARM_ADMIT`; uncoupled BASE stays `15.5/13.0 s`) |
| F (64) | `W1T1` | `W1T1` | 1 | 1 | 1 | 1 | 1 | 1 | 1 | Both `W` and `T` enabled (identical to `V`) |
| C (128) | `B` | `WG_ONLY` | 1 | 0 | 0 | 0 | 0 | 0 | 0 | Strong protected serial control (`WG_ONLY + R41A_BOUNDED30`) |
| C (128) | `V` | `W1T1` | 1 | 1 | 1 | 1 | 1 | 1 | 1 | Frozen candidate (`H40_V2 + R41A_BOUNDED30`) — SOLE primary comparison |
| Q (16) | `Q` vs `V` | TBD post-C | 1 | 1 | 1 | 1 | 1 | 1 | 1 | Optional single-variable hypothesis frozen & CI-verified after C seals |

---

## 4. Information Boundary & Simulation Proxy Disclosure

- Policy observes ONLY deployable `FEED` rows (`row[8:17]`, `row[24:26]`, `row[30:38]`, `row[41:46]`) plus confirmed command history. Zero ground-truth support, geom IDs, future vision, scripts, seeds, or offline scores enter the policy.
- Known static station geometry (`TABLE_A_BOX`, `TABLE_B_BOX`) is fixed across all arms. `FEED[44]` is the MuJoCo pad-to-cube contact normal-force proxy (`plant34.cpp`), read identically by `VisionStream` and `PD`; real-hardware tactile transfer is not claimed from this simulation study.

---

## 5. Hard-Stop, Endpoints, and Fixed Confirmatory Analysis

- **Hard-Stop Rule**: Normal refusals, native proposal rejections, timeouts, non-public internal misclassifications, zero-opportunity blocks, and async A/A variance score normally and continue. **Any native safety protection (`safety_stop=1`) OR any integrity fault** (unauthorized write, post-stop write, truth leak, `false_public=1`, frozen asset/lock drift, duplicate pending send, technical crash, scoring conflict, or archive error) **immediately terminates the episode, writes `STOP.json`, and halts all new physical starts** for the remainder of R41-A without clearing STOP.
- **Primary Endpoint (`C`, 64 pairs)**: Blind R37 `ENDPOINTS.md` `at42` difference `V - B`. Two-sided exact McNemar test ($\alpha = 0.05$) and stratified paired bootstrap 95% CI (`template x delay`, 20,000 resamples, seed `410041`). Secondary endpoints: `delivered_exit42`, `credible_claim`, `full_acceptance`, `internal_false_done`, `false_public`, `safety_stop`, full paired time cost (`done_tick/100` if `at42=1 & credible_claim=1 & legal DONE` else `42.0 s`, comparing `B - V`), conditional both-credible speedup, and physical milestones (`first_settled_ms`, `last_detach_ms`, `last_settled_ms`, `measured_exit_ms`, `credible_claim_ms`, `caller_ack_ms`).
- **Strict Separation**: Prior 130 R40 cells are NEVER pooled into R41-A; A and F are NEVER used to retune C; Q (if run) is strictly DEV and never backfills C.
