# RUA for Loco-Manipulation

[![CPU checks](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

## R45 · Can measured descent progress improve regrasp timing?

[Current assignment](NEXT.md) · [WSL study plan](docs/plans/R45_AGY_OVERNIGHT.md) · [Integrated revisions](docs/history/R35_R42_REFS.md) · [Language interface](docs/MOBILE_LLM.md)

The [R42-B simulation](reports/r42b/REPORT.md) tested two harness policies
with frozen Go2-X5 controllers. On 64 pairs with a compound slip disturbance,
safe delivery at 42 seconds rose from 25 to 39 (17 wins, 3 losses, paired
p = 0.00258). Of those 39 deliveries, 29 also cleared the work area and 21
met all acceptance criteria. The joint endpoint increased from 14 to 21
(p = 0.0923). A deadline violation stopped a later exploratory stage at
start 251. The batch is closed.

Main includes the research history through R42-B and a [no-motion task
interface pilot](reports/rua_llm/REPORT.md). [R43](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0/reports/r43/REPORT.md)
is closed. Its revised slip study found 36/64 safe deliveries for R2 versus
21/64 for B. In the separate comparison with V, R2 delivered 17/32 versus 18/32.
The [closed R44 study](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/reports/r44/REPORT.md) reported 88/144 safe deliveries for V and 51/144 for B on fresh slip challenges. R2 and V both delivered 87/143 on known pairs. V remains the reference.

The [R45 prelock](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/reports/r45/PRELOCK_AUDIT.md) compares V, a two-command cap and progress-aware early closure during regrasp. The overnight authorization requires a corrected, independently checked runner and a single execution receipt before any simulated trial.
The language pilot has no authorization to move a robot.

## R35 results and R36 joint study

[R35 audit](reports/SYS0_R35_RESULTS_R36_G0.md) · [agy](docs/plans/R36A_G1.md) · [Codex](docs/plans/R36B_G1.md) · [Five-arm design](docs/plans/R36_JOINT.md)

In two time-critical simulation states, both arm-first and base-first recovery
delivered twice. Only one arm-first run made a timely supported claim.
In six additional XR timing pairs, full acceptance rose from 2/6 to 6/6.
Both groups delivered 6/6. The R35 batches are closed.

In 12 asynchronous simulation pairs, pre-write arbitration increased full acceptance
from 9/12 to 12/12. All three gains occurred on XR with 40 ms of added delay.
Physical delivery and timely supported claims stayed at 12/12 in both groups.
Direct had no baseline conflicts in this batch, leaving the cross-transport
mechanism unconfirmed. In a separate synchronous study, all three paths met
their assigned goals and matched on 84/84 normalized stream comparisons.
Both single-use runs have concluded. [Earlier results](reports/SYS0_R35_FOLLOWUP_REVIEW.md)
retain their original scores.

At 15 selected late decisions, neither of the tested recovery routes delivered
on time. Holding preserved table support in all 15. [A2 screening](reports/SYS0_R35_A2_REVIEW.md) selected seven states from 36 prefixes.
Across four states within the arm envelope, arm-first recovery reached the physical
deadline in 4/4 cases versus 3/4 for base-first recovery. Timely credible delivery was
3/4 versus 2/4. The gains came from different states. Base-first recovery missed
the deadline in all three tested states outside the envelope. These are selected
simulation cases. The [A2-CF review](reports/SYS0_R35_A2_RESULTS.md) separates physical outcomes from claims. The [revision index](docs/history/R35_R42_REFS.md) preserves their original tips.

## Audited research baseline · SYS0-R34

[Handoff](HANDOFF.md) · [R34 study](reports/SYS0_R34.md) · [Independent audit and tables](reports/SYS0_R34_AUDIT.md) · [Historical revisions](docs/history/R34_REFS.md)

We study the execution harness between a Robot-Use Agent and System0. The Go2-X5
simulation uses a frozen locomotion policy and arm control stack. The scripted
controller chooses when to reposition, release, recover, cancel or stop.
The full two-station study used a research interface. The public Runtime has passed the [synchronous simulation checks](reports/SYS0_R35_B_RESULTS.md).
Full installed ROS and hardware validation remain open.

With equal upgraded skills, B1 and H1 both delivered 48/48 recoverable oracle tasks.
All eight extra label credits for H1 came from F7 refusals. Two noisy B1 runs
placed a supposedly unrecoverable object by the deadline without declaring success.
On the 36 noisy recoverable tasks the published scores were 31 vs 25.
The independent 42-second counts were 30 vs 25, or 27 vs 23 with timely declarations.

Run `python3 -I -B scripts/check_r34_ledgers.py` to recount 404 published records.
See the audit for the separate deadline analysis. Reintegrating the physics needs
the original local assets.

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
