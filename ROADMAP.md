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

Read the [SYS0-R6 local execution plan](docs/plans/SYS0_R6_NATIVE_CLOSED_LOOP.md),
[validation protocol](docs/protocols/SYS0_R6_VALIDATION.md) and
[stage queue](docs/plans/SYS0_R6_QUEUE.json). Start from the local R5 research
commit `fdd0b60` after verifying its identity. This branch carries plans only.
The table above describes the published baseline. The local R5 report describes
exclusive arm ownership and standing, with one 22 ms control gap against the
20 ms bound. Motion and grasp remain unqualified.

1. Use the isolated arm IK provider with native PD and RL stance for the first
   physical loop. Reconstruct the missed update, verify readiness under load and
   demonstrate feedback reach and active cancellation in free space.
2. Screen the whole trajectory from startup. Admit the frozen station only after
   accounting for the predicted startup conflict at station 1. Rehearse the full
   motion, then verify grasp, lift, sustained hold, release and withdrawal.
3. Freeze a complete success before ten independent starts. Compare skill reports
   and postcondition verification on the same recordings. Physical recovery
   benefits require a separate intervention.
4. Keep native OCS2/WBC as its own provider. Limit new work on it to an offline
   reference, timing and posture audit. Preserve its original qualification results
   and all safeguards. Neither an IK result nor a synchronized simulation run
   qualifies real-time WBC or mobile manipulation.

See the [R5 plan](docs/plans/SYS0_R5_NATIVE_GRASP_FIRST.md) for the previous scope.
