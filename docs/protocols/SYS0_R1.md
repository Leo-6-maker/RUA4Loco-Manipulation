# SYS0-R1 · stationary HOME to WBC

[Plan](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/aa58f3426b0da4d511641f8378b3466a9bf98d44/docs/plans/SYS0_R1_WBC_HANDOFF.md) · [settings](../../configs/experiments/SYS0_R1.json) · [prior gates](NATIVE_SYS0.md)

Freeze the native model and R3 ticket handoff from 9275f99, all production parameters,
timing, startup 0/1/3/5, exit 2, ownership, support, protection, command and F checks.
One isolated batch preflight with no new targets, hand or base action. No hardware.
Retain the first interruption. Stop on safety. At most two identical confirmations only
if the preflight leaves an ambiguity that a repeat can resolve. No extra boots without
an evidenced adapter fix. Require the inherited A–F and full path gates, C before active
cancel and E004, no reverse or world wait. Preserve ten conditional slots and all records.
R3 and SYS0 old streams and the E005-R1 seal are read-only.

T0. Bind full v2 records by sequence, simulation time and q, check the header against
the actual 27/26/20 layout. Use only the legacy projection clock for the B boundaries.
Mode switch is the C++ mode-write marker before the ROS WBC acknowledgement. Use the
last preceding command as HOME. Record nearest wall-sample skew. Do not infer a sender
from recency. Require a unique source observation timestamp in rx and active swap,
evaluation inside the selected window, and a unique preceding payload for transport.
Count separately command reuse, missed evaluations and missing responses. The B anchor
is the first native row in the unchanged half-open phase. Compare prior fixed R3 boots
descriptively. Reconstruct C2 and the separate prior-reference request offline only.

T1. The installed simulator takes HOME from the configured default. Between WBC entry
and a valid target it copies live joint readings and sets target velocity zero. The
bridge updates MRT and evaluates the selected policy at observation + delay. MRT
interpolates nominal state and evaluates the controller input. Arm position comes from
later interpolation and limits, velocity from scaled input. The simulator sets PD plus
feedforward from sensors, followed by physical integration. Record active policy identity,
nominal input, gains when present, validity and actual force. Retain at least 250 ms before
switch and 1 s after plus all B. Only bounded local recording with no control writes.
Use the same clock within a process group. Compare overhead and measured rates to SYS0.
No claims of wire sequence identity or solver convergence without direct evidence.

T2. Position in world mm, ZYX mount, xyzw shortest rotation in degrees. Pair nominal
at observation time and actual nearest sensor or simulation time within 6 ms (about
one native control cycle), no extrapolation. Mark uncovered samples UNKNOWN. Separately
label future +10 and +150 ms plans. Hold nominal arm fixed when replacing mount, then
replace arm. Reverse order for coupling. Report signed per-axis changes, absolute
residual and alignment uncertainty. Require closure better than 1 µm. Resolve the
first continuous excursion above 2 mm, 5 mrad, 0.05 rad/s or 0.1 Nm for ≥20 ms with
no gap above 12 ms, with onset backdated to the first point. These descriptive
resolutions exceed digitization and old FK disagreement. They do not change admission.
Order is unresolved within a pairing interval. First solve on actual data, preregister
one prediction, falsifier and variable before a single diagnostic test. No controller tuning.
Archive conditional skill refusals and replay, paired secondary audit and regression.

## T2 diagnostic preregistration after T1, before the counterfactual

Run 177f88d6 passed stationary qualification. An initial read of J4 shows that
the HOME command is zero while the joint sits around −0.052 rad. With no target
valid yet, command position becomes the sensor reading and ctrl falls from about
1.295 Nm to zero. The initial descent precedes applied commands. The trace records
a feedforward controller. The single hypothesis is that removing HOME position
error removes the supporting PD torque at entry. This targets the early descent
only. A different cause of the later positive error may coexist.

First reproduce actual PD on all six axes using the saved sensor samples, gain,
velocity and feedforward commands. Require max discrepancy below 1e-5 Nm and
associate the applied control with subsequent integration. At precisely the first
unsupported-command sample change only the six position setpoints to the last
HOME setpoints, holding every other value constant. Prediction for J4 across both
historical runs and T1: initial actual torque loses >1 Nm against HOME, bias
remains >1 Nm, and offline substitution restores torque within 0.1 Nm of HOME.
A mismatch, recovery below that bound, absence of the no-command interval, or
actual descent starting only after new commands falsifies the corresponding
mechanism or renders it unidentifiable. Inspect joint limits and forces including
J3. No dynamics stepping, post-hoc gain changes or live substitution. Do not
infer later settling, safety, or task feasibility from torque reconstruction.
