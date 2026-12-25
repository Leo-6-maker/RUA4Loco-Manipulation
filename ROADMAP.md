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

## Active assignment · R29

[Local Codex SOP](docs/plans/SYS0_R29_WORK_ORDER.md) · [Physics review](docs/research/SYS0_R29_R28_PHYSICS_REVIEW.md) · [Metrics](docs/protocols/SYS0_R29_METRICS.md)

Test one generation-isolated static I14 installation against natural holding in native Go2-X5 MuJoCo. In the isolated physics backend, compare the planned and realized mount motion and quantify the pose cost of yaw assistance. Evaluate session-dependent effects, successor admission and post-release retention separately. The R28 application and raw measurements remain local.

## Historical assignment · R27

[Local Codex SOP](docs/plans/SYS0_R27_WORK_ORDER.md) · [Metrics and comparisons](docs/protocols/SYS0_R27_METRICS.md) · [Offline geometry check](docs/plans/score_r27_pair.py)

Investigate native in-session skill transfer, multi-step accuracy across planning delays, and feedback-driven tool use. Preserve an independent physical benchmark while native integration is pending. Compare a +5 mm then −3 mm sequence with a matched no-successor control. Separate authorization, actual application, geometry and task reporting.

No engineering quotas are assigned. Research targets do not grant actuation authority. Keep the frozen controllers, runtime safeguards and simulator-only scope. The application remains on the local R26 lineage.

## Historical assignment · R26

[Research brief](docs/plans/SYS0_R26_WORK_ORDER.md) · [R25 review and reproducible historical check](docs/research/SYS0_R26_R25_REVIEW.md)

The local R25 summary describes one complete native OCS2 hold and stop, with about 51 mm of TCP movement after acknowledgement. Independent replication remains open. This planning branch builds on the published R23 documents. Local application development continues from the R25 archive.

Measure the entire stopping motion and the consequences of handing off too early. Compare prediction with a strong baseline that observes settling and refreshes state. Check separately whether the native reference interface can accept a legitimate relative skill. A forecast must never delay a stop or authorize a new action on its own.

## Historical assignment · R23

[Autonomous research brief](docs/plans/SYS0_R23_WORK_ORDER.md) · [Optional measurement notes](docs/research/SYS0_R23_MEASUREMENT_NOTES.md)

Measure which motion skills the frozen Go2-X5 backend can deliver and when execution supervision improves a physical task. Compare absolute tracking, incremental response and natural drift. Independently test whether evidence-based successor admission prevents mistakes while preserving legitimate progress. Report costs and negative results.

The local researcher chooses the methods, order and sample sizes. Pursue the physical benchmark even if native integration stalls. R22 remains closed. This brief supersedes older scheduling proposals and preserves the simulator-only scope and existing runtime protections.

## Historical assignment · R22

[Local work order](docs/plans/SYS0_R22_WORK_ORDER.md) · [Decision gates](docs/protocols/SYS0_R22_GATES.md) · [R21 evidence review](docs/research/SYS0_R22_R21_REVIEW.md) · [Queue](docs/plans/SYS0_R22_QUEUE.json)

R21 reported an early supervised window and a protective stop after a wall-clock step. No native I7 treatment was installed. R22 replays that fault, verifies two post-sync windows and independently checks ownership and stopping clearance. Once assigned locally, continue through each supported gate without pausing for routine confirmation. Close dependent trials on missing evidence and finish independent work.

New simulation-only ceiling of six static and four conditional transfer starts. Preserve all protections, frozen controllers and historical closures. No hardware, automatic launch or application push. This plan supersedes earlier milestone estimates.

## Historical assignment · R21

[Work order](docs/plans/SYS0_R21_WORK_ORDER.md) · [Protocol](docs/protocols/SYS0_R21_EARLY_GUARD.md) · [R20 audit](docs/research/SYS0_R21_R20_AUDIT.md) · [Queue](docs/plans/SYS0_R21_QUEUE.json)

R20 reported no native treatment and a reduction in unauthorized execution on a simplified backend. R21 tests a single static EE goal under earlier, independent feedback supervision. Verify eligibility at delivery and at renewal. Distinguish physical changes from a changed scoring target, using matched native controls.

Up to six static starts and four conditional transfer starts are planned in isolated MuJoCo only. No hardware, controller changes or automatic launch. This assignment supersedes earlier milestone estimates for R21. Contact tasks remain deferred.

## Historical assignment · R20

[Work order](docs/plans/SYS0_R20_WORK_ORDER.md) · [Protocol](docs/protocols/SYS0_R20_SIMULATION.md) · [R19 assessment](docs/research/SYS0_R20_R19_REVIEW.md) · [Queue](docs/plans/SYS0_R20_QUEUE.json)

The reported empty DIRECT entry applies to the observed R19 prefixes. Evaluate a prospective static handoff in isolated native MuJoCo. Compare natural hold and one identifiable static installation, then compare a matched hold and the original +Z task only on a qualified route. Preserve the controller, runtime protections and absolute scores. Ten independent simulator starts are a ceiling. No hardware or automatic launch.

Separately measure intent compliance and physical task success on E002. Keep simplified and native evidence separate. R19 classifier evidence remains secondary. Do not require a historical classifier improvement to investigate physical feasibility.

## Historical assignment · R19

Read the [work order](docs/plans/SYS0_R19_WORK_ORDER.md), [decision](docs/research/SYS0_R19_DECISION.md),
[protocol](docs/protocols/SYS0_R19_ADMISSION.md), [matrix](docs/plans/SYS0_R19_MATRIX.json)
and [queue](docs/plans/SYS0_R19_QUEUE.json). Use the pinned local R18 application lineage.
No native launches or native writes are scheduled.

1. Check R18 evidence and reconstruct simultaneous admission intervals for each historical opportunity.
2. Compare S2 and S3 on identical prefixes. Look for an independently eligible positive and a geometry-valid, body-invalid negative. Track unknowns separately.
3. Audit late targets and actual policy use in isolation. Identify the first missing receipt. Keep evidence tiers separate.
4. Return one decision, including a simpler rule or a closed entry if supported. Any future physical work requires separate review.

## Previous assignment · R18 v2

Start with the [local Codex work order](docs/plans/SYS0_R18_XR_HANDOFF.md),
[reuse decisions and milestone gates](docs/research/XR_RUA_SKILL_HANDOFF_ROADMAP.md),
[comparison protocol](docs/protocols/SYS0_R18_XR_COMPARISON.md) and
[queue](docs/plans/SYS0_R18_XR_QUEUE.json). Preserve the original validation protocol.
The new queue supersedes the original schedule and grants zero native launches.

| Milestone | Experiment and decision |
| --- | --- |
| R18 | Compare the managed XR gateway, complete adapter cleanup, intent revocation at the reference owner and evidence-based successor admission. Keep a valid fresh request in every decisive contrast. |
| R19 | Establish which observed whole-body states admit a skill. Prepare matched static controls under the original limits. |
| R20 | Qualify unloaded reach, cancellation and a fresh successor under separate authority. |
| R21 | Verify contact, grasp, lift, sustained holding and return as distinct transitions. |
| R22 | Test the effect of base motion with matched skills and layouts. |
| R23 | Change planner and embodiment separately. Require new evidence and permission for hardware. |

R19–R23 are proposals. A software pass confers no authority to move the native robot.

## Historical R18 v1 decision

Start with the [R18 assignment](docs/plans/SYS0_R18_REFERENCE_REVOCATION.md),
[R17B review](docs/research/SYS0_R18_R17B_REVIEW.md),
[validation protocol](docs/protocols/SYS0_R18_VALIDATION.md),
[queue](docs/plans/SYS0_R18_QUEUE.json) and [cases](docs/plans/SYS0_R18_CASES.json).
The application stays on the local R17B lineage. This branch carries planning material only.

1. Reproduce stale reference reactivation under isolation. Test the original owner's
   ability to revoke old work and accept a newly authorized request on the same trace.
2. Evaluate successor decisions and feedback freshness independently. Prepare standing
   qualification without granting native launch authority in this plan.
3. Identify the first remaining obstacle to a supported, unloaded native reach.
   Preserve the absolute tracking, cancellation and contact prerequisites.

## Historical R16 decision

Use the [R16 local handoff](docs/plans/SYS0_R16_NATIVE_REACH.md),
[R15 evidence review](docs/research/SYS0_R16_R15_REVIEW.md),
[validation protocol](docs/protocols/SYS0_R16_VALIDATION.md),
[queue](docs/plans/SYS0_R16_QUEUE.json) and [decision cases](docs/plans/SYS0_R16_CASES.json).
The application baseline is the local R15 commit. Keep this planning branch separate.

1. Preserve the R14.2 empty-gripper dispatch evidence and R15 preflight refresh results.
   Close that sampling campaign. Do not claim a paired benefit or load handling.
2. Verify that real feedback loss remains detectable even during blocking work.
   Build the continuous reference adapter and audit the effective trajectory in parallel.
3. Qualify one supported route on frozen WBC. Seek actual unloaded TCP progress,
   absolute tracking and active cancellation. Do not bypass original limits.
4. Require evidence before moving to workcell dry runs and subsequent grasp trials.
