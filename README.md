# RUA for Loco-Manipulation

[![CPU checks](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)
[Start here](docs/START_HERE.md) · [Architecture](docs/ARCHITECTURE.md) · [Results](reports/E001.md) · [Roadmap](ROADMAP.md)

**Active plan** · [R29 native static handoff SOP](docs/plans/SYS0_R29_WORK_ORDER.md) · [R28 physics review](docs/research/SYS0_R29_R28_PHYSICS_REVIEW.md) · [Metrics](docs/protocols/SYS0_R29_METRICS.md) · [Offline pose scorer](docs/plans/score_r29_pose.py)

**Previous plan** · [R27 session-aware RUA SOP](docs/plans/SYS0_R27_WORK_ORDER.md) · [Quantitative metrics](docs/protocols/SYS0_R27_METRICS.md) · [Offline pair scorer](docs/plans/score_r27_pair.py)

**Previous plan** · [R26 physical settling and skill handoffs](docs/plans/SYS0_R26_WORK_ORDER.md) · [R25 review and historical evidence](docs/research/SYS0_R26_R25_REVIEW.md)

**Previous plan** · [R23 physical skills and reliable execution](docs/plans/SYS0_R23_WORK_ORDER.md) · [Optional measurement notes](docs/research/SYS0_R23_MEASUREMENT_NOTES.md)

**Previous plan** · [R22 autonomous work order](docs/plans/SYS0_R22_WORK_ORDER.md) · [Gates](docs/protocols/SYS0_R22_GATES.md) · [Matrix](docs/plans/SYS0_R22_MATRIX.json) · [Queue](docs/plans/SYS0_R22_QUEUE.json) · [R21 review](docs/research/SYS0_R22_R21_REVIEW.md)

**Previous plan** · [R21 local work order](docs/plans/SYS0_R21_WORK_ORDER.md) · [Simulation protocol](docs/protocols/SYS0_R21_EARLY_GUARD.md) · [Matrix](docs/plans/SYS0_R21_MATRIX.json) · [R20 audit](docs/research/SYS0_R21_R20_AUDIT.md)

**Previous plan** · [R20 local work order](docs/plans/SYS0_R20_WORK_ORDER.md) · [Simulation protocol](docs/protocols/SYS0_R20_SIMULATION.md) · [Matrix](docs/plans/SYS0_R20_MATRIX.json) · [R19 interpretation](docs/research/SYS0_R20_R19_REVIEW.md)

**Previous plan** · [R19 local work order](docs/plans/SYS0_R19_WORK_ORDER.md) · [Admission protocol](docs/protocols/SYS0_R19_ADMISSION.md) · [Experiment matrix](docs/plans/SYS0_R19_MATRIX.json) · [Research decision](docs/research/SYS0_R19_DECISION.md)

**Previous plan** · [R18 v2 work order](docs/plans/SYS0_R18_XR_HANDOFF.md) · [XR comparison](docs/protocols/SYS0_R18_XR_COMPARISON.md) · [Research route](docs/research/XR_RUA_SKILL_HANDOFF_ROADMAP.md)

This branch holds plans and read-only design checks. The research application stays on its
local lineage. The native status below describes the historical public baseline.

**What should a Robot-Use Agent do when the gripper closes but the object stays on the table?**
RUA separates command completion from observed effects. A scripted agent requests a skill,
an execution harness checks the result, and an independent scorer evaluates the final task.

The main research path uses a Robot-Use Agent, an execution harness and parameterized
motion skills. The skills propose end-effector, base and gripper references for frozen
MPC, WBC and RL locomotion in native Go2-X5 MuJoCo simulation. GR00T, SLA, VLA and WAM
remain optional future skill providers. No external LLM is required.

**Native status** — [E003](reports/E003.md) demonstrated startup and short holds.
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

## Evidence so far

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
