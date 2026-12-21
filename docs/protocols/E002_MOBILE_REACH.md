# E002 · Planar mobile reach

The P2B check uses [this configuration](../../configs/experiments/E002.yaml) and
[the mobile scene](../../assets/mujoco/mobile.xml). Run from the repository root.

```bash
env -u DISPLAY -u WAYLAND_DISPLAY uv run --locked python scripts/run_e002.py --suite --speed 0
```

## Fixed inputs

- MuJoCo 3.2.7 on CPU. Integration step 2 ms. One harness update every ten integration steps.
- Each seed from 40 through 49 initializes a separate episode. Sample the cube center in metres
  from uniform X in [0.91, 0.97] and Y in [-0.125, -0.055]. Start Z at 0.2301.
  Settle for 150 integration steps and start the experiment clock at zero.
- World coordinates use X forward, Y left, Z up. Public orientations use xyzw.
  Recorded generalized positions use the original MuJoCo order including free-joint wxyz.
- A position-controlled rail moves the base from X = 0.05 m. The arm uses base yaw,
  three pitch joints and tool alignment. Solve inverse kinematics for the midpoint between
  open fingers. The wheels are visual. This is a kinematic simplification of a mobile base.
  Contacts cover the payload, jaws, bench and floor. Self-collision and wheel dynamics are outside scope.

## Procedure and outcome

Run `observe → approach_object → reach` without fault injection. Approach sets the base
X coordinate 350 mm behind the sampled cube. Lower the open tool after moving above the target.
Use a four-second per-skill timeout, 45 simulated seconds per task, 24 calls, at most two
local retries and one replan. Reject unreachable commands and retain safety stops.

Score the world-space Euclidean distance from the TCP site to the actual cube center in the
final simulator state. Record physical goal attainment at ≤15 mm in the absence of a safety stop,
execution status and any discrepancy separately. The command exits successfully only if all
requested runs report completion and attain the goal. Keep failed runs. Verify exact final qpos
repeatability for each seed on the same machine and check FK against independent world targets.

## Evidence boundary

`outputs/E002/<run>/` contains the effective inputs, revision, dirty state, XML digest,
events, timestamped poses and outcomes. Only the configured no-fault suite contributes to E002.
`--speed 1` publishes a read-only copy for Live. `--speed 0` runs without pacing and records
for Replay. Wall time includes pacing when enabled. Neither path opens a rendering context.

Interactive grasp and release are exploratory checks under `outputs/skills` or
`outputs/playground`. The pick check requires two contacting jaws, a plausible opening,
a TCP error within 15 mm and a cube center at least 315 mm high. Placement checks release,
a resting vertical speed below 20 mm/s and a final distance within 15 mm. Single-skill
records have no task score. A matched study of dynamic grasp and release requires a separate protocol.
