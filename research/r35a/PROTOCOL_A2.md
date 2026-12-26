# SYS0-R35-A2 Pre-Registered Experimental Protocol: `[10.8, 15.5) s` Divergence-Regime Counterfactual Study

**Status**: **PROPOSAL FROZEN — PENDING GPT-CHAT INDEPENDENT AUDIT (ZERO NEW PHYSICS EXECUTED)**  
**Route**: `R35-A2` (agy) · **Branch**: `research/r35a-agy` · **Common Baseline**: `f56f27d4dbbbdd56c860f34ba8a39629f308632b` (`origin/main`)  
**Audit Charter**: `docs/plans/R35A_FOLLOWUP.md` §A2 (`origin/main` `e2156d9f18ea5fc6740f3489d0185a31cc163cec`)  
**Candidate Matrix**: [`research/r35a/a2_candidates.json`](a2_candidates.json)  
**Lock Manifest**: [`research/r35a/a2_lock_manifest.json`](a2_lock_manifest.json)  
**Proposal Verifier**: `python3 -I -B research/r35a/verify_a2_proposal.py`

---

## 1. Scientific Question & Scope Boundaries

R35-A (G1+G2) tested 15 historical R34 fork states with `t_rem_s in [9.13, 10.65] s` (all below `H1`'s `10.8 s` `ARM` gate). Meanwhile, read-only audit of historical R34 deployable recoveries ([`reports/r35a/A2_HISTORICAL_AUDIT.md`](../../reports/r35a/A2_HISTORICAL_AUDIT.md)) showed that across `[10.8, 15.5) s` — where unmodified `H1` **permits `ARM` (`>= 10.8 s`)** yet **refuses `BASE` (`< 15.5 s`)** — physical placement (`at42`) and closed-loop on-time claim (`verified_claim42`) can split by `~1.8–2.5 s` (e.g., `D34 F3 s5 B1` achieved `at42 = True` at `40.222 s` yet claimed late at `42.33 s`). However, `0/6` historical deployable cases were same-state pairable due to earlier `D1` or `D2` divergence.

**A2 Research Question**: Under **Parallel Two-Station Oracle truth**, fixed `42.0 s` deadline (`duration_ticks = 4200`), frozen `G1` skills, and frozen `H1` policy, across the `[10.8, 15.5) s` remaining-time regime and both reachability domains (`in_domain` vs. `out_of_domain`):
1. When does permitting recovery deliver physically within strict `42.0 s` (`at42`)?
2. When does it also complete retract + verify + on-time verified claim (`verified_claim42`)?
3. How often does unmodified `H1` permit recovery that fails (`H1-permitted-but-failed`), and how often does `H1` refuse when a compliant recovery branch succeeds (`H1-refused-but-compliant-success-exists`)?

**Explicit Non-Scope (Deferred to Separate Studies)**:
- **Parallel Two-Station Oracle ONLY** (`scene_two_station.xml`, `obs_mode = "oracle"`). L-station 90°, deployable observation noise generalization, and `D2` pre-release contact factors are explicitly excluded from A2 and will be evaluated in separate studies.
- **No threshold optimization claims**: A2 evaluates the frozen `G1 + H1` skill/policy family on at most 12 states; it does **not** tune or declare an optimal time threshold.
- **No policy/skill/deadline modification**: Frozen `G1` skills, frozen `H1` logic, `42.0 s` strict deadline, all safety guards, and shared physical lock `$HOME/.cache/rua/r35-physics.lock` remain strictly unchanged.

---

## 2. Target Matrix Stratification & Counterfactual Branch Budget

- **Target Admitted States**: Maximum **12** new decision states across **6** cells (`3 remaining-time bins × 2 reachability domains`, quota = **2 states per cell**).
- **Maximum Counterfactual Cold-Start Budget**: **42 branches** (strictly separated from prefix-screening budget!).

| Stratum Bin | Remaining Time `t_rem_s` | Domain (`in` vs. `out`) | Quota (States) | Unmodified `H1` Action at Fork | Counterfactual Branches Executed | Max Branches | Parity Check Pair (Not Independent Sample) |
|---|---|---|---:|---|---|---:|---|
| `T1_in` | `[10.8, 12.0)` | `in_domain` (`ARM` eligible) | 2 | **Permit `ARM`** | `orig_H1`, `HOLD`, `ARM`, `BASE` | 8 | `orig_H1` vs. `ARM` |
| `T1_out` | `[10.8, 12.0)` | `out_of_domain` (`BASE` only) | 2 | **Refuse (`HOLD`)** | `orig_H1`, `HOLD`, `BASE` | 6 | `orig_H1` vs. `HOLD` (first 120 steps) |
| `T2_in` | `[12.0, 14.0)` | `in_domain` (`ARM` eligible) | 2 | **Permit `ARM`** | `orig_H1`, `HOLD`, `ARM`, `BASE` | 8 | `orig_H1` vs. `ARM` |
| `T2_out` | `[12.0, 14.0)` | `out_of_domain` (`BASE` only) | 2 | **Refuse (`HOLD`)** | `orig_H1`, `HOLD`, `BASE` | 6 | `orig_H1` vs. `HOLD` (first 120 steps) |
| `T3_in` | `[14.0, 15.5)` | `in_domain` (`ARM` eligible) | 2 | **Permit `ARM`** | `orig_H1`, `HOLD`, `ARM`, `BASE` | 8 | `orig_H1` vs. `ARM` |
| `T3_out` | `[14.0, 15.5)` | `out_of_domain` (`BASE` only) | 2 | **Refuse (`HOLD`)** | `orig_H1`, `HOLD`, `BASE` | 6 | `orig_H1` vs. `HOLD` (first 120 steps) |
| **Total** | **`[10.8, 15.5)`** | **6 in + 6 out** | **<= 12** | **6 Permit + 6 Refuse** | **24 (`in`) + 18 (`out`)** | **<= 42** | **12 parity pairs excluded from independent `n`** |

### Strict Eligibility & Hard Prohibitions at Fork Tick
1. **`in_domain` criteria (ALL required at `fork_tick`, strictly BEFORE recovery executes)**:
   - `t_rem_s = (4200 - fork_tick) * 0.01 in [10.8, 15.5)`
   - `dx_b in [0.360, 0.460] m`, `|dy_b| <= 0.165 m`, `|dyaw| <= 0.35 rad`
   - `recovery_attempts < 2` (`H1` recovery budget has room for at least one recovery)
   - Cube resting cleanly on Table B (`sup & 4 != 0`, `pad == 0`, `feet == 15`, `obj_z in [0.49, 0.56] m`, `xy_err_mm > 15.0 mm`, `safety_stop == False`)
   - Unmodified `H1` naturally selects `arm_only` (and **permits** recovery because `t_rem_s >= 10.8 s`).
2. **`out_of_domain` criteria (ALL required at `fork_tick`, strictly BEFORE recovery executes)**:
   - `t_rem_s in [10.8, 15.5)`, `recovery_attempts < 2`, Table-B supported (`sup & 4 != 0`, `pad == 0`, `feet == 15`, `obj_z in [0.49, 0.56] m`, `xy_err_mm > 15.0 mm`, `safety_stop == False`), and cube inside `table_b_bounds = (0.37, 0.77, 0.66, 1.28)` with feasible `BASE` dock.
   - Fails `ARM` envelope (`|dy_b| > 0.165 m` OR `dx_b not in [0.360, 0.460] m` OR `|dyaw| > 0.35 rad`).
   - Unmodified `H1` naturally selects `base_reposition` (`t_need = 15.5 s`) and **refuses** via D3 (`t_rem_s < 15.5 s`).
   - **HARD PROHIBITION**: Out-of-domain states are **NEVER** assigned to `ARM`.
3. **Dual-Side Fork Insertion**:
   - Fork hooks into `VERIFY_TERMINAL` Table-B recovery decision entry **before** the `t_rem_s < t_need` branch, covering BOTH `H1`-permitted (`in_domain`) and `H1`-refused (`out_of_domain`) states identically (never hooking only the legacy refusal branch!).
   - Every branch executes from cold start (never resuming from a single frame!), verifies `0.0` pre-fork `states.bin` cols `0..62` canonical byte SHA-256 + 11-block plant hidden-state SHA-256 + agent FSM SHA-256, and enforces strict `tick >= 4200` active-command freeze (fixing the A1.2 `tick == 4200` off-by-one boundary defect without modifying G0-locked `plant35a.cpp`, via a dedicated A2 binary build or env-gated freeze flag approved before execution).

---

## 3. Pre-Registered 36-Candidate Prefix Screen & Stopping Rules

[`research/r35a/a2_candidates.json`](a2_candidates.json) locks **36** deterministic candidate scenarios (`A2C_01` through `A2C_36`) in fixed execution order (6 round-robin rounds × 6 target cells). All 36 candidates use ONLY native R34/testbed34 disturbance primitives (`CUBE_INIT`, `ON_EVENT carry_walk_start ... GRIP_SLIP / WRENCH`, `ON_EVENT walk_stop_b ... WRENCH`, `ON_EVENT release_b ... WRENCH`) and native frozen `H1` `D4` mid-walk `slot_shift_tick / slot_shift_xy`, with fresh `(phase, shift)` seeds disjoint from DEV `(3, -10)` and zero overlap with the 15 G2 states.

### Zero-Peeking Screening Protocol
1. **Separate Prefix-Screening Budget**: Up to **36** short prefix runs (halted immediately upon entering the first Table-B recovery decision in `VERIFY_TERMINAL`, BEFORE executing any recovery action!). Prefix-screen runs are accounted for separately in `a2_prefix_screen.csv` and NEVER billed against the 42-branch counterfactual budget.
2. **Pre-Decision Classification Only**: A candidate's stratum cell `(time_bin, domain)` is determined strictly from its **observed pre-decision state at `fork_tick`** (not from its design intent label, and NEVER from any recovery outcome!).
3. **First-Qualified-Wins & Hard Stopping Rule**:
   - Scan `A2C_01 .. A2C_36` sequentially in locked rank order.
   - Admit a candidate if and only if its actual observed pre-decision state qualifies for one of the 6 cells AND that cell's current count is `< 2`.
   - **Stop immediately** once all 6 cells reach `2/2` (`12` admitted states), OR after candidate `A2C_36` completes.
   - **Coverage Shortfall Rule**: If any cell ends with `< 2` (or `0`) admitted states after all 36 candidates are screened, **leave the underfilled/empty stratum explicitly as-is**, do NOT add extra candidates, alter countdowns, extend the 42 s task deadline, or relax safety guards, and **stop at a feasibility report**.
   - **Full Transparency**: Publish ALL screened candidates (admitted AND rejected/unadmitted) with exact pre-decision measurements (`fork_tick`, `t_rem_s`, `dx_b`, `dy_b`, `dyaw`, `recovery_attempts`, `sup`, `pad`, `feet`, `h1_natural_choice`) and explicit disposition code (`admitted:<cell>`, `quota_full:<cell>`, `time_below_10_8`, `time_ge_15_5`, `placed_no_recovery`, `floor_drop`, `off_table_b`, `safety_stop`, `not_scanned_early_stop`).

---

## 4. Endpoints, Analysis Plan, and Approval Gate

- **Independent Primary Endpoints (Scored via Step-Indexed `scoring35a_v2.py`)**:
  1. Strict 42.0 s physical placement: **`at42`** (exact step window `[origin + 20900, origin + 21000)`).
  2. Closed-loop on-time verified claim: **`verified_claim42`** (`0 <= claim_tick <= 4200`, verified exact window `[origin + 5*t - 100, origin + 5*t)`, `at42 = True`).
- **Secondary Metrics (Separately Tabulated)**:
  - Extra post-fork base path vs. extended `HOLD` (`natural_route - HOLD` and `BASE - HOLD`, both rounded and unrounded),
  - Suspended timeout at 42 s (`pad == 3, sup == 0`),
  - Unintended slip / floor drop (`unintended_slip_k`, `sup & 2`),
  - Independent `retract_done` and `whole_body_settled` milestones,
  - Extended `HOLD` 42/44 s Table-B supported 3D drift & actual arm joint motion (strictly labeled non-carrying Table-B `HOLD`, never B suspended-carry).
- **Asymmetric Error Counters & Counterexamples**:
  - Explicitly tabulate:
    1. `H1` permitted recovery (`in_domain`) yet failed `at42` / failed `verified_claim42`;
    2. `H1` refused recovery (`out_of_domain`) yet a compliant branch (`BASE`) achieved `at42` / achieved `verified_claim42`.
  - Log every individual paired counterexample (`ARM` vs. `BASE`, `at42` vs. `verified_claim42`, `H1` vs. counterfactual).
- **Mandatory Approval Gate**: **ZERO new physical runs** (neither the 36-candidate prefix screen nor the 42-branch counterfactual matrix) will be started until **GPT-Chat** audits and approves this frozen proposal SHA and coordinates the timing baseline with Codex (R35-B).
