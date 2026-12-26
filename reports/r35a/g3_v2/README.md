# SYS0-R35-A G3 v2 Input, Judge & Reference Package

This directory (`reports/r35a/g3_v2/`) is the lossless G3 v2 handoff package produced by **agy (R35-A)** for **GPT-Chat** audit and **Codex (R35-B)** Gate G3 sync integration (`frozen_H1` + `testbed34` original short 120-step `HOLD`).

## Files & Strict Information Firewall

| File | Audience | Contents |
|---|---|---|
| `contract.json` | Public / Shared | Units, clocks (`step = origin + 5*tick`), coordinate frames, quaternion conventions (`ee` xyzw vs `obj` wxyz), binary layout, excluded wall-clock/credential fields, and explicit non-G3 exclusions. |
| `inputs.json` | Split (`policy_visible` vs `simulator_only`) | Anonymized task `g3_task_04` (`C34 F7 s0` under `testbed34` + `frozen_H1`). Policy code MUST read ONLY `policy_visible`; disturbance lines & scene path live strictly in `simulator_only`. |
| `judge.json` | **Judge Only** | Expected time-refusal assertions (`origin=5750`, `fork_tick=3137`, `fork_step=21435`, `120`-step short `HOLD`, `at42=NA`), lossless untruncated reference events (distinguishing `post_exec_epoch` and explicitly marking fields absent from `events.csv`), and 6 calibration scoring fixture specs. |
| `trace_hashes.csv` | **Judge Only** | Segmented little-endian `float64` SHA-256 digests (`pre_origin`, `origin_to_pre_fork`, `hold_120_short`, `full_post_origin`, `full_episode`, canonical `events.csv` sans `mono_ns`, `markers.csv`). |

## Critical Integration Rules

1. **Original `testbed34` Short `HOLD` Only**: Do NOT substitute `testbed35a` extended `HOLD` or compare extended-HOLD digests against short 120-step `HOLD`.
2. **`ticks.bin` Control Column Caveat**: `testbed35a` records actual latched joint targets during `HOLD`, whereas legacy `testbed34` logs may retain stale solver output; do NOT assert raw byte equality on `ticks.bin` HOLD columns across binaries.
3. **Legacy v1 Superseded**: `reports/r35a/codex_g3_fixture.json` (v1, 7 traces) is retained solely for historical diagnostic reference and MUST NOT be used for blind testing or online G3 runs.

## Verification Entry Points

```bash
# Pure-stdlib zero-dependency offline verifier (clean checkout)
python3 -I -B research/r35a/verify_r35a.py

# Step-indexed scorer v2 + G3 v2 calibration fixtures + verifier negative tests
uv run --locked pytest -v tests/r35a/
```
