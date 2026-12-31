# R35-B protocol v1 · frozen H1 over three execution paths

Release f56f27d4dbbbdd56c860f34ba8a39629f308632b. Only branch engineering/r35b-codex. No changes to A, R34, model, policy, controllers or protection. No native ROS graph or hardware. Use only verified testbed33/34 in a private namespace with loopback only, private IPC, no hardware devices, isolated caches and a new directory per attempt. Hold the NEXT.md flock across each experiment tree, including startup and latency tests. Check legacy processes too. Never delete or reuse output. Push protocol before implementation and commit code before a run. Record all starts including incomplete ones. No silent substitutions or overwrites.

## Interfaces and clocks

|Interface|Input|Output and validation|
|---|---|---|
|R33 v33|little endian 48 float64|384 bytes, no object orientation|
|R34 v34|little endian 52 float64|416 bytes, object wxyz at 48:52 to public xyzw|
|both|12 float64 commands|96 bytes, op/id/epoch/xyz or twist/duration/grip/credential/reserved. No credential in published results|
|RUA mobile v1|task ID, object target_cube, station B, world goal xy, 42 s, at most 3 recoveries|query, cancel, terminal status, separate effect and score|
|XR|6865484ca739228f814a6a1485e0d66db23846c5 expected, gRPC worker, gateway, RAP, submit_skill|probe actual descriptors, loaded file hashes and provenance gaps. Require successful terminal and positive backend dispatch|

Receive max length and check MSG_TRUNC and exact version size before protected flag at index 29. Protection overrides pose validation. Invalid telemetry, NaN, truncated frames and invalid order cannot authorize writes. Feed tick 0 at origin, sim and capture seconds (1,2), producer monotonic ns (3), consumer monotonic arrival, pending/dispatch/RPC times separate. Synchronous consecutive ticks, async latest fresh sample with gaps logged, no waiting for RPC in plant. Startup timeout 60 s, live socket wait at most 8 s, bounded RPC. Stale beyond 25 ms blocks motion (cancel allowed). No duplicate dispatch for same request. Per-axis world x,y,z in m, local base vx,vy in m/s and yaw rate rad/s. Distinguish TCP from object center. Use fixed original H1 G1 workspace arbitration, D1–D4, waypoints, 55-step stance (feet 15, walk idle, speed <0.035 m/s, abs yaw rate <0.08 rad/s), tracking and protection. Legacy move_base(x) supports additional y/yaw. No override of native protection.

## State and failures

|From|Condition|To|
|---|---|---|
|new|validated task, exclusive session|running|
|running|policy proposes, authority and epoch valid|journal pending before any send|
|pending|local send and transport confirmation|sent, awaiting downstream evidence|
|sent|matching plant event then control trace|received then applied where observable. Missing proof remains unknown|
|pending / sent|timeout, lost ACK or restart|unknown until read-only reconciliation. No blind retry|
|running|cancel/revoke|fence old writer, track in-flight, CANCEL then stand gate and release into HOLD|
|running|observed floor failure|policy refusal and release with explicit HOLD evidence|
|running|claim|independent postcondition check, retain false or late claims|
|any|safety frame, marker or native stop|safety above all other verdicts. EOF alone is unknown|

Command completion is insufficient. Require VERIFIED with effect_verified for physical skills. The judge reads physical evidence before policy labels or declarations. For Lift use start object xyz plus 80 mm in z, final 3D error <15 mm while held, fresh, safe. Record TCP, opening and object separately. Never replace with a height floor. Pre-matrix Lift reproduction and local XR fault probes are separate from the matrix.

## CPU tests before launch

Version cross-read and truncation, oversized/short/NaN/protected frames including zero poses, world/body transforms and orientation, directory boundaries/collision, stale and repeat capture, grasp loss and unreachable lift, non-verified completion, duplicate/conflicting ID, epoch mismatch, stale worker, concurrent cancellation, transport failure, exception, timeout and restart after lost ACK, bad stance, EOF and safety. Archive the R33 failed Lift despite reported smoke success. Preserve old error fixtures after fixing implementations.

## Frozen assignments and outcomes

[matrix.json](matrix.json) orders 9 sync (reference, public Direct, public XR for F1, F2, F8), 4 async F1 (+0/+40 ms on non-noop dispatch of Direct and XR), 2 XR revoke (sync/async). R34 Stage 3B original parallel oracle, seed/phase/shift 0, 44 mm initial grip, B=(0.425,0.900), public H1 only. Frozen controller sources and original Stage 3B summary pinned by hashes in inputs.sha256. Use identical runtime dependencies for all H1 paths. Separate cold process per cell.

Check sync F1 first. Compare feed from origin except monotonic wall time, policy proposals and IDs excluding credential, events except wall, control ticks excluding solve duration, state 0:63 bytewise. Record first differences and propagation. Diagnose divergence before advancing, report negative results. Record delays, drops, protection, pending and outcomes for each async cell. Revoke during carrying WALK_EXEC at tick >=1050. Require real denial PERMISSION_DENIED with no actuator write, new worker cancel, observed stop gate then HOLD. Measure observed HOLD length and drift, never infer prolonged stillness. F8 must detect floor drop and refuse honestly.

Main cutoff [0,42) s. No new task motion at tick >=4200. Preserve plant tail. At 500 Hz score steps 20900..20999: continuous B support, no pads, error <=15 mm, speed <15 mm/s, prior grasp and lift >=580 mm, no violations including protected termination. Separate physical, withdrawal, on-time claim (<=4200), HOLD and stand evidence. Unknown window remains missing and is not a win. Denominators 10 delivery, 3 refusal, 2 revoke. Each delivery needs on-time physical and verified claim, transport and downstream evidence reported separately. False success, unauthorized writes, bypass, duplicate unresolved dispatch or archive mutation block acceptance. Publish all failures and review hashes. G3 requires separate review.
