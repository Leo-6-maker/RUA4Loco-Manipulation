# R42-B Protocol: Symmetric Table A+B Safe Docking (`SAFE_DOCK_V2`), Full 64-Pair `C` + `X`, `L_LIFT_W` (`D/L`), and `Y` Wrist-Yaw Primitive

- **Explicit Post-Stop User Grant UTC**: `2026-12-30T11:20:00Z` (`2026-12-30T20:20:00+09:00`) — user explicitly selected isolated new round `R42-B` (`research/r42b-agy`, campaign `r42b-agy-v1`), keeping `R42-A` (`22b98d3303`) and `r42a-agy-v1-STOP.json` 100% sealed and untouched.
- **12-hour Continuous Window Deadline UTC**: `2026-12-30T23:20:00Z` (45-min no-new-cell cutoff `2026-12-30T22:35:00Z`).
- **Parent Sealed Commit**: `22b98d330314367ff8c58ef847650a6026acd52f` (`research/r42a-agy`, GitHub Actions CI Run `52737929360` GREEN).
- **Frozen Native Testbed**: `tail.PLANT` (`SHA-256: 56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`, 11 original controller assets unchanged).
- **Single Unified Campaign & Persistent STOP**: `r42b-agy-v1` and `r42b-agy-v1-STOP.json` govern ALL stages (`S, C, X, D, L, Y`). Parent STOP markers (`r41a`, `r41b`, `r42a`) remain intact and closed.

## 1. Key Upgrade Over R42-A (`R42B_SAFE_DOCK_V2`, Identical on `B`, `V`, and `L`)
- Extends R42-A's proven Station-B docking guard (which achieved `0/93` Table-B nose stops, min `40.105 mm`, ZERO approach-time penalty) symmetrically to **BOTH Table A (`y in [-0.42, +0.35]` m, front face `x = 0.390` m) AND Table B (`y > 0.55` m, front face `x = 0.390` m)**.
- Tightens `APPROACH_SHORT_DUR_X_M` to `-0.045` m so even under a 260–427 ms async wall-clock jitter stall (R42-A STOP #80 `R42A_C40 V`, `tick 931 -> 957`), the shortened tapered `0.20 s` walk finishes safely behind `dock_x`.
- Preserves `R42A_STRICT_WG_V2` verbatim (`0/96` unverified lifts, `0` wrist collisions in R42-A).
- Stage S (`16` cells) explicitly embeds ALL THREE historical failure regimes with fresh disjoint vision seeds: `R42B_S01` (`C51` Table B), `R42B_S02` (`A03` `WG v2`), and `R42B_S03` (`C40` Table A).

## 2. Staged Execution & Strict Freeze Discipline
1. **S / C / X Freeze First**: Freeze `docking_guard.py`, `policy.py`, `design.py`, `runtime.py`, `runner.py`, `recount.py`, `blocks.csv`; push and confirm CI GREEN before Stage S launch.
   - `S`: 8 `SL` pairs (16 cells) -> Gate requires `B` & `V` each `>= 2` blocks reaching Table B & `PRE_PLACE`, `0` STOP items, verified Table A + Table B nose trajectories.
   - `C`: **64 fresh `SL` pairs (128 cells)** -> SOLE confirmatory primary test (`at42`, `V > B`, two-sided exact McNemar $\alpha = 0.05$, stratified 20,000-resample bootstrap seed `420042`), plus `delivered_exit42`, `full_acceptance`, `J`, and capped time cost.
   - `X`: 40 pairs across `F1/F2/F3/F4/F6` (80 cells) -> transfer cost + descriptive 6-template equal-weight diff.
2. **D / L (`L_LIFT_W`) Isolated Freeze After X**: Add isolated `research/r42b/lift_w.py` (`REGRASP_B_LIFT -> PRE_PLACE` when arm idle, stance clear, fresh FEED, closed gripper `pad_force > 0.05 N`, `ee_z >= 600 mm`, `visible_obj_z >= 585 mm`), verify ALL 7 `S/C/X` hashes UNCHANGED + CI GREEN, then run `D` (8 pairs `SL 40ms`) -> gate (`>= 2` blocks executed intervention, `0` known `V=1, L=0` losses) -> `L` (24 pairs `SL 40ms`, exploratory retention criterion: `J` net gain `>= +3` pairs, `at42` net diff `>= 0`, `>= 2` action-traced new `J`, `0` red-line stops).
3. **Y (`dyaw_rad = ±0.05 rad`) Isolated Freeze After D/L**: Add isolated `research/r42b/yaw_probe.py` (non-G1 primitive diagnostic in `F1` high empty-gripper free space, `Y0 = 0` vs `Y1 = ±0.05 -> ∓0.05 rad` `0.8 s` each, binding `CID -> record.json pkt[9] -> targets.csv/ticks.bin ref7 -> states.bin` body-relative EE yaw), verify `S/C/X` hashes UNCHANGED + CI GREEN, then run 8 pairs (16 cells).
