# Working on RUA

Start with [the research handoff](HANDOFF.md). Main holds the integrated research tree and CPU baseline.
Check newer research refs and local worktrees before starting another run. Update the handoff
with reviewed evidence and pinned revisions when publishing a new research milestone.

Read [NEXT.md](NEXT.md) from the current origin/main before writing.
R35 and R36 J1 are closed. Preserve all prior tickets, runs and worktrees.
Never resume J1 or launch cell 23. The [R37 charter](docs/plans/R37_12H.md)
and its [conditional permit](reports/audit_r37/CONDITIONAL.json) govern one
12-hour session on the original WSL host. Record the first invocation before work.
Codex alone may use a new research/r37-progress-codex tree from the exact
joint handoff in NEXT.md. Read this main revision for authority and that pinned
handoff for code. Historical plans remain available for reference only.
Each isolated MuJoCo phase requires independent evidence, exact CI, a fresh
stage binding and verified time remaining. No retries, hardware or extensions.
Keep results on the research branch. The reviewer owns main and final review.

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
