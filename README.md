# RUA for Loco-Manipulation

[![CPU checks](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

## Research handoff · SYS0-R34

**[Start here for the current research and account handoff](HANDOFF.md)** · [Review snapshot](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/48f2bcd61ce0501f36fcba111f06e30bff68a679) · [R34 report](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R34.md) · [Development branch](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/research/sys0-r34-decision)

RUA studies when a robot should continue, reposition, retry or refuse a task.
The R34 simulation study separates skill quality from execution decisions.
With the same upgraded skills and ground-truth observations, both methods delivered
48/48 recoverable tasks. The state-aware method correctly refused eight more infeasible
requests. With noisy, delayed observations it delivered 25/36 versus 31/36 for the rule baseline.

Use the [handoff instructions](HANDOFF.md) to inspect the 404 published records
with Python alone. The research code lives on the linked branches. The commands
below use the earlier CPU baseline on `main`.

## CPU baseline

[Setup](docs/START_HERE.md) · [Architecture](docs/ARCHITECTURE.md) · [Results](reports/E001.md) · [Roadmap](ROADMAP.md)

**What should a Robot-Use Agent do when the gripper closes but the object stays on the table?**
RUA separates command completion from observed effects. A scripted agent requests a skill,
an execution harness checks the result, and an independent scorer evaluates the final task.

The main research path uses a Robot-Use Agent, an execution harness and parameterized
motion skills. The skills propose end-effector, base and gripper references for frozen
MPC, WBC and RL locomotion in native Go2-X5 MuJoCo simulation. GR00T, SLA, VLA and WAM
remain optional future skill providers. No external LLM is required.

**Historical E003 status** — [E003](reports/E003.md) demonstrated startup and short holds.
Absolute tracking and directed base motion missed their thresholds. The local scene has
fixed fingers, so [E004](docs/protocols/E004_PLAN.md) remains blocked. The
[Expert reuse audit](docs/research/EXPERT_REUSE_AUDIT.md) distinguishes the historical
teacher from the available local stack.

[RUA Studio](docs/STUDIO.md) supports read-only native telemetry, reference traces and
replay alongside the independent simplified-arm sandbox. See [local prerequisites](docs/START_HERE.md).
The public CPU regression path retains the mock backend and simplified mobile arm.

## Try a failed grasp

Use Python 3.11 and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Run these commands in a Linux or WSL2 shell.

```bash
git clone https://github.com/Leo-6-maker/RUA4Loco-Manipulation.git rua-loco-mani
cd rua-loco-mani
uv sync --locked
uv run python scripts/doctor.py
uv run python scripts/run_demo.py --backend mock --task mobile_pick --fault first_grasp_failure --seed 42
```

The first grasp completes without holding the cube. The harness detects the miss, reaches
again and retries the grasp. Switch to `--method baseline` with the same seed to see
why a completed plan can still fail the final check.

| Task | Goal in the mock environment |
| --- | --- |
| `reach` | Bring the end effector within 15 mm of the cube |
| `pick` | Hold the cube at least 80 mm above its initial height |
| `mobile_pick` | Approach an initially distant cube and lift it |
| `pick_place` | Release the cube within 15 mm of its destination |

## Run the checks

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
uv run python scripts/run_eval.py --config configs/experiments/E001.yaml
uv run python scripts/check_mujoco.py
```

The evaluation records each episode under `outputs/E001/` and immediately replays it to
check the event stream and aggregate metrics. Run `uv run python scripts/replay.py <run-directory>`
to check a saved run again. For a separate optional graphics probe on a working display,
use `uv run python scripts/check_mujoco.py --render`.

## Earlier baseline results

| Check | Observed result | Interpretation |
| --- | --- | --- |
| [E001 mock](reports/E001.md) | Baseline 5/45, harness 20/45. False success reports fell from 20 to 0. | Checks logic on nine deliberately selected scenarios with five seeds each. |
| [MuJoCo smoke test](reports/P2A.md) | A falling box came to rest on the ground. | Tests gravity, contact and headless stepping only. |
| [E002 simplified reach](reports/E002.md) | 10/10 reached the target. | Tests the planar arm in a known scene. |
| [E003 native simulation](reports/E003.md) | Five startups and short holds. EEF tracking RMS 29.49 mm. | No native grasp or historical reproduction claim. |
| [Go2 + ARX5 audit](docs/research/LEGACY_SYSTEM_AUDIT.md) | Located historical execution code and documented the external control boundary. | No legacy code, policies or robot assets are bundled. |

The scenario mix is synthetic. These numbers cannot estimate a robot's field success rate.

## Watch a simplified headless episode

Run from the repository root with the locked development environment.

```bash
uv run --locked python scripts/run_e002.py --task pick_place --fault object_slip
uv run --locked python scripts/run_e002.py --suite --speed 0
```

The first command publishes poses for Live and records an exploratory episode. The second
runs the ten reach seeds without pacing. Both work without a viewer. See the
[protocol](docs/protocols/E002_MOBILE_REACH.md) and [desktop guide](docs/STUDIO.md).
Machine-specific shortcuts, legacy controllers and generated trajectories stay local.

## Where to work

| Location | Responsibility |
| --- | --- |
| [Core](src/rua/core/types.py) · [Backend protocol](src/rua/backends/base.py) | State, capabilities, commands and outcomes |
| [Agents](src/rua/agents/) · [Tasks](src/rua/tasks/) | Scripted plans and task definitions |
| [Skills](src/rua/skills/) · [Harness](src/rua/harness/) | Setpoints, validation, monitoring, verification and recovery |
| [Backends](src/rua/backends/) · [Assets](assets/mujoco/) | Discrete mock, physics probe and MuJoCo mobile scene |
| [Evaluation](src/rua/evaluation/) · [Experiments](experiments/) | Independent scoring, records and replay |
| [Current status](docs/CURRENT_STATUS.md) · [Environment](docs/ENVIRONMENT.md) | Chinese handoff notes and reproduction details |

No project license has been selected. Third-party code and model weights stay in their original projects.
