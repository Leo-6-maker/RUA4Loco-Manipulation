# R41-B Stage Q Pre-Registration: Intermediate ARM-Recovery Clearance Gate (`EO-RC`)

- **Role**: Strictly exploratory DEV mechanism verification (`r41b-q-v3`, 8 pre-locked pairs = 16 fresh untouched cells: 4 × `F2` + 4 × `SL`, arms `Q` vs `V`).
- **Strict Separation from Stage C**: Sealed Stage C (`r41b-agy-v1-C`, 102/128 = 51 complete pairs, halted cleanly on control arm `B` #102 Table B nose-sphere collision `geom 8 vs geom 74`) and `r41b-agy-v1-STOP.json` remain 100% untouched. Stage Q NEVER backfills Stage C and uses its own archive (`r41b-q-v3-Q`) and independent STOP guard (`r41b-q-v3-STOP.json`).

## 1. Empirical Discovery from Sealed R41-B `F (64) + C (51 V)`

Across all 67 sealed `V`/`W1T1` episodes (`51 C-V + 16 F-W1T1`):
- 55 episodes reached a ready, trend-confirmed `RETRACT` early-overlap opportunity (`trend=True, ready=True, ordinary/exception=True`).
- **31** fired `HANDOFF`, while **24 (43.6%)**—all 24 on `route=ARM`—were rejected to `SERIAL` solely because `overlap.clearance()` returned `clear=False`.
- Crucially, **9 out of 9** `SL` episodes that reached `RETRACT` and timed out at 42 s (`C05, C13, C20, C22, C27, C34, C51`, `F01, F13`) were blocked ONLY by `clear=False` (missing `dist >= 80 mm` or `rise >= 40 mm` by as little as 0.1–6.5 mm, or vetoed by a single noisy vision frame in `min(ranges)` on `C22`), wasting ~1.05 s on a redundant 2nd `RETRACT` move + serial `VERIFY_TERMINAL` before rising to the exact same `PREGRASP_Z = 610 mm`.
- Root cause: `overlap.clearance()` copied terminal-exit thresholds (`retreat.py`: `rise >= 40 mm`, `dist >= 80 mm`) into intermediate ARM-regrasp handoffs, conflating final retreat with clearance needed to transit upward into `REGRASP_B_PRE`.

## 2. Exact Single-Variable Hypothesis (`Q = V + EO-RC`)

Only intermediate `route == "ARM"` clearance inside `_evaluate_eo` changes:
- 6 uninterrupted 100 Hz frames after 1st `RETRACT` is active & idle, `pad_contacts == 0` on all 6 frames.
- `min_wrist_mm >= 25.0 mm` (strictly higher than legacy `20.0 mm`).
- `min_tcp_z_mm >= 575.0 mm` (>= 31 mm above 44 mm cube top `544 mm`, clearing ~10–15 mm pad depth with >= 16 mm vertical margin) AND `min_rise_mm >= 30.0 mm`.
- `>= 2` fresh unique vision sources with `median_distance_mm >= 60.0 mm` AND `min_distance_mm >= 50.0 mm`.
- `route == "BASE"`, terminal exit (`RETRACT -> VERIFY_TERMINAL -> DONE`), `trend`, `W`, `T`, `WG v2`, `PD`, `MV`, `CD`, `S30`, `R41A_BOUNDED30`, `R1`, `G1`, `H1`, `System0`, and native protections are 100% unchanged.

## 3. Falsifiable Predictions & Potential-Harm Counterexample

- **Positive prediction**: On fresh `Q01..Q08` (`4 F2 + 4 SL`), `Q` increases `EO` handoffs on `ARM` recoveries (`eo_rc_rescues >= 2`), shortens recovery onset by ~0.9–1.1 s per rescued handoff, improves paired `time_cost` (`V - Q > 0`), and rescues late `SL` `RETRACT` timeouts into `delivered_exit42` / `full_acceptance`.
- **Potential-harm counterexample**: Starting `REGRASP_B_PRE` ~20 mm lower (`tcp_z = 575–592 mm` vs ~605–615 mm after 2nd `RETRACT`) could brush a tilted cube, alter `REGRASP_B_DESCEND` alignment, or increase `WG` triggers / regress an already-passing `F2` or `SL` pair (`V=1, Q=0`). Any such regression or safety stop will be reported verbatim.
