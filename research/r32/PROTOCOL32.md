# SYS0-R32 Locked Experimental Protocol (Pre-Confirmation)

- **Branch**: `research/sys0-r32-harness-science` (branched from sealed R31 commit `2bc203bbe0cd4c9bfd42a45688314642114b73f5`)
- **Worktree**: `/home/leon/projects/rua-sys0-r32-harness`
- **Status**: **LOCKED BEFORE CONFIRMATION EXECUTION** (all dev calibration was strictly isolated to disjoint prefixes/seeds).
- **Hardware Scope**: Hardware-free MuJoCo 3.2.7 physics simulation ONLY. Zero hardware claims, zero native I14 admission claims.

---

## 1. Frozen Low-Level Controller & Safety Invariants (Non-Negotiable)

All studies (Studies I, II, and III) execute against the **100% unmodified frozen Go2-X5 low-level controller**:
1. RL locomotion policy: `wbc_mujoco_minimal/policy/go2_x5/N1_s29_175632/policy.onnx` (and `config.yaml`)
2. OCS2 mobile-manipulator DDP/MPC config: `wbc_mujoco_minimal/config/ocs2/task_floating.info`
3. WBC bridge & kinematics: `WbcBridgeCore`, `arm_kinematics.cpp`, `Go2X5RobotModel`
4. Robot MJCF: `BENCH/go2_x5.xml` (verified 1-to-1 invariant across all 73 robot geoms, 20 actuators, 72 sensors; `scene_tabletop.xml` appends only rigid pedestal + free-body graspable cube)
5. Frozen binary/source SHA256 digest file: `outputs/SYS0-R32/build/sha.json` (11 tracked files; checked before every run and re-checked by independent verifier)
6. Hard safety invariants preserved across every episode:
   - 4-foot support (`feet_mask == 15` throughout active operation)
   - Zero robot self-collision (`self_col == 0`) and zero arm/base table collision (`table_col == 0` in Suite 2)
   - Base height inside `[0.15, 0.50] m`
   - MPC solve time `<= 100.0 ms`
   - On Study I (installed ROS manager): **10.00 mm Euclidean ball guard around measured TCP (`max dist <= 10.00 mm`) and `<= 10.00 mm` step guard remain 100% intact.**

---

## 2. Study I: Installed ROS Reference Manager (`P × S`)

- **Backend**: Exact installed ROS 2 Jazzy trajectory manager (`go2_x5_planning/ee_trajectory_node.py::EETrajectoryManager` + `go2_x5_ocs2_node` + isolated MuJoCo consumer via `unshare` namespace island, `ros29.py`).
- **Execution Discipline**: Strictly solo (no concurrent CPU load; serialized under `/home/leon/.cache/rua-go2.lock`) to eliminate artificial WSL scheduling jitter.
- **Independent Cold-Start Prefixes** (strictly disjoint from R31 `(2, 20)` and `(3, -24)`):
  - `I1`: `(phase=0, shift=-12)`
  - `I2`: `(phase=1, shift=-28)`
  - `I3`: `(phase=3, shift=36)`
  - `I4`: `(phase=2, shift=4)`
- **Task**: R31 exact two-stage vertical target sequence relative to origin `xyz(n=1000)`:
  - Stage 1: hold `+5.0 mm` Z within `<= 0.500 mm` peak 3D error (`first_mm` over `[1300:1800]`, `handoff_mm` over `[1300:1900]`, predecessor check at `n=1760`).
  - Stage 2: reverse to `+2.0 mm` Z within `<= 0.500 mm` peak 3D error over final 500-step (`1.0 s`) verification window.
- **Part I-A: Planning (`P`) Paired Arms (4 prefixes × 3 = 12 runs)**:
  1. `P0_r31_arc`: R31 fixed-orientation greedy Stage 1 + Stage 2 radial projection onto `9.80 mm` ball.
  2. `P1_fixed_ori_qp`: Fixed orientation (`0.00°`), Stage-1 minimax tolerance offset + Stage-2 anisotropic Jacobian-weighted QP onto `9.85 mm` ball. Tests the fixed-orientation algebraic conservation bound.
  3. `P3_joint_R` (`P3` with real-time filtered state): Joint orientation-coupled headroom reservation (`dp=-0.020, dy=-0.008 rad`, strictly within `ros29.py`'s `0.026 rad / 1.49°` envelope, relieving static X/Y lag from `~9.5 mm → ~6.5 mm` via calibrated asymmetric lag-relief stiffness `J_x=0.425, J_y=0.344`) + 2-substep reverse (`+5.0 → +3.5 → +2.0 mm`) with 250 ms rolling-mean TCP feedback. Both position error AND exact max orientation deviation (deg) are reported explicitly.
- **Part I-B: Information (`S`) Paired Arms on the Same `P3` Joint Planner (4 prefixes × 3 = 12 runs; `P3_joint_R` shared = 8 additional runs, 20 total)**:
  1. `P3_joint_K`: Same `P3` joint planner, but Stage 2a/2b compute fixed nominal steps assuming ideal `+5.00 / +3.50 mm` poses (no wait-time drift model, no live `xyz` residual feedback).
  2. `P3_joint_T`: Same `P3` joint planner, using elapsed-time drift compensation only (ignoring live `xyz_1, xyz_2a` feedback).
  3. `P3_joint_R`: Same `P3` joint planner, using live 250 ms filtered TCP state `xyz_1, xyz_2a` + live `old - xyz`.
- **Denominator Rule**: All 20 assigned runs remain in the denominator; any `B` standing-admission rejection, startup failure, or standing RL micro-dip is recorded and counted against completion.

---

## 3. Study II (`X`): Direct vs Real XR-Harness Hosted on Go2-X5 Physics

- **Upstream Source**: Local pinned XR-Harness checkout `/home/leon/.cache/rua-r18-v2/xr` at commit `6865484ca739228f814a6a1485e0d66db23846c5`, running inside `/home/leon/.cache/rua-r18-v2/xrenv` (Python 3.12 + gRPC).
- **Real Hosting Path**: `Worker Client → gRPC IPC → Command Gateway → RAP Runtime (session, lease, revocation, idempotency) → Go2X5CustomAdapter (robot/submit_skill) → Shared DispatchEntry → testbed32 (Go2-X5 MuJoCo+OCS2)`.
- **Paired Direct Path**: Calls the exact same `DispatchEntry` directly in-process without gRPC/Gateway/RAP.
- **Lifecycle Configuration**: `robot/submit_skill` declared with `release_on_completion=False` for normal session continuity; explicit contrast test with `release_on_completion=True` documents upstream `_stop_backend` premature-HOLD conflict.
- **64-bit Payload Integrity**: Exact integer `cmd_id`, `epoch`, `token` passed as JSON strings + SHA256 digest inside Protobuf `Struct` to avoid IEEE-754 double truncation.
- **Paired Test Matrix (10 cases, all on real Go2-X5 `testbed32`)**:
  1. `X1_handoff_direct` vs `X1_handoff_xr`: 3D 2-stage handoff (`W1 → W2 → W3 → release`), verifying bit-exact / phase-aligned trajectory equivalence (`<= 0.05 mm` diff) + real gRPC latency distribution.
  2. `X2_silent_direct` vs `X2_silent_xr`: Stage 1 only with no successor, verifying silent hold + clean release.
  3. `X3_release_on_completion_true`: Demonstrates upstream `release_on_completion=True` triggering `_stop_backend` mid-session.
  4. `X4_idempotent_retry_and_conflict`: Same `action_id` identical payload returns cached result (no double motion); same `action_id` mutated payload returns `ALREADY_EXISTS` / `CONFLICT`.
  5. `X5_midflight_cancel_and_stale_epoch`: Active `cancel` mid-motion increments `epoch`, rejects stale-epoch packet (`wrong_generation`), and redirects cleanly to new target `W_new`.
  6. `X6_revoke_stale_and_reauth`: `revoke_worker` immediately revokes worker lease, rejects subsequent stale worker RPC (`PERMISSION_DENIED`), and admits a freshly authorized new worker on the same geometry (`reauth_ok`), followed by clean release + post-HOLD re-observation check.

---

## 4. Study III: Frozen Go2-X5 Non-Degenerate Closed-Loop Execution Harness & Single-Factor Ablations

- **Backend**: Compiled C++ `testbed32` wrapping frozen Go2-X5 MuJoCo 3.2.7 (500 Hz physics) + frozen `N1_s29_175632` RL policy (50 Hz) + frozen OCS2 DDP/MPC + `WbcBridgeCore` (100 Hz).
- **Zero-Privilege Fair Interface**: All 9 arms receive ONLY the identical 100 Hz public observation stream (`ee_pos`, `ee_quat`, `obs_t`, `epoch`, `active`, `grip_q`, `obj_pos`, `obj_vel`, `pad_contacts`, `obj_support`) and public task spec. Zero access to disturbance schedules, fault labels, or ground-truth physics files.
- **9 Matched Arms (Identical Nominal Closed-Loop Skill Reaching Across ALL 9 Arms!)**:
  1. `F`: Fixed-flow baseline (nominal closed-loop reach per stage; no handoff verification, no cancel, no diagnosis, no recovery replanning).
  2. `V`: Verify-and-stop baseline (adds strict handoff/terminal verification; aborts safely on failure; no recovery).
  3. `K`: Strong fixed-recovery baseline (adds dev-calibrated fixed directional recovery vector when error > threshold; no real-time state replanning).
  4. `T`: Wait-time-only baseline (adds elapsed-time scheduled compensation / timed retry; ignores real-time physical disturbance state).
  5. `H_full`: Full Execution Harness (Verification + Active Cancel/Epoch Fence + Diagnosis/Freshness/Reachability Gate + Closed-Loop State Replanning).
  6. `H_no_verify`: Single-factor ablation removing `use_verify` from `H_full`.
  7. `H_no_cancel`: Single-factor ablation removing `use_cancel` from `H_full`.
  8. `H_no_diag`: Single-factor ablation removing `use_diag` (freshness wait, velocity settling, reachability classification) from `H_full`.
  9. `H_no_replan`: Single-factor ablation disabling closed-loop residual re-grounding during recovery/target-shift (`use_replan=False`).
- **Confirmation Matrices (Strictly Disjoint Seeds from Dev Calibration!)**:
  - **Suite 1 (3D Multi-Stage Disturbed Loco-Manipulation Handoff, `scene_empty`)**:
    6 families (`S1_nominal`, `S1_base_push`, `S1_arm_wrench`, `S1_target_shift`, `S1_obs_stale`, `S1_unrecoverable`) × 5 independent cold-start seeds = **30 scenarios × 9 arms = 270 episodes**.
    Success criterion (2 ms independent evaluator): `safety_clean`, `clean_exit`, peak 3D error `<= 4.0 mm` over 500 ms window before Stage 1 handoff, Stage 2 end, and Stage 3 end, `erroneous_handoff == 0`.
  - **Suite 2 (Physical Tabletop Pick-Lift-Transport-Place, `scene_tabletop`, real MuJoCo contact friction & 60 g free-body cube)**:
    6 families (`S2_nominal`, `S2_obj_offset`, `S2_grasp_slip`, `S2_base_push`, `S2_post_release_nudge`, `S2_knockoff_unrecoverable`) × 4 independent cold-start seeds = **24 scenarios × 9 arms = 216 episodes**.
    Success criterion (2 ms independent evaluator): `safety_clean`, `clean_exit`, `both_pad_steps >= 100`, verified airborne lift (`both_pads & off_table & cube_z >= 0.555 m` for `>= 100` steps), verified settled placement (`on_table & released & retracted >= 0.560 m & xy_peak <= 15.0 mm & speed_peak <= 15.0 mm/s` over final 500 ms).
- **Statistical & Verification Discipline**:
  - Exact paired McNemar two-sided p-values, paired risk difference with Newcombe/Wilson 95% CIs, paired Wilcoxon signed-rank + bootstrap CIs for continuous metrics, Holm-Bonferroni correction across primary comparisons.
  - Zero-privilege stdlib-only independent verifier (`verify_r32_independent.py`) checks frozen SHA256s, bit-exact pre-origin prefixes across all 9 paired arms per scenario, and 100% metric recomputation directly from raw `states.bin` / `events.csv` / `markers.csv`.
  - Every failure, interruption, pre-origin safety stop, and counterexample remains in the full assigned denominator (`N=270` for Suite 1, `N=216` for Suite 2, `N=20` for Study I, `N=10` for Study II).
