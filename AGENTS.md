# Working on RUA

Start with [the research handoff](HANDOFF.md). Main holds the integrated research tree and CPU baseline.
Check newer research refs and local worktrees before starting another run. Update the handoff
with reviewed evidence and pinned revisions when publishing a new research milestone.

For R35 read [NEXT.md](NEXT.md) before writing. It defines the shared clocks,
evidence, physical-run lock, ownership boundaries and review gates.
- agy owns [A2-CF evidence and T1-S2](docs/plans/R35A_T1_REVIEWED.md) on `research/r35a-agy`.
  The 25-cell batch is closed. Only the revised T1-S2 prefix screen (up to 16) has conditional approval.
  No new recovery branches are authorized.
- Codex owns [B4 timing analysis](docs/plans/R35B_CONTACT.md) on `engineering/r35b-codex`.
  Keep `integration/r35-g3-codex` read-only. Both B3 and G3 grants are spent.
  B4 currently covers archived data, CPU experiments and a proposal for a new run.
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
