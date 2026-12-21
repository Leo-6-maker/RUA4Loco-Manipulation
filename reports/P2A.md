# P2A · Headless box drop

[Tested revision](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/6eddd77c4410e9adf03542b6bccb67632fc2292a) · [Scene](../assets/mujoco/drop.xml) · [Check](../src/rua/backends/mujoco_smoke.py)

```bash
env -u DISPLAY -u WAYLAND_DISPLAY uv run python scripts/check_mujoco.py
uv run python scripts/check_mujoco.py --render
```

The first command ran with no display on WSL2 x86_64, CPython 3.11.18 and MuJoCo 3.2.7.
A 0.2 kg cube with 0.05 m half-edge fell from 0.55 m onto a fixed plane under 9.81 m/s² gravity.
After 50 steps the centre was at 0.499969 m. It settled at 0.049892 m with four contacts
and a final generalized speed norm below 0.001. The check requires a centre height within
2 mm of 0.05 m, a finite state and the expected elapsed simulation time.

At 0.002 s per step, 20,000 steps advanced the scene by 40 simulated seconds.
One stepping measurement took 0.05534 s, about 361,400 steps/s. Model loading, rendering
and file output are excluded. Throughput depends on host load and scene complexity.

The separate graphics probe returned a 320 × 240 RGB frame with 1,070 red pixels.
It is optional. Neither check exercises a mobile base, articulated arm, gripper or WBC.
