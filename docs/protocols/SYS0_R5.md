# SYS0-R5 · isolated qualification

Freeze [the plan](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1f737d0e1124690051042fc1219de69039859ad0/docs/plans/SYS0_R5_NATIVE_GRASP_FIRST.md)
and [schedule](../../configs/experiments/SYS0_R5.json) before collection. Retain
[NATIVE_SYS0](NATIVE_SYS0.md), R4 D, E003 limits, identified assets and native
protections. Stop the cohort at any protective event. A failed ordinary Q1
pair does not remove the other registered Q1 slots. No replacement. A single
repair for a demonstrated external defect requires a failing test, new
identity and requalification. No outcome-conditioned tuning.

B uses an isolated copy, no WBC node, no arm perturbation or base publisher.
Key 4 uses only the simulator's target selector, never external MPC.
One process owns integration, a single local observer proposes six ordered
position targets through a sequence-checked private channel. No extra effort
or velocity feedforward. Hold the supported HOME target through the first
transfer. Reject external writers, stale/future data, invalid ownership or
nonfinite packets. Native passive/damping, 500 ms watchdog and HOLD retain
priority. Add a stricter 100 ms observer deadline. End by key 2, observe
1.6 wall seconds and shut down. Record world drift. No loaded fallback.

Use original 27/26/20 bench for unloaded Q0 through L1. Require graph
exclusivity, native ready, then first observation at or after 0.120 sim seconds
for key 0 (v2 only, reject later than 0.150 before sending). Do not modify
the leg loop. First eligible window after 1 wall second of ownership.
Four seconds of continuous monotone observations, no control gap above 20 ms,
no missing physics step, complete foot-floor support at every hold control
sample, no unexpected contact, retained IMU and 30 mm TCP and height spans.
Q1 uses the last measured sample of the first hold window and all three pairs.
B joint demands stay inside installed MJCF and URDF. Report inherited soft
constraint deflections at HOME separately. No negative demand for J2/J3.
Require continuity of target, gains and feedforward, no arm saturation and
no increase of unsupported sag at entry. Use actual joint and motor bounds.
Any protection, lost ownership, stale stream or unexpected motion ends the
episode. Require no late consumption after cancellation and arm drift <=0.05
rad in the last second. Preserve the first error and abort cause.

Q2 checks a measured-origin fixed world attitude and +10 mm quintic at 50 ms,
2.5 s plus at least one simulation second. Preserve absolute RMS, peak and
signed progress. Use 0.15 m/rad, damping .003, condition <=150, body limits,
one rad/s and three rad/s² (local arm perturbation defaults under the
URDF bounds), measured velocities and actuator forces, no saturation.
Q3 requires empty open/close/open using the unchanged hand receiver and
a separate active stop on the admitted positive motion. Keep R4 station 1,
apply the -4 mm once to the pad midpoint. L1 uses 2 mm and 2 degrees, speed
<=2 mm/s for 0.2 s, multiple fresh consumed proposals. Require a 3 mm
clearance after uncertainty, original collision limits, full startup sweep
and load-specific support and exit before a scene change. Dry and loaded
scenes need separate qualification. L2 uses no object and the real desk.
Use original R4 per-stage budgets and independent truth for L3–5. No approval
from synthetic tests or a still image. No consumption budget resets.

A reuses the two d05d4d47 inputs. Independent cold solves only, running 20.
Compare terminal 10 vs 20, both orientations fixed at 5. Preserve R4
constraints including inherited J3 and convergence, no angle or clearance
regression beyond numerical roundoff (1e-8 degree, 1e-9 m), require improvement
of at least 0.1 mm in the stable current and terminal errors, no early
regression above 0.1 mm, complete continuous positive preview and no new
violations. No terminal-only benefit admission. Online ceiling one new H0.
Do not transfer F or stationary evidence between versions.

## B v2 · sole outer repair

Seal v1 bc033325 and all its unused slots. Its extra 750 ms passive delay
missed R4's get-up interval (124 ms for 1f422e42). Root x reached -412 mm
before get-up, and the failed entry had only FL support. The observer waited
for a stationary phase even though the passive robot was already falling.
Counterexample a02d10d. Restore get-up in the R4 startup interval, with an
additional fail-closed assertion before key 4 on four feet and an upright root
(|w| > .9, world-up dot body-up > .95). No changes to post-get-up timing,
actuation, thresholds, safety or binary. New slots, begin at Q0.
