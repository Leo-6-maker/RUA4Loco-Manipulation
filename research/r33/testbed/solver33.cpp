// R33 frozen OCS2 DDP/MRT + WbcBridgeCore wrapper for mobile loco-manipulation.
// Links unchanged frozen controller libraries, task_floating.info, and URDF.
// Extends solver32.cpp with mode_flag=3 (body-locked world-level carry tracking at 100 Hz).
#include <ocs2_ddp/GaussNewtonDDP_MPC.h>
#include <ocs2_mobile_manipulator/MobileManipulatorInterface.h>
#include <ocs2_mpc/MPC_MRT_Interface.h>
#include "wbc_bridge/wbc_bridge_core.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <stdexcept>
#include <string>

using namespace ocs2;
using namespace ocs2::mobile_manipulator;
using namespace wbc_bridge;

namespace {
void need(bool ok, const char *why) {
  if (!ok) throw std::runtime_error(why);
}

struct Bench33 {
  MobileManipulatorInterface model;
  GaussNewtonDDP_MPC ddp;
  MPC_MRT_Interface mrt;
  WbcBridgeCore bridge;
  TargetTrajectories expected;
  vector_t anchor_pose;
  std::ofstream targets{"targets.csv"};
  int calls = 0;

  Bench33(const char *task, const char *lib, const char *urdf)
      : model(task, lib, urdf),
        ddp(model.mpcSettings(), model.ddpSettings(), model.getRollout(),
            model.getOptimalControlProblem(), model.getInitializer()),
        mrt(ddp),
        bridge(mrt, model.getManipulatorModelInfo(), BridgeConfig{}) {
    need(model.getManipulatorModelInfo().stateDim == 12 &&
             model.getManipulatorModelInfo().inputDim == 12,
         "profile");
    need(model.mpcSettings().mpcDesiredFrequency_ == 100, "expected 100 Hz");
    ddp.getSolverPtr()->setReferenceManager(model.getReferenceManagerPtr());
    mrt.initRollout(&model.getRollout());
    bridge.SetMode(CMD_MODE_POSE_ONLY);
    bridge.Reset();
    targets << "time,x,y,z,qx,qy,qz,qw\n" << std::setprecision(17);
  }

  vector_t current_interp(double t) const {
    if (expected.timeTrajectory.size() <= 1 || t >= expected.timeTrajectory.back()) {
      return expected.stateTrajectory.back();
    }
    if (t <= expected.timeTrajectory.front()) {
      return expected.stateTrajectory.front();
    }
    const auto &ts = expected.timeTrajectory;
    const auto it = std::upper_bound(ts.begin(), ts.end(), t);
    const size_t idx = std::max<size_t>(1, size_t(it - ts.begin())) - 1;
    const double t0 = ts[idx], t1 = ts[idx + 1];
    const double frac = (t1 > t0) ? std::clamp((t - t0) / (t1 - t0), 0.0, 1.0) : 0.0;
    return expected.stateTrajectory[idx] * (1.0 - frac) + expected.stateTrajectory[idx + 1] * frac;
  }

  // step_cmd: [dx_m, dy_m, dz_m, mode_flag, duration_s]
  // mode_flag: 0 = initial bind (uses anchor7),
  //            1 = smooth 3D quintic spline from current ref,
  //            2 = active cancel-and-hold at current interpolation point,
  //            3 = body-locked world-level carry track (updates anchor7 at 100 Hz during walk)
  void bind(double t, const double *anchor7, const double *step_cmd) {
    const bool first = (anchor_pose.size() == 0);
    const int flag = first ? 0 : int(std::llround(step_cmd[3]));
    const bool cancel = (!first && flag == 2);
    const bool carry_track = (!first && flag == 3);

    if (first || carry_track) {
      anchor_pose = Eigen::Map<const vector_t>(anchor7, 7);
    } else {
      const double step_norm = Eigen::Map<const vector_t>(step_cmd, 3).norm();
      need(calls < 400 && step_norm <= 0.35, "binding step norm or call limit");
      anchor_pose = current_interp(t);
      ++calls;
    }

    scalar_array_t times;
    vector_array_t states, inputs;
    const int n_seg = (first || cancel || carry_track) ? 0 : 50;
    const double dur = (n_seg > 0) ? std::clamp(step_cmd[4], 0.4, 4.0) : 0.0;

    for (int i = 0; i <= n_seg; ++i) {
      const double u = (n_seg > 0) ? double(i) / double(n_seg) : 0.0;
      auto q = anchor_pose;
      if (n_seg > 0) {
        const double poly = u * u * u * (10.0 + u * (-15.0 + 6.0 * u));
        for (int j = 0; j < 3; ++j) {
          q[j] += step_cmd[j] * poly;
        }
      }
      times.push_back(t + dur * u);
      states.push_back(q);
      inputs.push_back(vector_t::Zero(12));
      if (!carry_track) {
        targets << times.back();
        for (int k = 0; k < 7; ++k) targets << "," << q[k];
        targets << "\n";
      }
    }
    if (!carry_track) targets.flush();
    expected = TargetTrajectories(times, states, inputs);
    if (first) {
      mrt.resetMpcNode(expected);
    } else {
      mrt.getReferenceManager().setTargetTrajectories(expected);
    }
  }

  void tick(double t, const double *s, const double *anchor7, const double *step_cmd, double *out) {
    StateMsg x{};
    for (int i = 0; i < 3; ++i) x.base_pos_world[i] = s[64 + i];
    for (int i = 0; i < 4; ++i) x.base_quat_wxyz[i] = s[54 + i];
    for (int i = 0; i < 6; ++i) {
      x.arm_q[i] = s[12 + i];
      x.arm_dq[i] = s[30 + i];
    }
    auto obs = bridge.ToObservation(x, t, 0.0);
    const bool first = (anchor_pose.size() == 0);
    const bool carry_track =
        (!first && anchor7 != nullptr && step_cmd != nullptr && int(std::llround(step_cmd[3])) == 3);
    const bool due_100hz = first || (t - mrt.getCommand().mpcInitObservation_.time >= 0.00999);
    const bool need_mpc = (anchor7 != nullptr && !carry_track) || due_100hz;

    if (anchor7 != nullptr && (!carry_track || due_100hz)) {
      bind(t, anchor7, step_cmd);
    }
    mrt.setCurrentObservation(obs);
    if (need_mpc) {
      mrt.advanceMpc();
      need(mrt.initialPolicyReceived() && mrt.updatePolicy(), "no fresh policy");
    }
    const auto &cmd = mrt.getCommand();
    const auto &target = cmd.mpcTargetTrajectories_;
    need(t >= cmd.mpcInitObservation_.time && t - cmd.mpcInitObservation_.time < 0.006001 &&
             target.timeTrajectory == expected.timeTrajectory,
         "solver generation");
    need(target.stateTrajectory == expected.stateTrajectory &&
             target.inputTrajectory == expected.inputTrajectory,
         "solver target");
    CmdMsg u{};
    need(bridge.Evaluate(obs, u) && u.solver_ok && bridge.ArmClampCount() == 0, "bridge failure");
    for (int i = 0; i < 6; ++i) {
      out[i] = u.arm_q_cmd[i];
      out[6 + i] = u.arm_dq_cmd[i];
    }
    out[12] = u.base_lin_vel_body_xy[0];
    out[13] = u.base_lin_vel_body_xy[1];
    out[14] = u.base_ang_vel_body_z;
    out[15] = u.body_height_cmd;
    out[16] = u.body_pitch_cmd;
    out[17] = u.body_roll_cmd;
    out[18] = cmd.mpcInitObservation_.time;
    out[19] = double(target.timeTrajectory.size());
    out[20] = target.timeTrajectory.front();
    out[21] = target.timeTrajectory.back();
    const vector_t cur = current_interp(t);
    for (int i = 0; i < 7; ++i) out[22 + i] = target.stateTrajectory.back()[i];
    for (int i = 0; i < 3; ++i) out[29 + i] = cur[i];
    for (int i = 0; i < 32; ++i) need(std::isfinite(out[i]), "invalid MPC output");
  }
};
}  // namespace

void *make_solver33(const char *task, const char *lib, const char *urdf) {
  return new Bench33(task, lib, urdf);
}
void solve33(void *p, double t, const double *s, const double *anchor7, const double *step_cmd,
             double *out) {
  static_cast<Bench33 *>(p)->tick(t, s, anchor7, step_cmd, out);
}
void finish_solver33(void *p) { delete static_cast<Bench33 *>(p); }
