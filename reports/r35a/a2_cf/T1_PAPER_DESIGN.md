# R35-A2-T1 Paper-Only Follow-Up Design Proposal (ZERO Physical Runs Executed)

**Status**: **PAPER-ONLY DESIGN PROPOSAL — AWAITING GPT-CHAT INDEPENDENT AUDIT (ZERO PHYSICS EXECUTED)**  
**Motivation**: In A2-S (`910eb2bf`), `T1_in` (`[10.8, 12.0) s`, `fork_tick = 3001–3120`) and `T1_out` both ended `0/2`. The closest candidate was **`A2C_31`** (`carry_slip`, `fork_tick = 2959`, `t_rem = 12.41 s` — `42` ticks = `0.42 s` shy of `3001`), while `carry_slip` phase parity (`even` vs. `odd`) was confounded with release impulse strength (`low` vs. `high`). Without real paired `T1` states, `H1`'s `10.8 s` `ARM` gate cannot be evaluated.

---

## 1. Physical Timing Mechanism (No Artificial Waiting, No Threshold/Deadline Edits)

- **Anchor Baseline (`A2C_31`)**: `CUBE_INIT 0.435 0.000 0.522`, `ON_EVENT carry_walk_start 0 210 GRIP_SLIP 0.044`, `ON_EVENT carry_walk_start 210 35 WRENCH target_cube 0.0 -0.60 0.0 0 0 0`, Table-B slot `slot_b_xy = [0.425, 0.86]`, reaching first Table-B D3 decision at `fork_tick = 2959` (`t_rem = 12.41 s`, `recovery_attempts_before = 1`).
- **Natural Transport-Distance Lever**: Keep the front-end Station-A grasp, `carry_walk_start` slip/drop, Table-A recovery, frozen controller/skills, `4200`-tick deadline, and all safety guards **100% unchanged**. Vary ONLY the legitimate public Table-B target `slot_b_y` across the upper feasible portion of Table B (`table_b_bounds y in [0.66, 1.28]`) — specifically `slot_b_y in {1.06, 1.12, 1.18}` (`+0.20` to `+0.32 m` additional normal carry transit at `~0.24 m/s`, adding `~0.85–1.35 s` = `+85–135` ticks of genuine transport time, shifting expected `fork_tick` from `~2959` squarely into **`3030–3105`** = **`T1`**!).
- **Safe Release Impulse Direction**: Because `slot_b_y in {1.06, 1.12, 1.18}` sits closer to Table B's `+y` edge (`1.28 m`), apply Table-B `release_b` cube wrench strictly in the **`-y` (inward toward Table-B center)** direction so high-impulse nudges (`~0.19–0.21 N·s`) push the cube cleanly into `out_of_domain` (`dy_b in [-0.22, -0.17] m`) **without knocking the cube off Table B onto the floor** (eliminating the `5/14` `+y`-edge floor drops seen in A2-S!).

---

## 2. Phase-Parity × Release-Impulse Balanced Pre-Registration Matrix (16 Candidates, Fresh Disjoint Seeds)

Eliminating the A2-S confounding between `(phase % 2)` and release impulse, all 16 candidates cross **`2 phase parities (even: 0, 2; odd: 1, 3) × 2 impulse regimes (moderate -y for in_domain vs. stronger -y for out_of_domain) × 4 round-robin transport/seed replicates`** using fresh `(phase, shift)` seeds disjoint from DEV `(3, -10)`, G2, and all 36 A2-S candidates:

| Rank | Candidate ID | Design Target | `(phase, shift)` | Parity | `slot_b_xy` | `release_b` Wrench (`-y`, `dur=60`, `off=460`) | Nominal `Jy` (N·s) | Expected `fork_tick` |
|---:|---|---|---|---|---|---|---:|---|
| 1 | `T1C_01` | `T1_in` | `(0, -24)` | even | `[0.425, 1.06]` | `fy = -1.25 N` | `-0.150` | `3030–3080` |
| 2 | `T1C_02` | `T1_out` | `(0, -22)` | even | `[0.425, 1.06]` | `fy = -1.55 N` | `-0.186` | `3030–3080` |
| 3 | `T1C_03` | `T1_in` | `(1, -24)` | odd | `[0.425, 1.06]` | `fy = -1.25 N` | `-0.150` | `3030–3080` |
| 4 | `T1C_04` | `T1_out` | `(1, -22)` | odd | `[0.425, 1.06]` | `fy = -1.55 N` | `-0.186` | `3030–3080` |
| 5 | `T1C_05` | `T1_in` | `(2, -26)` | even | `[0.425, 1.12]` | `fy = -1.25 N` | `-0.150` | `3050–3100` |
| 6 | `T1C_06` | `T1_out` | `(2, -28)` | even | `[0.425, 1.12]` | `fy = -1.55 N` | `-0.186` | `3050–3100` |
| 7 | `T1C_07` | `T1_in` | `(3, -26)` | odd | `[0.425, 1.12]` | `fy = -1.25 N` | `-0.150` | `3050–3100` |
| 8 | `T1C_08` | `T1_out` | `(3, -28)` | odd | `[0.425, 1.12]` | `fy = -1.55 N` | `-0.186` | `3050–3100` |
| 9 | `T1C_09` | `T1_in` | `(0, 26)` | even | `[0.425, 1.12]` | `fy = -1.28 N` | `-0.154` | `3050–3100` |
| 10 | `T1C_10` | `T1_out` | `(0, 28)` | even | `[0.425, 1.12]` | `fy = -1.60 N` | `-0.192` | `3050–3100` |
| 11 | `T1C_11` | `T1_in` | `(1, 26)` | odd | `[0.425, 1.12]` | `fy = -1.28 N` | `-0.154` | `3050–3100` |
| 12 | `T1C_12` | `T1_out` | `(1, 28)` | odd | `[0.425, 1.12]` | `fy = -1.60 N` | `-0.192` | `3050–3100` |
| 13 | `T1C_13` | `T1_in` | `(2, 30)` | even | `[0.425, 1.18]` | `fy = -1.25 N` | `-0.150` | `3070–3118` |
| 14 | `T1C_14` | `T1_out` | `(2, 32)` | even | `[0.425, 1.18]` | `fy = -1.58 N` | `-0.190` | `3070–3118` |
| 15 | `T1C_15` | `T1_in` | `(3, 30)` | odd | `[0.425, 1.18]` | `fy = -1.25 N` | `-0.150` | `3070–3118` |
| 16 | `T1C_16` | `T1_out` | `(3, 32)` | odd | `[0.425, 1.18]` | `fy = -1.58 N` | `-0.190` | `3070–3118` |

---

## 3. Screening Quota, Counterfactual Budget & Stopping Rules (If Approved Separately)

- **Prefix Screen Cap**: Strictly sequential `T1C_01..T1C_16` (at most **16** pre-decision prefix runs, single cold start each, zero outcome peeking, stopping immediately once `T1_in = 2/2` AND `T1_out = 2/2`, or after `T1C_16`).
- **Target Admitted States**: Maximum **4** (`2 T1_in` + `2 T1_out`), covering **negative** body-frame `dy_b` (complementing A2-S's all-positive `dy_b`!).
- **Next-Stage Counterfactual Cap (Only After Separate Audit of T1 Screen)**: At most `2 × 4 + 2 × 3 = 14` cold-start cells (`10` unique state-actions + `4` parity pairs), using identical `scoring_a2_cf.py` (v4) and `run_a2_cf.py` (self-held lock, `R35A_CHECKPOINT_TICK = fork_tick`).
- **Hard Rule**: ZERO physical runs of `T1C_01..T1C_16` may start without explicit GPT-Chat approval of a separate T1 charter. No `10.8 s` calibration is claimed until real paired `T1` data are obtained.
