# SYS0-R32 Research Report · Execution Harness for Physical Loco-Manipulation on Frozen Go2-X5

- **Date**: 2026-12-25
- **Branch**: `research/sys0-r32-harness-science` (branched from sealed R31 commit `2bc203bbe0cd4c9bfd42a45688314642114b73f5`)
- **Worktree**: `/home/leon/projects/rua-sys0-r32-harness`
- **Hardware Scope**: Hardware-free MuJoCo 3.2.7 physics simulation ONLY. Frozen Go2-X5 low-level controller (`N1_s29_175632` RL policy + OCS2 DDP/MPC `task_floating.info` + `WbcBridgeCore` + `BENCH/go2_x5.xml`, 11 SHA256-verified files) remained 100% unmodified across every run.
- **Independent Verification**: Standalone Python stdlib-only verifier (`verify_r32_independent.py`) passed across **11 frozen files**, **20 installed ROS runs**, **23,190 bit-exact XR physics steps**, **486 Study III cold-start episodes**, **6,297,138 two-millisecond MuJoCo physics steps**, and **429 bit-exact pre-origin prefix pairs**.

---

## Executive Summary

Under a **100% frozen Go2-X5 low-level controller**, SYS0-R32 answered all three scientific questions from the R32 research charter across three distinct, strictly separated evidence tiers:

1. **Study I — Installed ROS 2 Reference Manager (`P × S`, 20 solo cold-start runs, unchanged `10.00 mm` ball guard)**:
   - **Root cause of R31 `0/10`**: We proved an exact algebraic conservation law under fixed orientation showing `step_1` cancels from `ref_2 - xyz_1`, making fixed-orientation 2-segment Stage-2 completion (`<= 0.50 mm`) infeasible inside the `10.00 mm` ball (`max_ball >= 10.43–10.91 mm`).
   - **Constructive resolution**: By discovering the frozen OCS2 controller's asymmetric lag-relief stiffness (`J_x = 0.425` when pulling `step_x < 0` vs. `0.178` when pushing `+X`) and combining tiny orientation-coupled headroom reservation (`dp=-0.020, dy=-0.008 rad`, max `1.19° <= 1.49°` `ros29.py` probe envelope) with a 2-substep reverse stroke and 250 ms filtered TCP feedback (`P3_joint_R`), end-to-end clean completion on the exact unmodified installed ROS manager rose from **`0/4`** (`P0_r31_arc`, `P1_fixed_ori_qp`, `P3_joint_K`, `P3_joint_T`) to **`3/4` (`75%`; `3/3 = 100%` of completed runs, `s2 = [0.304, 0.354, 0.281] mm <= 0.50 mm`, all admitted paths `<= 9.87 mm <= 10.00 mm`)**.
   - **Honest `S` result in undisturbed standing drift**: On `I3` where `K`, `T`, and `R` all executed 3 paths on the exact same `P3` planner, `K` missed by `1.411 mm` (standing drift), `T` (wait-time-only) eliminated ~0.90 mm of drift (`0.513 mm`), and `R` (filtered live state) closed the remaining `0.16 mm` residual (`0.354 mm` clean pass) — confirming R31's finding that wait-time captures most of undisturbed standing drift while live state still provides decisive final-margin closure.

2. **Study II — Direct vs Real Upstream XR-Harness Hosting (`X1..X6` on frozen Go2-X5 `testbed32`)**:
   - Connected pinned upstream `XR-Harness` (`6865484ca739228f814a6a1485e0d66db23846c5`, verified protobuf signatures) via `Worker → gRPC IPC → Gateway → RAP Runtime → Go2X5Endpoint → DispatchEntry → testbed32`.
   - **6/6 passed**:
     - `X1` (3D 2-stage handoff, 12,845 steps) and `X2` (silent hold, 10,345 steps): **`0.000000 mm` TCP difference** and **100% bit-exact physics/control state (columns `0..62`)** between Direct and real XR-Hosted.
     - Real loopback gRPC + Gateway + RAP round-trip latency (`n = 23` RPCs): **`P50 = 11.488 ms`, `P95 = 19.578 ms`, `Max = 38.572 ms`**.
     - `X3`: Confirmed upstream default `release_on_completion=True` invokes `_stop_backend("action ended")` mid-session (proving `release_on_completion=False` is mandatory for multi-stage sessions).
     - `X4`: Same-ID retry replayed with zero duplicate robot dispatch (`1 → 1`); mutated same-ID payload was rejected with **`ALREADY_EXISTS`**.
     - `X5`: Mid-flight `cancel` incremented `epoch`, rejected stale-epoch packet (`wrong_generation=1`), and redirected cleanly to `W_new` (`3.719 mm <= 4.0 mm`).
     - `X6`: `revoke_worker` cleared reservation, rejected stale worker with **`PERMISSION_DENIED`** (`2.258 ms`, zero dispatch), re-authorized fresh Worker 2 on the same live Go2-X5 geometry (`W2 = 3.155 mm`), and exited cleanly into `HOLD` (`0` post-HOLD submits, `feet == 15`, `selfcol == 0`).

3. **Study III — Frozen Go2-X5 Non-Degenerate Closed-Loop Execution Harness & Single-Factor Ablations (`N = 486` cold-start episodes)**:
   - **Fair nominal baseline**: ALL 9 arms share identical closed-loop nominal reaching and passed `S1_nominal` (`5/5` each) and `S2_nominal` (`4/4` each) **100%**.
   - **Suite 1 (3D Disturbed Handoff, `N = 270`, 25 recoverable + 5 unrecoverable)**:
     - `H_full`: **`21/25` (`84.0%`, `0` False Successes, `5/5` safe refusal, `0` erroneous handoffs)** vs. `K` `7/25` (`28.0%`, **+56.0 pp, `Holm p = 0.00049`**), `T`/`V`/`F` `5/25` (`20.0%`, **+64.0 pp, `Holm p = 0.00025`**; `F` had **`24` False Successes**).
     - Single-factor ablations: `H_no_replan` dropped `-60.0 pp` (`6/25`, `Holm p = 0.00030`); `H_no_cancel` dropped `-16.0 pp` (`0/5` on `S1_target_shift`); `H_no_verify` produced `7` False Successes & `0/5` safe refusal; `H_no_diag` dropped `2/5 → 0/5` on `S1_obs_stale`.
   - **Suite 2 (Real Physical Tabletop Pick-Lift-Transport-Place, `N = 216`, 20 recoverable + 4 unrecoverable)**:
     - `H_full`: **`20/20` (`100.0%`, `0` False Successes, `4/4` safe refusal, `0` safety stops)** vs. `T` `11/20` (`55.0%`, **+45.0 pp, `Holm p = 0.01953`**), `K`/`V`/`F` `9/20` (`45.0%`, **+55.0 pp, `Holm p = 0.00782`**; `F` had **`12` False Successes**).
     - Single-factor ablations: `H_no_verify`, `H_no_diag`, and `H_no_replan` EACH dropped **`-35.0 pp`** (`13/20`, `McNemar p = 0.0156`), with `H_no_verify` generating `7` False Successes and `H_no_replan` incurring `3` physical self-collision safety stops (`0` on `H_full`).
     - Physical safety bonus: On `S2_obj_offset`, non-replanning baselines suffered **`12` physical self-collision safety stops** (`F=3, H_no_replan=3, V=2, K=2, T=2`) vs. **`0`** for `H_full`.
   - **Execution Harness Decision Overhead**: `140–179 µs` (`0.15 ms` per active decision, `< 0.2%` of the 100 Hz tick).

---

## Failure, Counterexample & Boundary-Condition Analysis (Full Denominator Transparency)

1. **Study I startup race (`I2_P3_joint_R`, 1/20)**: Failed before `n=0` with `ValueError: incomplete second` during real-time `ros29.py` reset. Retained honestly in the `3/4` denominator.
2. **Frozen quadruped RL stability envelope (`c1_stale_3`, 9/486)**: Diagonal `38.4 N` base push (`+24 N X, +30 N Y`) triggered `SAFETY_STOP:lost_foot_support` identically across all 9 arms before recovery — proving an upper-level harness cannot expand the frozen low-level RL policy's physical tip-over boundary.
3. **Cold-init OCS2 overdue solve (`3/486`)**: Three pre-origin cold-init `SAFETY_STOP:overdue_solve` events (`c1_shift_2/H_full`, `c1_push_*/K`, `c2_slip_*/K`) under 3-worker CPU load. Retained in full denominators (`H_full` is `4/5` rather than `5/5` on `S1_target_shift` solely due to this pre-origin stop).
4. **Hard-deadline vs. freshness trade-off (`c1_stale_2` and `c1_stale_4`, 2/25 on `H_full`)**: When observation staleness cleared only `1.1 s` before the hard `t_handoff` deadline, `H_full` had time for only 1 recovery spline (`s1_peak = 5.92 mm, 15.59 mm > 4.00 mm`) and degraded safely to verified abort (`0` False Success, `0` erroneous handoff), whereas `H_no_verify` claimed `2` False Successes.
5. **When simple closed-loop skills already suffice (`S2_base_push`, `4/4` across ALL 9 arms)**: Under moderate `31–35 N` lateral base pushes during tabletop approach/transport, standard closed-loop waypoint stepping + the frozen RL balance controller already absorbed the perturbation without needing recovery cycles.
6. **When active cancellation does not change binary pass rate (`S2 H_no_cancel`, `20/20` vs `20/20`)**: When deadlines have slack (Suite 2), waiting for a spline to finish before recovering still completes `20/20` (costing only `+9.2 mm` mean EE travel and `+0.18 s` mean sim time). Under tight deadlines (Suite 1 `S1_target_shift`), active cancellation is decisive (`4/5` vs `0/5`).
7. **Timing-delay interaction (`S2_post_release_nudge`, `T = 3/4`)**: Because `T`'s unconditional timed reopen/reclose delayed release by ~0.8 s, `T` happened to still be grasping the cube during the fixed-time post-release nudge on 3/4 seeds — a real experimental timing artifact documented rather than hidden.
8. **Scope limits**: Hardware-free MuJoCo 3.2.7 simulation only; no native I14 admission claim and no real-hardware sim-to-real claim.

---

## Artifacts & Verification Pointers

- Interactive Report & Reviewer: `Report.html`, `Review.html`
- Vector Figures: `figures/fig0_study1_installed_ros.svg`, `fig1_main_comparison.svg`, `fig2_paired_effects.svg`, `fig3_family_heatmap.svg`, `fig4_witness_traces.svg`, `fig5_study2_xr_hosting.svg`
- 3D MuJoCo EGL Filmstrips: `figures/filmstrip_c2_slip_1_H_full.png`, `figures/filmstrip_c2_slip_1_K.png`
- Data & Checksums: `Ledger.csv`, `results.json`, `installed_results.json`, `xr_results.json`, `matrix32.json`, `frozen_sha.json`, `SHA256SUMS`
- Audit & Protocol Docs: `PROJECT_AUDIT.md`, `XR_INTEGRATION.md`, `PROTOCOL32.md`, `REPRODUCE.md`
