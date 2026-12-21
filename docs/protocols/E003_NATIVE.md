# E003 native simulation qualification v1

Freeze [the limits](../../configs/experiments/E003.json) before execution. This is an engineering probe of one existing simulator workspace. Run under Xvfb with one local SHM-only ROS graph, native DDP and its shipped MPC, WBC and locomotion configuration. No hardware nodes, external planners or safety overrides. This run does not use the legacy campaign runtime.

- A. Stand, enter locomotion, then WBC. Require native feedback, policy and commands, actuator consumption, advancing physics and completed leg inferences. Measure effective rates with monotonic time. Keep simulation seconds and controller time distinct.
- B. Require a four wall-second WBC hold, fresh observations, no safety intervention, IMU height in (0.15, 0.50) m, span at most 30 mm and actual TCP drift at most 30 mm. Inspect logs. Terminate on an unexpected departure from WBC. No reference after failed qualification.
- C. One +10 mm world Z offset with fixed measured orientation, 2.5 s quintic sampled at 50 ms, followed by at least 1 s settling. Require target observation, matching solver policy target, subsequent applied commands and signed progress ≥4 mm. Require sampled positional RMS ≤10 mm and peak ≤20 mm. No demonstrated controller-selected ID without an explicit matching channel.
- D. Require a physical finger actuator and independent command and feedback. Block if absent. Never infer grasp from a visible mesh.
- E. Request HOLD during a second bounded reverse path, confirm mode, cessation of WBC use and arm drift ≤0.05 rad over the last second. Distinguish cancellation of a trajectory from mode change after completion.
- F. Compare two independent simulator starts with identical startup sequences, hold-end TCP, IMU and trunk positions within 20 mm, arm positions within 0.05 rad. Report start variability separately from any atomic in-process reset. Never write poses.
- G. Distinguish EE-only targets from explicit EE + mounting-plane pose targets and direct velocity commands. In an independent qualified hold, use a +10 mm world X offset on the base with fixed world EE. Report reference acceptance separately from achieved motion (≥4 mm projected progress). Never compete with the WBC internal command publisher.

Count all attempts and keep technical interruptions. Match solver-carried desired EE samples to controller observation time using interpolation and nearest prior wall-time receipt. Report timestamp skew and coverage. Resource samples sum per-process RSS (may count shared pages twice) and CPU-seconds per elapsed second for the simulator and launched control process tree. Treat missing data as unverified. These bounds are local tests and do not qualify E004 or any real system.

The first hold uses the workspace smoke sequence 0, 1, 5. The HOME variant uses the
desktop's native 0, 1, 3, 5 sequence, with the same limits. Compare cold restarts only
within the same variant. Keep the initial smoke attempt separate because it arms
from DAMPING with an appreciable static TCP offset. No physical state injection.

For C, E and G, bind the EE at the preceding solver target endpoint in world coordinates.
This avoids jumping across the observed static tracking bias. The first C point is the
old target, never a redefinition of the measured state. Score absolute tracking error
including that bias. The explicit base increment uses world_offset on the measured mount.
