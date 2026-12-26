# Reproducing SYS0-R34 From Scratch (`research/r34/REPRODUCE.md`)

All experiments run in hardware-free MuJoCo 3.2.7 inside WSL Ubuntu with 100% frozen Go2-X5 runtime artifacts (`wbc_mujoco_minimal`, `N1_s29_175632`, `task_floating.info`, `WbcBridgeCore.cpp.o`, `BENCH/go2_x5.xml`, `arx5_ac1_floating.urdf`).

## 1. Environment Setup
```bash
cd /home/leon/projects/rua-sys0-r34-decision
export PATH="$HOME/.local/bin:$PATH"
set +u; source /home/leon/projects/wbc_mujoco_minimal/env.sh; set -u
uv sync --locked
```

## 2. Build `testbed34`, Generate Scenes & Verify Pre-Registration Lock
```bash
uv run python research/r34/testbed/build34.py
uv run python research/r34/make_scenes34.py
sha256sum -c outputs/SYS0-R34/PROTOCOL34.sha256
```

## 3. Stage 1 — Adversarial Audit of R32 & R33
```bash
uv run python research/r34/audit_r32_r33.py
```

## 4. Stage 2 — Disjoint DEV Calibration + 256-Run Oracle + 96-Run Deployable Confirmation
```bash
uv run python research/r34/dev_calibrate34.py
uv run python research/r34/run_confirm34.py --mode oracle --workers 3      # 256 episodes (~43 min)
uv run python research/r34/run_confirm34.py --mode deployable --workers 3  # 96 episodes (~16 min)
```

## 5. Stage 3 — Held-Out 90° L-Station (40 Runs) & Paired Direct vs. XR-Harness (12 Runs SOLO)
```bash
uv run python research/r34/run_lstation34.py                               # 40 episodes (~6 min)
# Strictly SOLO (no competing CPU load):
/home/leon/.cache/rua-r18-v2/xrenv/bin/python research/r34/run_xr_paired34.py  # 12 episodes (~6 min)
```

## 6. Stage 4 — Standalone Pure-Stdlib Verification, 3D EGL Rendering & Publication Visuals
```bash
python3 research/r34/verify_r34_independent.py
MUJOCO_GL=egl uv run python research/r34/render_keyframes34.py
uv run python research/r34/visualize34.py
```

## 7. Full Repository Regressions
```bash
uv run ruff format --check .
uv run ruff check .
uv run pytest -q
uv run python scripts/run_eval.py --config configs/experiments/E001.yaml
uv run python scripts/replay.py "$(ls -td outputs/E001/*/ | head -1)"
env -u DISPLAY -u WAYLAND_DISPLAY uv run python scripts/check_mujoco.py
uv run --locked python scripts/run_e002.py --suite --speed 0
```
