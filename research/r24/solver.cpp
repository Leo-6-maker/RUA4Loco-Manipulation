// Offline test bench only. Link the installed OCS2 libraries and the original bridge object.
// No transport, policy reconstruction, IK, /clock, command topics or controller edits.
#include <ocs2_ddp/GaussNewtonDDP_MPC.h>
#include <ocs2_mobile_manipulator/MobileManipulatorInterface.h>
#include <ocs2_mpc/MPC_MRT_Interface.h>
#include "wbc_bridge/wbc_bridge_core.hpp"
#include <fstream>
#include <iomanip>

using namespace ocs2;
using namespace wbc_bridge;
using namespace mobile_manipulator;
namespace {
void need(bool ok, const char *reason) {
  if (!ok)
    throw std::runtime_error(reason);
}
struct Bench {
  MobileManipulatorInterface model;
  GaussNewtonDDP_MPC ddp;
  MPC_MRT_Interface mrt;
  WbcBridgeCore bridge;
  std::ofstream targets;
  vector_t reset;
  TargetTrajectories expected;
  int calls = 0;
  Bench(const char *task, const char *lib, const char *urdf)
      : model(task, lib, urdf), ddp(model.mpcSettings(), model.ddpSettings(), model.getRollout(),
                                    model.getOptimalControlProblem(), model.getInitializer()),
        mrt(ddp), bridge(mrt, model.getManipulatorModelInfo(), BridgeConfig{}),
        targets("targets.csv") {
    need(model.getManipulatorModelInfo().stateDim == 12, "profile");
    need(model.mpcSettings().mpcDesiredFrequency_ == 100, "expected 100 Hz");
    ddp.getSolverPtr()->setReferenceManager(model.getReferenceManagerPtr());
    mrt.initRollout(&model.getRollout());
    bridge.SetMode(CMD_MODE_POSE_ONLY);
    bridge.Reset();
    targets << "time,x,y,z,qx,qy,qz,qw\n" << std::setprecision(17);
  }
  void bind(double t, const double *anchor, const double *step) {
    const bool first = reset.size() == 0;
    const bool cancel = !first && step[3] == 2;
    if (first)
      reset = Eigen::Map<const vector_t>(anchor, 7);
    else {
      need(calls < 9 && Eigen::Map<const vector_t>(step, 3).norm() <= 10, "binding");
      if (calls) {
        if (cancel) {
          // Replace the unconsumed suffix by a stationary reference at the
          // current interpolation point. No reset, mode switch or measured re-anchor.
          need(expected.timeTrajectory.size() == 51 && t < expected.timeTrajectory.back() &&
                   t > expected.timeTrajectory.front(),
               "no active path");
          const double x = (t - expected.timeTrajectory.front()) / .05;
          const int i = std::min(49, int(x));
          reset = expected.stateTrajectory.at(i) * (1. - (x - i)) +
                  expected.stateTrajectory.at(i + 1) * (x - i);
        } else {
          need(expected.timeTrajectory.back() + .999999 < t, "still outstanding");
          reset = expected.stateTrajectory.back();
        }
      }
      need(!cancel || calls > 0, "interrupt without predecessor");
      ++calls;
    }
    scalar_array_t times;
    vector_array_t states, inputs;
    for (int i = 0; i <= ((first || cancel) ? 0 : 50); ++i) {
      const double u = i / 50.;
      auto q = reset;
      if (!first)
        for (int i = 0; i < 3; ++i)
          q[i] += step[i] * 0.001 * u * u * u * (10 + u * (-15 + 6 * u));
      times.push_back(t + i * 0.05);
      states.push_back(q);
      inputs.push_back(vector_t::Zero(12));
      targets << times.back();
      for (int k = 0; k < 7; ++k)
        targets << "," << q[k];
      targets << "\n";
    }
    targets.flush();
    expected = TargetTrajectories(times, states, inputs);
    if (first)
      mrt.resetMpcNode(expected);
    else
      mrt.getReferenceManager().setTargetTrajectories(expected);
  }
  void tick(double t, const double *s, const double *anchor, const double *step, double *out) {
    StateMsg x{};
    for (int i = 0; i < 3; ++i)
      x.base_pos_world[i] = s[64 + i];
    for (int i = 0; i < 4; ++i)
      x.base_quat_wxyz[i] = s[54 + i];
    for (int i = 0; i < 6; ++i) {
      x.arm_q[i] = s[12 + i];
      x.arm_dq[i] = s[30 + i];
    }
    auto obs = bridge.ToObservation(x, t, 0.);
    if (anchor)
      bind(t, anchor, step);
    mrt.setCurrentObservation(obs);
    if (anchor || t - mrt.getCommand().mpcInitObservation_.time >= .00999) {
      mrt.advanceMpc();
      need(mrt.initialPolicyReceived() && mrt.updatePolicy(), "no fresh policy");
    }
    const auto &cmd = mrt.getCommand();
    const auto &target = cmd.mpcTargetTrajectories_;
    need(t >= cmd.mpcInitObservation_.time && t - cmd.mpcInitObservation_.time < .006001 &&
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
    out[19] = target.timeTrajectory.size();
    out[20] = target.timeTrajectory[0];
    out[21] = mrt.getPolicy().timeTrajectory_.back();
    for (int i = 0; i < 7; ++i)
      out[22 + i] = target.stateTrajectory.back()[i];
    for (int i = 0; i < 12; ++i)
      out[29 + i] = obs.state[i];
    for (int i = 0; i < 41; ++i)
      need(std::isfinite(out[i]), "invalid MPC output");
  }
};
} // namespace
void *make_solver(const char *task, const char *lib, const char *urdf) {
  return new Bench(task, lib, urdf);
}
void solve(void *b, double t, const double *s, const double *anchor, const double *step,
           double *out) {
  static_cast<Bench *>(b)->tick(t, s, anchor, step, out);
}
void finish_solver(void *b) { delete static_cast<Bench *>(b); }

void enter_full(void *b) { static_cast<Bench *>(b)->bridge.SetMode(CMD_MODE_FULL); }
