# Research roadmap

The required path runs without a VLA or an external language model.

**Robot-Use Agent → Execution Harness → Parameterized Motion Skills → EEF / Base / Gripper References → Frozen MPC / WBC / RL Locomotion → Native Go2-X5 MuJoCo**

The research questions are motion feasibility, physical execution monitoring, verification of
effects, failure diagnosis, local motion recovery and high-level replanning. Keep the low-level
controller fixed when comparing these mechanisms. Preserve the original safety response.

## Research progress · 2026-12-26

[Version map and next steps](HANDOFF.md) · [R34 equal-skill study](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R34.md)

- R31–R33 progressed from handoffs and recovery to simulated two-station mobile pick, carry and place.
- R34 isolates skill improvements, refusal decisions and perception sensitivity. It includes a held-out 90° layout and paired Direct/XR transport checks.
- The [independent audit](reports/SYS0_R34_AUDIT.md) separates physical windows, declarations and task labels. [Research history](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/ROADMAP.md) remains pinned to the reviewed snapshot.

## R35 · Review before changing policy

1. [A · agy](docs/plans/R35A_T1_REVIEWED.md) completed the [25-cell comparison](reports/SYS0_R35_A2_RESULTS.md). Arm-first recovery gained one physical delivery and one timely claim on different states. Audit the original commands and evaluate time sensitivity. Only the revised 16-prefix screen has conditional simulation approval.
2. [B3 and G3 review](reports/SYS0_R35_B_RESULTS.md) found gains in full acceptance only for XR with 40 ms of added delay. Physical delivery stayed unchanged. The three synchronous paths preserved normalized behavior in four conditions.
3. [B4 · Codex](docs/plans/R35B_CONTACT.md) tests whether the timing of arm selection changes finger contact and grasp quality. Start with archived trajectories and offline decisions. Both prior simulation grants have been consumed. No R35 implementation has merged into main.

Keep the new deadline cohort, asynchronous arbitration and loaded HOLD tests separate.

## Historical baseline roadmap

The following table records the earlier E003-era plan on `main`. Use the linked studies for later results.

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

## Historical E003 follow-up

Resolve the measured binding discontinuity and static error before extending trajectory length.
Qualify a physically actuated gripper in a separately versioned local scene. Preserve the
[Expert audit](docs/research/EXPERT_REUSE_AUDIT.md) distinction between borrowing a motion
mechanism and reproducing a frozen historical stack. Keep hardware outside the simulation path.
