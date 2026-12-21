# Research roadmap

The required path runs without a VLA or an external language model.

**Robot-Use Agent → Execution Harness → Parameterized Motion Skills → EEF / Base / Gripper References → Frozen MPC / WBC / RL Locomotion → Native Go2-X5 MuJoCo**

The research questions are motion feasibility, physical execution monitoring, verification of
effects, failure diagnosis, local motion recovery and high-level replanning. Keep the low-level
controller fixed when comparing these mechanisms. Preserve the original safety response.

| Phase | Status | Evidence or exit criterion |
| --- | --- | --- |
| P0 · Foundations | Complete | Environment, versioned protocols, tests and CI |
| P1 · Execution logic | Regression | [E001](reports/E001.md) matched mock cases, eight skills and bounded recovery |
| P2A · Headless physics | Regression | [Box drop](reports/P2A.md), gravity and contact |
| P2B · Simplified mobile arm | Regression | [E002](reports/E002.md) repeatable reach and the independent Studio sandbox |
| P2C · Native visualization | Local integration tested | [Studio](docs/STUDIO.md) displays a named native scene, telemetry and replay with source, simulation clock, TCP, base and policy reference |
| P3A · Native WBC qualification | **Partial** | [E003](reports/E003.md) startup and short hold pass. Resolve absolute EEF tracking, reference binding, physical fingers, reset and base motion before exposing dependent skills |
| P3B · Non-VLA expert | **Blocked** | [E004 prerequisites](docs/protocols/E004_PLAN.md) known-pose pregrasp, approach, close, lift and continuous hold. Score directional movement separately |
| P3C · Parameterized skill library | Planned | Expose only qualified providers, units, frames, deadlines, cancellation, observable effects and failure codes |
| P4A · Motion feasibility assessment | Planned | Predict feasibility from kinematics, contacts, dynamics and valid reference limits. Measure both false acceptance and false rejection |
| P4B · Physical execution monitoring | Planned | Link live references to motion, slip, drift, stale feedback, tracking error and stop latency |
| P4C · Failure diagnosis and recovery | Planned | Separate perception, reference, execution and contact failures. Evaluate bounded local repairs and escalation |
| P5A · Multi-level agent interfaces | Planned | Compare goal, skill and trajectory requests under the same budgets. Replan from current observations |
| P5B · LLM / VLM integration | Later | Replace only the high-level planner or perception component with independent evaluation of each |
| P6 · Matched benchmark and ablations | Later | Predeclare paired seeds, perturbations, holdout layouts, cost, failures and single-factor ablations |
| Optional · Cross-policy evaluation | Independent | GR00T, SLA, other VLA and WAM providers can propose references through the same checks. No required model packages or training |

## Immediate decision

Follow the [native Sys0 and Harness execution plan](docs/plans/NATIVE_SYS0_HARNESS.md) from the latest local
research worktrees. This branch distributes instructions only. It adds no experimental results.

1. Qualify a fixed-station Go2-X5 grasp, lift, sustained hold, placement and withdrawal under
   whole-body control. Track prerequisites per skill. Work on the independent physical gripper
   and receiver while checking the required motion and stop paths. Keep existing E003/E004
   gates. Reopen a reference-binding diagnostic only if the next required motion depends on it.
2. Establish repeatability without active base translation. Freeze skill implementations,
   reference generation and controller versions before comparing Harness decisions. Qualify
   directional base motion and loaded transport separately before claiming mobile manipulation.
3. Use the simplified E005-R1 ablation to separate verification from recovery in parallel.
   It cannot qualify native skills. Defer broader fault sweeps and the full RR study.
