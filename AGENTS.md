# Working on RUA

Start with [the research handoff](HANDOFF.md). Main holds the integrated research tree and CPU baseline.
Check newer research refs and local worktrees before starting another run. Update the handoff
with reviewed evidence and pinned revisions when publishing a new research milestone.

Read [NEXT.md](NEXT.md) from the current origin/main before writing.
R35 through R44 are closed. Preserve every prior STOP and every historical allocation.
For [R45](docs/plans/R45_AGY_OVERNIGHT.md), agy alone owns the isolated WSL simulation
on research/r45-agy. Read the charter and [parameters](docs/plans/R45_AGY_OVERNIGHT.json)
from current origin/main via git show. Respect the fixed prelock policy and matrices.
The prelock runner cannot launch. Apply A0–A4 and bind one CI-verified execution commit
and one receipt before any start. M then T then D if D0 passes. At most 412 starts.
The simulation window opens at 2027-01-01 12:00 UTC. No new starts from 23:15 UTC
that day. Close by 2027-01-02 00:00 UTC. Other agents have no physical allocation. The reviewer owns main and merges.

Read [current status](docs/CURRENT_STATUS.md), [start here](docs/START_HERE.md),
[the roadmap](ROADMAP.md) and the relevant experiment protocol before changing code.
Check Git status and the current branch. Preserve other people's work and established baselines.

- Keep the core harness independent of MuJoCo, ROS, WBC and model packages. Add backend details through adapters.
- Use SI units, explicit frames and simulation seconds. Keep controller updates independent of planner latency.
- Preserve native safety checks, cancellation, budgets and stop conditions in every research configuration.
  Never silently disable safeguards. A safety stop ends the episode.
- Keep accepted commands, completed commands, verified effects and independently scored tasks distinct.
- Separate mock, simulation and physical robot evidence. Never invent results. Keep failed trials and technical interruptions visible.
- Reproduce experiments from versioned configuration. Record revision, dirty state, seed, effective settings, observations and outcomes.
  Change one factor at a time for ablations. Keep a new protocol when changing the scoring rule.
- Use `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run pytest -q`.
  Rerun affected demos, E001 and the headless check after behavioral changes.
- Keep outputs local. Commit only reviewed summaries, small original fixtures and reproducible inputs.
  Exclude credentials, absolute private paths, weights, datasets, third-party lab code, local launchers and generated artifacts.
- Report changes under your route. The reviewer updates shared status and roadmap at integration.
  Keep public README and code in English. Chinese research and handoff notes are welcome.
- Use focused commits. Preserve remote history and avoid force pushes. No live robot, training or external API use is needed for CPU checks.
