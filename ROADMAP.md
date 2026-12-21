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
| P3A · Native WBC qualification | **Partial** | [E003](reports/E003.md) startup and short hold pass. [R1](reports/E003_R1.md) found a missing HOLD acknowledgement, persistent tracking error and variable cold starts. [R2](reports/E003_R2.md) confirms that a key can be cleared before consumption and that bidirectional tracking remains unqualified. [S1](reports/E003_S1.md) retains batch for confirmation. [R3](reports/E003_R3.md) qualified the isolated candidate for static H0 only. [R4](reports/E003_R4.md) isolates the first-point overwrite offline. Retaining the previous reference removes geometric deviation in three replays. Restart semantics and the measured-origin limit still fail. Complete offline provenance first. World waiting, active cancellation and the rebinding matrix remain gated. Keep base and grasp skills gated |
| P3B · Non-VLA expert | **Blocked** | [E004 prerequisites](docs/protocols/E004_PLAN.md) known-pose pregrasp, approach, close, lift and continuous hold. Score directional movement separately |
| P3C · Parameterized skill library | Planned | [Evidence scopes](src/rua/harness/capabilities.py) tested with two synthetic adapters. Expose only qualified outcomes |
| P4A · Motion feasibility assessment | Planned | Predict feasibility from kinematics, contacts, dynamics and valid reference limits. Measure both false acceptance and false rejection |
| P4B · Physical execution monitoring | Planned | Link live references to motion, slip, drift, stale feedback, tracking error and stop latency |
| P4C · Failure diagnosis and recovery | Planned | Separate perception, reference, execution and contact failures. Evaluate bounded local repairs and escalation |
| P5A · Multi-level agent interfaces | Planned | Compare goal, skill and trajectory requests under the same budgets. Replan from current observations |
| P5B · LLM / VLM integration | Later | Replace only the high-level planner or perception component with independent evaluation of each |
| P6 · Matched benchmark and ablations | Later | Predeclare paired seeds, perturbations, holdout layouts, cost, failures and single-factor ablations |
| Optional · Cross-policy evaluation | Independent | GR00T, SLA, other VLA and WAM providers can propose references through the same checks. No required model packages or training |

## Immediate decision

Check same-value RR republication offline on fixed MRT and measured snapshots. Verify that
the planner preserves the first pose and the full motion envelope before any online rebinding. Keep the [two-reach handoff study](docs/protocols/FUTURE_AWARE_HANDOFF.md)
at the design stage until fixed-point and bidirectional tracking qualify.
Qualify a physically actuated gripper in a separately versioned local scene. Preserve the
[Expert audit](docs/research/EXPERT_REUSE_AUDIT.md) distinction between borrowing a motion
mechanism and reproducing a frozen historical stack. Keep hardware outside the simulation path.
