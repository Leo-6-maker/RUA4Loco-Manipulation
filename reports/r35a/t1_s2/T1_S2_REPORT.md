# SYS0-R35-A2 T1-S2 Natural-Budget Prefix Screening Report

**Status**: **PREFIX SCREENING STOPPED — ZERO COUNTERFACTUAL BRANCHES EXECUTED (AWAITING GPT-CHAT AUDIT)**  
**Campaign Tag**: `v1_20261226` · **Executed**: `16/16` · **Reruns**: **`0`** · **Counterfactual Branches**: **`0`**  
**Stop Reason**: `completed_all_16_cells` · **Safety Stops**: `0`  
**Official Matrix SHA-256**: `c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef` · **Frozen Binary SHA-256**: `c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a`  
**Selected Distinct-Block Candidates (Future Review Only)**:
- **`T1_in`** (`3001..3120`, max 2 distinct blocks): `['T1S2_03', 'T1S2_05']` (all qualified: `14`)
- **`T1_out`** (`3001..3120`, max 2 distinct blocks): `[] (EMPTY)` (all qualified: `0`)
- **Separate `< 10.8 s` (`fork_tick >= 3121`) In-Domain Natural Refusal Watchlist** (NEVER merged into T1!): `[] (EMPTY)`

---

## 1. Four-Block Summary (Not 16 Independent Seeds)

| Block | `(phase, shift, q)` | Executed | `T1_in` Qualified | `T1_out` Qualified | `<10.8s` In-Domain Watchlist | Pre-`release_b` Pair Prefix |
|---:|---|---:|---:|---:|---:|---|
| `1` | `(0, -24, q=0)` | `4/4` | `2` | `0` | `0` | `2/2 exact` |
| `2` | `(1, +28, q=1)` | `4/4` | `4` | `0` | `0` | `2/2 exact` |
| `3` | `(2, +24, q=2)` | `4/4` | `4` | `0` | `0` | `2/2 exact` |
| `4` | `(3, -28, q=3)` | `4/4` | `4` | `0` | `0` | `2/2 exact` |

---

## 2. All 16 Fixed Cells in Rank Order

| Rank | ID | Block | `y_B` | `Jy` (nom/eff) | `fork_tick` | `t_rem` | `dx` / `dy` (mm) | Domain | Natural H1 | Disposition |
|---:|---|---:|---:|---|---:|---:|---|---|---|---|
| `1` | `T1S2_01` | `1` | `1.12` | `-0.150 / -0.150` | `2990` | `12.10` | `418.2 / -89.0` | `in_domain` | `permit_ARM` | `outside_t1_early` |
| `2` | `T1S2_02` | `1` | `1.12` | `-0.186 / -0.186` | `2990` | `12.10` | `415.1 / -48.3` | `in_domain` | `permit_ARM` | `outside_t1_early` |
| `3` | `T1S2_03` | `1` | `1.18` | `-0.186 / -0.186` | `3028` | `11.72` | `413.4 / -40.5` | `in_domain` | `permit_ARM` | `T1_in` |
| `4` | `T1S2_04` | `1` | `1.18` | `-0.150 / -0.150` | `3028` | `11.72` | `415.7 / -82.6` | `in_domain` | `permit_ARM` | `T1_in` |
| `5` | `T1S2_05` | `2` | `1.12` | `-0.186 / -0.186` | `3022` | `11.78` | `415.2 / -50.5` | `in_domain` | `permit_ARM` | `T1_in` |
| `6` | `T1S2_06` | `2` | `1.18` | `-0.150 / -0.150` | `3069` | `11.31` | `408.1 / -30.6` | `in_domain` | `permit_ARM` | `T1_in` |
| `7` | `T1S2_07` | `2` | `1.12` | `-0.150 / -0.150` | `3022` | `11.78` | `412.7 / -34.4` | `in_domain` | `permit_ARM` | `T1_in` |
| `8` | `T1S2_08` | `2` | `1.18` | `-0.186 / -0.186` | `3068` | `11.32` | `406.3 / -35.2` | `in_domain` | `permit_ARM` | `T1_in` |
| `9` | `T1S2_09` | `3` | `1.18` | `-0.150 / -0.150` | `3084` | `11.16` | `399.5 / -81.0` | `in_domain` | `permit_ARM` | `T1_in` |
| `10` | `T1S2_10` | `3` | `1.18` | `-0.186 / -0.186` | `3084` | `11.16` | `401.7 / -49.7` | `in_domain` | `permit_ARM` | `T1_in` |
| `11` | `T1S2_11` | `3` | `1.12` | `-0.186 / -0.186` | `3055` | `11.45` | `396.1 / -34.3` | `in_domain` | `permit_ARM` | `T1_in` |
| `12` | `T1S2_12` | `3` | `1.12` | `-0.150 / -0.150` | `3055` | `11.45` | `395.9 / -117.2` | `in_domain` | `permit_ARM` | `T1_in` |
| `13` | `T1S2_13` | `4` | `1.18` | `-0.186 / -0.186` | `3060` | `11.40` | `413.0 / -40.1` | `in_domain` | `permit_ARM` | `T1_in` |
| `14` | `T1S2_14` | `4` | `1.12` | `-0.150 / -0.150` | `3017` | `11.83` | `416.5 / -88.2` | `in_domain` | `permit_ARM` | `T1_in` |
| `15` | `T1S2_15` | `4` | `1.18` | `-0.150 / -0.150` | `3060` | `11.40` | `415.1 / -82.0` | `in_domain` | `permit_ARM` | `T1_in` |
| `16` | `T1S2_16` | `4` | `1.12` | `-0.186 / -0.186` | `3017` | `11.83` | `420.5 / -55.9` | `in_domain` | `permit_ARM` | `T1_in` |

---

## 3. Protocol Compliance & Audit Artifacts

- **Machine-Readable Ledgers**: [`t1_s2_prefix_screen.csv`](t1_s2_prefix_screen.csv), [`t1_s2_disturbance_telemetry.csv`](t1_s2_disturbance_telemetry.csv), [`t1_s2_pair_prefix_audit.csv`](t1_s2_pair_prefix_audit.csv), [`t1_s2_below10_8_watchlist.csv`](t1_s2_below10_8_watchlist.csv), [`t1_s2_candidates_selected.json`](t1_s2_candidates_selected.json), [`t1_s2_manifest.json`](t1_s2_manifest.json).
- **Pre-`release_b` Same-Distance Pair Prefix Checks**: `8/8` exact across `states.bin` 0..62, `ticks.bin` non-wall, `events.csv` non-wall, exact `used_ids` SET, and full per-tick `agent_stream.csv` visible obs + proposals.
- **First Failure / Stop Detail**: `none`.
