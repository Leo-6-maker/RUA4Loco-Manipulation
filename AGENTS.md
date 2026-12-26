# Working on RUA

Start with [the research handoff](HANDOFF.md). Main holds the integrated research tree and CPU baseline.
Check newer research refs and local worktrees before starting another run. Update the handoff
with reviewed evidence and pinned revisions when publishing a new research milestone.

Read [NEXT.md](NEXT.md) from the current origin/main before writing.
Both R35 closeout grants have been consumed. Preserve historical runs.
- agy owns [R36-A G1](docs/plans/R36A_G1.md) on research/r36a-agy.
- Codex owns [R36-B G1](docs/plans/R36B_G1.md) and the separate
  integration/r36-joint worktree once both source versions are pinned.
- [G1](reports/audit_r36/G1_GATE.json) covers offline work only.
  [The night charter](docs/plans/R36_NIGHT.md) and [conditional permit](reports/audit_r36/J1_CONDITIONAL.json)
  allow one isolated joint pilot after the exact execution and evidence checks.
  The first cell must start by 2026-12-27 01:15:00 Asia/Shanghai. No retries.
- GPT-Chat audits both SHAs and reports, maintains the shared index and issues
  the next plans. Keep separate worktrees and outputs. Never rerun legacy
  launchers against an existing directory.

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
