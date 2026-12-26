# RUA for Loco-Manipulation — Research Handoff (`HANDOFF.md`)

**Last Updated**: 2026-12-26 (SYS0-R34 Completed, Independently Verified across 404 Runs, Sealed Locally & Pushed to GitHub)
**Active Worktree**: `/home/leon/projects/rua-sys0-r34-decision`
**Active Branch**: `research/sys0-r34-decision` (pushed to `origin/research/sys0-r34-decision`)
**Windows Archive**: `D:\Users\NUS-courses\rua for loco-manipulation\SYS0-R34\` (SHA256-verified)
**Hardware Scope**: Hardware-free MuJoCo 3.2.7 simulation ONLY (100% frozen Go2-X5 controller; zero hardware or native I14 claims).

---

## 1. Current State & Sealed Milestones

| Milestone | Branch / Location | Commit / Archive | Key Scientific Result |
|---|---|---|---|
| **R30** | `research/sys0-r30-stop-reach` | `6c6261a0` | Stop-reach / safety boundary baseline |
| **R31** | `research/sys0-r31-science-first` | `2bc203bb` | Local replica `K/T/R`; installed ROS manager `0/10` on Stage-2 reverse |
| **R32** | `research/sys0-r32-harness-science` | `9b9732ee` (`SYS0-R32/`) | Installed ROS `P×S` (`0/4→3/4`), Direct vs XR-Harness sync (`6/6`, bit-exact), Standing Go2-X5 S1+S2 (`N=486`: S1 `84%` vs `28%`, S2 `100%` vs `55%`, `0` FS). |
| **R33** | `research/sys0-r33-mobile-loco-manip` | `1ba3d82` (`SYS0-R33/`) | True mobile two-station pick-carry-place (`N=400`, `H_full 26/35` rec + `5/5` floor ref vs `F/V/K/T 11/35`, `p_holm=0.00014`); `src/rua/` 5-primitive unification; Async XR `15/15`; Installed ROS `N=12` (`P3_joint_R 6/12` vs `P0 0/12`, `p=0.03125`). |
| **R34 (CURRENT)** | `research/sys0-r34-decision` | Sealed locally & on GitHub (`SYS0-R34/`) | **Stage 1 Adversarial Audit of R32/R33** (falsified tipped-cube height hypothesis; identified true R33 `M_carry_slip_table` root cause: unstable isotropic `GAIN_X=4.2 × J_-x=0.425 = 1.79` loop gain; audited `F/V/K/T` 11/35 collapse, baseline-only wins, oracle perception boundary, and 36 ROS runs). **Stage 2 Equal-Skill `2 × 2` Factorial `{B, H} × {G0, G1}` (`n=256` Oracle + `n=96` Deployable)**: (1) Manipulation skill upgrade `G1 - G0` dominates recoverable delivery (`B0 37.5%→B1 87.5%, +50.0pp, p_holm=1.40e-9`; `H0 45.3%→H1 100.0%, +54.7pp, p_holm=2.33e-10`; recoverable `33.3%/27.1%→100%`). (2) Under oracle truth, equal-skill `H1` beats strong baseline `B1` (`64/64=100%` vs `56/64=87.5%`, `+12.5pp, p_holm=0.0156`), concentrated in `F7` time-feasibility refusal (`8/8` vs `0/8`) + `-11.1%` base path (`-28.1%` on `F2`), while tying `48/48` on recoverable delivery; under unstable `G0`, `H0` did NOT beat `B0` (`+7.81pp, p=0.267`, `32` FR, `2` stops, `4` `B0_only` wins). (3) **Oracle-to-Deployable Validity Boundary (`n=96`, noise/30ms/5% drop)**: overall `B1 37/48 (77.1%)` edged out `H1 36/48 (75.0%)` (`-2.08pp, p=1.0, 0 FS`), because conservative base recentering (`B1`) outperformed `H1` on recoverable delivery (`86.1%` vs `69.4%`, `-16.7pp`, `3` vs `7` stops), while `D3` refusal transferred robustly (`91.7%` vs `50.0%`). **Stage 3A Held-Out 90° L-Station (`n=40`, zero retuning)**: `H1 20/20 (100%)` vs `B1 15/20 (75%)` (`+25.0pp, p=0.0625`, real `+88–90°` RL yaw-turn carry, `-26.5%` path, `40/40` safe). **Stage 3B Paired Direct vs Real Upstream XR-Harness (`6865484ca`, `n=12` SOLO)**: `12/12` pass, `3/3` sync bit-exact (cols `0..62`), async `+0/+40 ms` delivery parity (`p50=14.8/53.5 ms`), live mid-carry revoke `PERMISSION_DENIED → CANCEL → 4-foot settle → HOLD`. Zero-import pure-stdlib verifier passed 100% (`0/404` mismatches). |

All prior worktrees (`rua-sys0-r30-stop`..`rua-sys0-r33-mobile`), Windows archives (`SYS0-R30`..`SYS0-R33`), and frozen controller artifacts remain completely untouched and SHA256-verified.

---

## 2. Key R34 Files & Architecture (`/home/leon/projects/rua-sys0-r34-decision`)

- **Audit & Pre-Registration**:
  - `research/r34/AUDIT_R32_R33.md`, `research/r34/audit_r32_r33.py`, `research/r34/results/audit_r32_r33.json`
  - `research/r34/PROTOCOL34.md` (locked `sha256: 9128714293fe43af5b775eb1a4839abeec0489f54ad6b42c30e424dc33fdb6b5`)
- **Plant, Scenes & Equal-Skill `2 × 2` Harness**:
  - `research/r34/testbed/{solver34.cpp, plant34.cpp, build34.py}` → `outputs/SYS0-R34/build/testbed34` + `sha.json` (10 frozen files)
  - `research/r34/make_scenes34.py` → `research/r34/scenes/{scene_two_station.xml, scene_l_station.xml}` (1-to-1 geom/actuator parity with frozen `BENCH/go2_x5.xml`)
  - `research/r34/common34.py` (`52`-double `FEED_STRUCT`, `DeployableObsFilter`, `run_cold_episode`)
  - `research/r34/policies34.py` (`EqualSkillDecisionController`: `{B0, B1, H0, H1}`, identical skills & observation whitelist)
  - `research/r34/evaluator34.py` (independent 2 ms ground-truth evaluator, zero imports from `policies34.py`)
- **Runners, Verifier & Visuals**:
  - `research/r34/dev_calibrate34.py`, `research/r34/run_confirm34.py`, `research/r34/run_lstation34.py`, `research/r34/run_xr_paired34.py`
  - `research/r34/verify_r34_independent.py` (standalone zero-import pure-stdlib verifier across all 404 runs)
  - `research/r34/render_keyframes34.py` (3D MuJoCo EGL filmstrips) & `research/r34/visualize34.py` (4 SVGs, `tables_r34.tex`, `Report.html`, `Review.html`)
  - `reports/SYS0_R34.md`, `research/r34/REPRODUCE.md`, and compact GitHub-tracked ledgers/summaries/SVGs in `research/r34/results/`.

---

## 3. Recommended Next Scientific Direction (SYS0-R35)

R34's sharpest discovery is the **Oracle-to-Deployable Validity Boundary**: under noisy/delayed/dropped perception, static oracle-calibrated borderline `arm_only` (`D1`) and fine pre-release polish (`D2`) regress `-16.7 pp` below conservative base recentering (`B1`), while time-budgeted feasibility refusal (`D3`) remains strongly positive (`+41.7 pp`).

Recommended **SYS0-R35** hypothesis (continue in a new isolated worktree branched from `research/sys0-r34-decision`):
- **Uncertainty-Aware Execution Harness (`H_unc`)**: Estimate live observation innovation / jitter & camera drop rate online (using strictly public observable residuals, zero oracle leakage), dynamically shrinking the borderline `arm_only` reach envelope toward conservative recentering (`B1`) and widening/gating the `D2` pre-release polish deadband when perception uncertainty rises, while retaining `D3` time-budgeted feasibility refusal and clean-perception `D1` path savings.
- Pre-register a paired sweep across multiple perception noise/delay/drop regimes (`oracle`, `moderate_deployable`, `severe_deployable`) + held-out 90° L-station deployable perception!
