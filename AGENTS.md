# Working on RUA

Start with [the research handoff](HANDOFF.md). Main holds the integrated research tree and CPU baseline.
Check newer research refs and local worktrees before starting another run. Update the handoff
with reviewed evidence and pinned revisions when publishing a new research milestone.

Read [NEXT.md](NEXT.md) from the current origin/main before writing.
R35 through R38 are closed. Never resume a previous batch or reuse its authorization.
For R39, pin the active origin/main revision for the [plan](docs/plans/R39_LONG_RUN.md)
and [conditional grant](docs/plans/r39/CONDITIONAL.json). Only an explicit user
start on the original host activates one 12-hour session. Use the parent in
NEXT.md and a separate research/r39-overlap-codex worktree. Keep controllers,
skills and protections fixed. Reuse existing components, run small physical
comparisons early and proceed autonomously when the study conditions hold.
Keep the holdout separate. The reviewer owns main. Preserve earlier archives.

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
