# SYS0-R33 Reproduction Guide (`REPRODUCE.md`)

All SYS0-R33 experiments run strictly inside hardware-free **MuJoCo 3.2.7** on WSL2 Linux using the isolated git worktree `/home/leon/projects/rua-sys0-r33-mobile` (branch `research/sys0-r33-mobile-loco-manip`).

## 1. Environment & Frozen Controller Integrity Check

```bash
export PATH="$HOME/.local/bin:$PATH"
cd /home/leon/projects/rua-sys0-r33-mobile
uv sync --locked
set +u; source /home/leon/projects/wbc_mujoco_minimal/env.sh; set -u

# Build frozen-controller testbed33 binary and verify 10 tracked frozen runtime hashes
uv run python research/r33/testbed/build33.py

# Generate two-station scene and verify 1-to-1 match of all 73 robot geoms & 20 actuators
uv run python research/r33/make_scenes33.py
```

## 2. Workstream 1 — Gate 0 Probes & Suite 3 Confirmation (400 Cold-Start Episodes)

```bash
# Gate 0 physical probes (walk, nominal pick-carry-place, misalignment, slip/drop)
PYTHONPATH=research/r33 uv run python research/r33/probe_mobile33.py

# Suite 3 pre-registered confirmation (8 families x 5 fresh seeds x 10 matched arms = 400 episodes, 3 workers)
PYTHONPATH=research/r33 uv run python research/r33/run_confirm33.py
```

## 3. Workstream 2 — Core `src/rua/` Unification Tests & Live Smoke

```bash
# Fast CPU unit & integration suite (all 726+ tests including test_r33_harness_primitives.py)
uv run ruff format --check .
uv run ruff check .
uv run pytest -q

# Live end-to-end smoke driving frozen Go2-X5 testbed33 through src/rua/ Runtime + Go2X5SocketBackend
uv run python research/r33/smoke_core_runtime33.py
```

## 4. Workstream 3 — Real-Time Async Wall-Clock XR-Harness Study (`ASYNC_REALTIME=1`, Strictly SOLO)

> **Important**: Run strictly SOLO (zero competing CPU workloads) inside `/home/leon/.cache/rua-r18-v2/xrenv`.

```bash
/home/leon/.cache/rua-r18-v2/xrenv/bin/python research/r33/run_xr_async33.py
```

## 5. Workstream 4 — Study I Installed ROS 2 `EETrajectoryManager` Expansion (`N = 12`, Strictly SOLO)

> **Important**: Run strictly SOLO (zero competing CPU workloads) with ROS 2 Jazzy sourced.

```bash
set +u; source /opt/ros/jazzy/setup.bash; set -u
uv run python research/r33/run_installed_n12.py
```

## 6. Independent Verification, 3D Filmstrips, Visuals & Repository Regressions

```bash
# Zero-dependency stdlib independent verifier (400 Suite 3 + 15 XR Async + 36 Installed ROS runs)
python3 research/r33/verify_r33_independent.py

# 3D MuJoCo headless EGL filmstrips + SVGs + LaTeX tables + Report.html + Review.html
MUJOCO_GL=egl uv run python research/r33/render_keyframes33.py
uv run python research/r33/visualize33.py

# Baseline repository regressions
uv run python scripts/run_eval.py --config configs/experiments/E001.yaml
uv run python scripts/replay.py "$(ls -td outputs/E001/*/ | head -1)"
env -u DISPLAY -u WAYLAND_DISPLAY uv run python scripts/check_mujoco.py
uv run --locked python scripts/run_e002.py --suite --speed 0
```
