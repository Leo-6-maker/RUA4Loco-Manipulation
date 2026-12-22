# SYS0-R4 controlled simulation screen

[Authority](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3a8686cba43a814e249665f99583fc3f978d19a6/docs/plans/SYS0_R4_NATIVE_GRASP.md) · [Freeze](../../configs/experiments/SYS0_R4.json) · [Inherited limits](NATIVE_SYS0.md)

Use local R2 A and its authenticated mailbox. Only vary running endEffector.muPosition.
No parameter selection from physical outcomes. First verify both fixed nonzero costs,
including unchanged terminal position, orientation, limits, input and state terms.
Use one new unmodified SLQ instance per cell, the same one-second horizon, initialization
and held 7D request for each d05d4d47 source. Hot solver memory is unavailable. Collect all
knots, a common 10 ms grid and the actual observation, velocity and arm query times.
Freeze eligibility before any prediction.

1. Require finite output, actual local line-search convergence per last two iteration
   costs including Lagrangians and equality SSE. Require unchanged configured tolerances.
   Check input, arm, base and self-clearance limits at knots and on grid. Report the
   common inherited J3 violation separately. It cannot be caused by weight changes.
   Do not penalize a candidate twice for a common negative start. Require recovery
   by 150 ms, no deeper excursion before recovery, then nonnegative margins throughout.
2. Compare peak and final angular error against same cold 1x on both snapshots.
   An increase beyond 0.1 degree (R2 reporting resolution) rejects a prediction.
   Require stable TCP excursion <=30 mm from its source, no worsening of early peak
   XYZ error beyond 0.1 mm (R2 resolution), and improvement of stable endpoint error.
3. On stable predicted endpoint use both the continuous R start and the installed
   planner C windows anchored to the predicted pose. Require the whole +10 mm world-Z
   path within the measured-origin 10 mm envelope. Reject discontinuous first points.
   This is a necessary screening proxy only. Original angle certification, control
   evidence, F, E, D, contact, loaded stop and all E004 gates remain mandatory.
4. Select the smallest surviving nonbaseline factor. No survivor ends tuning.
   No online weight sweep. Online stages run only with independent admission under
   exclusive SHM 72, watchdogs and bounded exit. Never start the legacy combined track.
   Preserve all attempts. Static geometry and isolated coupons do not score a grasp.

The station and force protocols are frozen separately before their runs. No change
of performance criteria or actuation rights is implicit in a new offline diagnostic.

Acquisition correction after the first exporter exit. Keep the initial recorded
knot (source +1 ns), then exact common queries from +10 ms to +1 s. Reject any
out-of-window lookup. No change to optimizer, factors or eligibility. Preserve
all first pass inputs and costs for cross-checking.

The installed world request binds its first point to M even when the requested
first waypoint is R. Regression: M_z=.304, R_z=.300. Required first point=.300,
actual=.304. Test a single external correction on a private, offline trajectory
instance with proven stationary 7D R, preserving all remaining samples. Require
both original and continuous full envelopes and continuity on the corrected path.
The original binding remains ineligible for motion. This preview has no publisher.
The B pilot is motionless H0 only and does not install any planner change.
Retain all three original A controls if every build, input, starting protocol and
scene matches. Stop at the first failed protection or ineligible path.
