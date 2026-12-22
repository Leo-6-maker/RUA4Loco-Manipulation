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
| P3A · Native WBC qualification | **Partial** | [E003](reports/E003.md) startup and short hold pass. Document the applicable qualification evidence for each existing skill. Escalate unsupported capabilities to Sys0 maintainers |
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

Follow [SYS0-R8](docs/plans/SYS0_R8_VERIFIED_HANDOFF.md), its
[protocol](docs/protocols/SYS0_R8_VALIDATION.md), [queue](docs/plans/SYS0_R8_QUEUE.json)
and [offline acceptance cases](docs/plans/SYS0_R8_CASES.json). This branch publishes a plan.
R7 code and evidence remain local. Previous queues and checkpoints are historical only.

1. Keep existing WBC stance, gripper drive and skill internals frozen. Identify who issues
   the next command. Distinguish supported single actions from an atomic composite skill.
2. Reproduce shutdown behavior in isolation. Check required leaf process exits separately
   from the launcher, skill outcome and physical effect. Preserve all historical stops.
3. Verify that the Harness can withhold or issue a specific authorized external operation.
   Run non-actuating contract tests even when the native lifecycle is blocked.
4. Gate native confirmation on clean shutdown qualification and an authorized boundary.
   Report actual dispatch, independent physical outcome, missing evidence and total cost.
   Keep reach, active base motion, grasping, controller work and IK takeover closed.
