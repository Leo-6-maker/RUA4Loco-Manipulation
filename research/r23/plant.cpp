// Controlled numerical copy. Never open a ROS graph, viewer, device, or external command port.
// Sensor -> original FSM and actor SDK -> original bridge and DDP -> measured actuator force.
#include "rl_sdk.hpp"
#include "fsm_go2_x5.hpp"
#include <mujoco/mujoco.h>
#include <iomanip>
#include <filesystem>
#include <chrono>

void *make_solver(const char *, const char *, const char *);
void solve(void *, double, const double *, const double *, const double *, double *);
void enter_full(void *);
void finish_solver(void *);

using Vec = std::vector<float>;
void check(bool pass, const char *why) {
  if (!pass)
    throw std::runtime_error(why);
}
struct Dog final : RL {
  std::vector<int> indices;
  Vec p, d;
  const double *sensors = nullptr;
  double *motors = nullptr;
  Dog() {
    robot_name = "go2_x5";
    ReadYaml(robot_name, "base.yaml");
    auto state = FSMManager::GetInstance().CreateFSM(robot_name, this);
    check(bool(state), "FSM");
    fsm = *state;
    check(params.Get<int>("num_of_dofs") == 18 && params.Get<int>("decimation") == 4 &&
              params.Get<float>("dt") == 0.005f,
          "timing");
    InitJointNum(18);
    InitOutputs();
    InitControl();
    indices = params.Get<std::vector<int>>("joint_mapping");
    p = params.Get<Vec>("fixed_kp");
    d = params.Get<Vec>("fixed_kd");
  }
  void GetState(RobotState<float> *state) override {
    auto &q = state->imu.quaternion;
    std::copy_n(sensors + 54, 4, q.begin());
    std::copy_n(sensors + 58, 3, state->imu.gyroscope.begin());
    std::copy_n(sensors + 64, 3, state->base.position.begin());
    state->base.lin_vel = QuatRotateInverse(q, Vec(sensors + 67, sensors + 70));
    for (int j = 0; j < 18; j++) {
      const auto i = indices.at(j);
      state->motor_state.q[j] = sensors[i];
      state->motor_state.dq[j] = sensors[18 + i];
      state->motor_state.tau_est[j] = sensors[36 + i];
    }
  }
  Vec Forward() override {
    history_obs_buf.insert(ComputeObservation());
    history_obs = history_obs_buf.get_obs_vec(params.Get<std::vector<int>>("observations_history"));
    check(history_obs.size() == 2640, "RL history");
    auto action = model->forward({history_obs});
    check(action.size() == 12, "actor shape");
    return clamp(action, params.Get<Vec>("clip_actions_lower"),
                 params.Get<Vec>("clip_actions_upper"));
  }
  void infer() {
    check(rl_init_done && !params.Get<bool>("native_mrt", false), "RL state");
    ++episode_length_buf;
    obs.base_quat = robot_state.imu.quaternion;
    obs.ang_vel = robot_state.imu.gyroscope;
    obs.lin_vel = robot_state.base.lin_vel;
    obs.base_height = {robot_state.base.position[2]};
    obs.commands = {control.x, control.y, control.yaw};
    obs.dof_pos = robot_state.motor_state.q;
    obs.dof_vel = robot_state.motor_state.dq;
    obs.actions = Forward();
    obs.actions.resize(18, 0);
    ComputeOutput(obs.actions, output_dof_pos, output_dof_vel, output_dof_tau);
    output_dof_pos_queue.push(output_dof_pos);
    output_dof_vel_queue.push(output_dof_vel);
  }
  void SetCommand(const RobotCommand<float> *cmd) override {
    auto &c = cmd->motor_command;
    for (int j = 0; j < 18; j++) {
      const auto i = indices.at(j);
      motors[i] =
          c.tau[j] + c.kp[j] * (c.q[j] - sensors[i]) + c.kd[j] * (c.dq[j] - sensors[18 + i]);
      check(std::isfinite(motors[i]), "PD");
    }
  }
  void apply(int mode, double *u, bool full) {
    auto &c = robot_command.motor_command;
    check(!HasExternalArmTarget(), "other owner");
    for (int i = 12; i < 18; ++i) {
      c.kp[i] = mode ? p[i] : 0;
      c.kd[i] = mode ? d[i] : 0;
      c.tau[i] = 0;
      c.q[i] = mode == 2 ? float(u[i - 12]) : 0.f;
      c.dq[i] = mode == 2 ? float(u[i - 6]) : 0.f;
    }
    // Like the original OCS2 mode, leave the base entirely under the standing policy.
    if (full) {
      std::array<float, 6> base;
      std::copy_n(u + 12, 6, base.begin());
      ApplyExternalBaseCommand(base);
    }
    control.ClearInput();
    SetCommand(&robot_command);
  }
};
using Timer = std::chrono::steady_clock;
int main(int argc, char **argv) try {
  check(argc == 14 && std::getenv("R23_NUMERIC_ONLY") && !std::filesystem::exists("/dev/input"),
        "private replica only");
  const int phase = std::stoi(argv[5]), axis = std::stoi(argv[6]), mm = std::stoi(argv[7]),
            shift = std::stoi(argv[8]);
  check(phase >= 0 && phase < 4 && axis >= -1 && axis < 3 && abs(mm) <= 10 && abs(shift) <= 40,
        "design");
  const bool warm = std::stoi(argv[9]) == 1;
  double step[3] = {std::stod(argv[10]), std::stod(argv[11]), std::stod(argv[12])};
  if (axis >= 0)
    step[axis] += mm;
  check(mju_norm3(step) <= 10 && (axis >= 0 || mju_norm3(step) == 0), "step limit");
  int chain = std::stoi(argv[13]);
  check(chain >= 0 && chain <= 3 && (!warm || !chain), "protocol");
  double gain[9]{}, expected[3]{};
  int observations = 0;
  if (chain == 3) {
    std::ifstream file("../gain.txt");
    for (double &g : gain)
      check(bool(file >> g) && std::isfinite(g), "frozen response");
  }
  char err[1024] = {};
  auto *m = mj_loadXML(argv[1], nullptr, err, sizeof(err));
  check(m, err);
  check(mj_version() == 327 && m->nq == 27 && m->nv == 26 && m->nu == 20 && m->nsensordata == 72 &&
            m->opt.timestep == .002 && !m->opt.disableflags,
        "model");
  auto *data = mj_makeData(m);
  mj_forward(m, data);
  int ee = mj_name2id(m, mjOBJ_SITE, "x5_ee");
  check(ee >= 0, "TCP");
  Dog dog;
  auto *api = make_solver(argv[2], argv[3], argv[4]);
  std::ofstream f("states.bin", std::ios::binary), ticks("ticks.bin", std::ios::binary);
  std::ofstream events("markers.csv");
  events << "step,cycle,event\n";
  double u[41] = {}, b0[3] = {}, ref[7] = {}, low = 1, high = 0;
  bool full = false;
  int seq = 0, drive = 0, mode = 0;
  const int entry = 1300 + shift, B = entry + 200 + (warm ? 400 : 0), send = B + 800;
  const int cycles = send + 720 + (chain ? 700 : 0);
  for (int k = 0; k < (cycles * 5) / 2; k++) {
    check(std::abs(data->time - k * .002) < 1e-8, "time");
    double *s = data->sensordata;
    const auto xyz = data->site_xpos + 3 * ee;
    double *rv = data->site_xmat + 9 * ee;
    const bool fire = k == ((drive * 5) / 2);
    auto event = [&](const char *e) { events << k << "," << drive << "," << e << std::endl; };
    int feet = 0, other = 0;
    for (int j = 0; j < data->ncon; j++) {
      auto g = data->contact[j].geom;
      int a = std::min(g[0], g[1]), b = std::max(g[0], g[1]);
      if (a == 0 && b >= 20 && b <= 56 && (b - 20) % 12 == 0)
        feet |= 1 << ((b - 20) / 12);
      else
        ++other;
    }
    for (auto &warning : data->warning)
      check(warning.number == 0, "MuJoCo warning");
    if (mode == 2 || (fire && drive == entry)) {
      check(feet == 15 && !other, "support or contact");
      check(s[66] > .15 && s[66] < .50, "height");
    }
    if (fire) {
      dog.sensors = s;
      dog.motors = data->ctrl;
      dog.GetState(&dog.robot_state);
      if (drive == 40 || drive == 680) {
        dog.control.SetKeyboard(drive == 40 ? Input::Keyboard::Num0 : Input::Keyboard::Num1);
        event(drive == 40 ? "getup" : "locomotion");
      }
      dog.StateController(&dog.robot_state, &dog.robot_command);
      if (drive >= 690)
        check(dog.rl_init_done &&
                  dog.fsm.current_state_->GetStateName() == "RLFSMStateRLLocomotion",
              "FSM left locomotion");
      if (drive == 780) {
        mode = 1;
        event("HOME");
      }
      if (drive == entry) {
        check(dog.episode_length_buf > 100, "actor progress");
        mode = 2;
        event("reset_OCS2");
        std::copy_n(xyz, 3, ref);
        double q[4];
        mju_mat2Quat(q, rv);
        for (int i = 0; i < 4; ++i)
          ref[i + 3] = q[(i + 1) % 4];
      }
      if (warm && drive == entry + 400) {
        enter_full(api);
        full = true;
        event("OCS2_to_WBC");
      }
      if (drive == B) {
        std::copy_n(xyz, 3, b0);
        event("B");
      }
      if (drive >= B && drive <= send) {
        low = std::min(low, s[66]);
        high = std::max(high, s[66]);
        check(high - low <= .03 && mju_dist3(xyz, b0) <= .03, "B envelope");
      }
      double ns = 0;
      if (mode == 2) {
        if (drive == send)
          event(axis < 0 ? "no_request" : "bind_once");
        bool install = drive == entry || (drive == send && axis >= 0);
        if (chain >= 2 && drive == send) {
          std::copy_n(xyz, 3, expected);
          expected[2] += std::copysign(.005, step[2]);
        }
        if (chain >= 2 && drive >= send + 500 && drive <= send + 700) {
          check(mju_dist3(expected, xyz) <= .0005, "first relative hold not resolved");
          ++observations;
          if (drive == send + 700) {
            check(observations == 201 && seq == 1700, "incomplete first segment");
            if (chain == 3) {
              double residual[3], correction[3];
              mju_sub3(residual, expected, xyz);
              mju_mulMatVec3(correction, gain, residual);
              mju_addToScl3(step, correction, 1000.);
            }
            check(mju_norm3(step) <= 10, "step envelope");
            event("verified_hold_then_next");
            install = true;
          }
        }
        auto t = Timer::now();
        solve(api, data->time, s, install ? ref : nullptr, step, u);
        ns = std::chrono::duration<double, std::nano>(Timer::now() - t).count();
        check(ns <= 100000000, "overdue solve");
        ++seq;
      }
      dog.apply(mode, u, full);
      if (dog.rl_init_done && drive % 4 == phase)
        dog.infer();
      double rec[46] = {double(k), double(drive), double(seq), ns, double(dog.episode_length_buf)};
      std::copy_n(u, 41, rec + 5);
      ticks.write((char *)rec, sizeof(rec));
      ++drive;
    }
    double row[134] = {double(k),   data->time,   double(mode),
                       double(seq), double(feet), double(other)};
    mju_copy(row + 6, data->qpos, 27);
    mju_copy(row + 33, data->qvel, 26);
    mju_copy(row + 59, data->ctrl, 20);
    mju_copy(row + 79, s + 12, 6);
    mju_copy(row + 85, s + 30, 6);
    mju_copy(row + 91, xyz, 3);
    mju_copy(row + 94, rv, 9);
    mju_copy(row + 103, s + 64, 3);
    mj_step(m, data);
    mju_copy(row + 106, data->actuator_force, 20);
    mju_copy(row + 126, data->qpos + 19, 8);
    f.write((char *)row, sizeof(row));
    if (k % 100 == 0) {
      f.flush();
      ticks.flush();
    }
    check(f.good() && ticks.good(), "recording");
  }
  check(seq == (cycles - entry), "solver count");
  events << (cycles * 5) / 2 << "," << drive << ",simulation_end" << std::endl;
  finish_solver(api);
  mj_deleteData(data);
  mj_deleteModel(m);
  return 0;
} catch (const std::exception &e) {
  std::cerr << "\nTERMINATED: " << e.what() << "\n";
  return 1;
}
