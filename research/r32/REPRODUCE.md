# SYS0-R32 Reproduction Guide

All SYS0-R32 experiments run strictly inside the isolated WSL worktree `/home/leon/projects/rua-sys0-r32-harness` on branch `research/sys0-r32-harness-science`, against the 100% unmodified frozen Go2-X5 low-level controller (`wbc_mujoco_minimal`, `N1_s29_175632`, `task_floating.info`, `WbcBridgeCore`, `BENCH/go2_x5.xml`).

## 0. Environment & Frozen Integrity Verification

```bash
cd /home/leon/projects/rua-sys0-r32-harness
uv sync --locked
set +u; source /home/leon/projects/wbc_mujoco_minimal/env.sh
```

Rebuild the isolated C++ `testbed32` wrapper and verify all 11 frozen controller/model SHA256 hashes (writes `outputs/SYS0-R32/build/sha.json`):

```bash
.venv/bin/python research/r32/testbed/build32.py
.venv/bin/python research/r32/make_scenes.py
```

## 1. Study I — Exact Installed ROS 2 Reference Manager (`P × S`, 20 Solo Cold-Start Runs)

Run strictly solo (no concurrent CPU jobs) inside the `unshare` ROS 2 island (`EETrajectoryManager` + `go2_x5_ocs2_node` + isolated MuJoCo consumer, unchanged 10.00 mm ball guard):

```bash
.venv/bin/python research/r32/run_installed_r32.py
```

Output: `outputs/SYS0-R32/installed_r32/installed_results.json`

## 2. Study II — Direct vs Real Upstream XR-Harness Hosting (`X1..X6` on Go2-X5 Physics)

Runs against pinned local upstream XR-Harness (`/home/leon/.cache/rua-r18-v2/xr`, commit `6865484ca739228f814a6a1485e0d66db23846c5`) using `xrenv` (Python 3.12 + `grpcio`):

```bash
set +u; source /home/leon/projects/wbc_mujoco_minimal/env.sh
/home/leon/.cache/rua-r18-v2/xrenv/bin/python research/r32/run_xr_r32.py
```

Output: `outputs/SYS0-R32/xr_r32/xr_results.json`

## 3. Study III — Locked Go2-X5 Closed-Loop Execution Harness & Single-Factor Ablations (486 Cold-Start Episodes)

Runs Suite 1 (6 families × 5 seeds × 9 arms = 270 episodes) and Suite 2 (6 families × 4 seeds × 9 arms = 216 episodes) on strictly disjoint confirmation seeds:

```bash
set +u; source /home/leon/projects/wbc_mujoco_minimal/env.sh
.venv/bin/python research/r32/run_confirm32.py full 3
```

Outputs: `outputs/SYS0-R32/Ledger.csv`, `outputs/SYS0-R32/confirm_results.json`, `outputs/SYS0-R32/matrix32.json`

## 4. Independent Verification, Statistics, 3D MuJoCo Filmstrips & Visual Reports

Standalone stdlib-only verifier (zero `numpy` or runner dependencies):

```bash
python3 research/r32/verify_r32_independent.py /home/leon/projects/rua-sys0-r32-harness/outputs/SYS0-R32
```

Full statistical analysis, EGL 3D filmstrips, 6 vector SVGs, `Report.html`, interactive `Review.html`, and `SHA256SUMS`:

```bash
MUJOCO_GL=egl .venv/bin/python research/r32/finalize_r32.py
```

## 5. Repository Regression Suite

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
uv run python scripts/run_eval.py --config configs/experiments/E001.yaml
uv run python scripts/replay.py "$(ls -td outputs/E001/*/ | head -1)"
env -u DISPLAY -u WAYLAND_DISPLAY uv run python scripts/check_mujoco.py
uv run --locked python scripts/run_e002.py --suite --speed 0
```
