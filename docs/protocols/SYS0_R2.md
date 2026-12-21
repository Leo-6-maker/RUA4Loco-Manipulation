# SYS0-R2 · Unloaded transition

[Plan](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b139b8e1aa015bb97288bcdec63853300dcd5334/docs/plans/SYS0_R2_HOME_TARGET.md) · [limits and order](../../configs/experiments/SYS0_R2.json) · [original gates](NATIVE_SYS0.md)

Isolated, simulation-only H0. A defaults to the original fallback operand. B uses
only the most recent actually applied HOME position in the immediately preceding
control cycle, with a validated model, finite in-range targets, a fresh observation
(100 ms legacy state limit), continuous mailbox epoch and exactly one mode change.
The stock use_target decision wins immediately. Invalidate on exit, reset, loss of
local ownership or damping. No reactivation on a later loss. The 500 ms native
watchdog applies only after a valid target. Before that the existing supervisor
retains its 30 s WBC readiness deadline. No new timer or input. Preserve the R3
mailbox, original launch, warmup and HOLD exit, graph and watchdog.

Read the original status, model, controller hash and layout before every slot.
Single build, one frozen process option. Independent cold launches A then B for
preflight. Freeze again by digest before AB, BA, AB confirmations. A zero gap in
confirmation remains unexposed. No retries, swaps, state alignment or pooled pilots.
Stop on any inherited safety, B, support, health, owner, logging, latch, delivery,
timeout or exit violation. Four physical foot-floor geom pairs (any listed contact,
no force threshold) must exist at every original B and following observation sample
through cancellation. Report earlier masks and normal forces separately. Do not
require a failed historical startup transient to qualify as a B failure.

t0 is mode entry on the control thread, t1 the first applied valid use on that thread.
Use their actual SetCommand simulation timestamps at the boundary before integration.
p0 is FK from the final aligned HOME row. Include the t1 pre-integration sample for
the primary peak and net descent. Use every 2 ms integration boundary in closed
[0,100] and [0,500] ms windows from t0, and [0,100] ms relative to t1 anchored at
its pre-state for rebound and shock. Report shortest angles, TCP finite-difference
speed, base displacement, four forces, missing-support duration as count times dt
excluding the right endpoint. Distinguish requested actuator torque from subsequent
force. A control cycle without integration has no measured force. Record all six
jumps across the switch and adoption, and J4 loss relative to HOME.

Keep the original B anchor and complete scoring. For the last wall second of B
report control-sample absolute RMS, mean signed XYZ and angles. Use R1 active
source identity, same-time nominal and measured Z, FK decomposition in both orders,
6 ms alignment, no extrapolation, per-sample closure within 1 µm. Nominal onset
requires 2 mm sustained 20 ms, gap ≤12 ms. Compare nominal at observation and
lookahead separately. No new motion requests. Repeat C previews only offline.

Use the final HOME sample alone for pre-treatment matching, requiring HOME mode,
four feet, identical target, no hand activity, identical scene and settings. Use F's
20 mm and 0.05 rad bounds on initial positions and joints, 1 mm hand tolerance,
2 degrees on body, IMU and TCP, R1 speed and torque resolutions. No removal by
gap or outcome. Report every planned pair, comparability flag and unfiltered B−A
differences with median, range and directions. Use 0.1 mm, 0.01 N m, 0.1 degree
and one simulation step as descriptive equivalence bands only. Separately compute
F on original B endpoints within each confirmation arm. Three pairs do not establish
reliability. No C, loaded motion or promotion of B.
