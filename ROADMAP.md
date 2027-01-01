# Research roadmap

The required path runs without a VLA or an external language model.

**Robot-Use Agent → Execution Harness → Parameterized Motion Skills → EEF / Base / Gripper References → Frozen MPC / WBC / RL Locomotion → Native Go2-X5 MuJoCo**

The research questions are motion feasibility, physical execution monitoring, verification of
effects, failure diagnosis, local motion recovery and high-level replanning. Keep the low-level
controller fixed when comparing these mechanisms. Preserve the original safety response.

## Research progress · 2027-01-01

[Version map and next steps](HANDOFF.md) · [R34 equal-skill study](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R34.md)

- R31–R33 progressed from handoffs and recovery to simulated two-station mobile pick, carry and place.
- R34 isolates skill improvements, refusal decisions and perception sensitivity. It includes a held-out 90° layout and paired Direct/XR transport checks.
- The [independent audit](reports/SYS0_R34_AUDIT.md) separates physical windows, declarations and task labels. [Research history](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/ROADMAP.md) remains pinned to the reviewed snapshot.

## R35–R42

1. [R35 closeout](reports/SYS0_R35_RESULTS_R36_G0.md) found differences in recovery time and acceptance. Net physical improvement remains open.
2. [R36 J1](reports/SYS0_R36_J1_REVIEW.md) closed after 22 starts. Arbitration improved acceptance in one delay block. The early stop prevents a general physical reliability claim.
3. [R37 review](reports/SYS0_R37_REVIEW.md) found no identified improvement over the simple stall rule. Early refusals left 16 outcomes unknown. The batch is closed.
4. [R38 review](reports/SYS0_R38_REVIEW.md) found two changes to actual actions but no confirmed additional delivery. The run stopped after a pre-grasp exception.
5. [R39](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/bbeffdefffb93abc5ad9198b2e4c23d9a751e219/reports/r39/REPORT.md) stopped after five starts. The main comparison did not run.
6. [R40 review](reports/SYS0_R40_REVIEW.md) found a promising delivery signal. The pooled safety claim did not account for paired observations and targeted development cases.
7. [R41 review](reports/SYS0_R41_REVIEW.md) finds a promising SL subgroup in a stopped comparison. The other five templates together had one fewer delivery. The separate Q exploration cannot complete the primary sample.
8. [R42-A](reports/r42a/REPORT.md) and [R42-B](reports/r42b/REPORT.md) are closed. R42-B improved delivery on the compound slip challenge. The joint endpoint remains unresolved.
9. [R43](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0/reports/r43/REPORT.md) is closed. Its revised comparison supports the combined policy against B on the slip task. The incremental effect over V remains open.
10. [R44](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/reports/r44/REPORT.md) is closed. V improved physical delivery over B on slip challenges. R2 improved joint acceptance over V on known pairs and missed the physical noninferiority gate.
11. [R45](docs/plans/R45_AGY_OVERNIGHT.md) tests measured regrasp progress against V and a simple cap. Analyze transfer and same-prefix diagnostics separately. Keep the [language interface](docs/MOBILE_LLM.md) on a no-motion host.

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
