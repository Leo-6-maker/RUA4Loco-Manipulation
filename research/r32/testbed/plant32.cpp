// R32 closed-loop Go2-X5 MuJoCo 3.2.7 physics plant.
// Uses unchanged frozen RL locomotion policy (N1_s29_175632), frozen OCS2 DDP/MRT,
// frozen WbcBridgeCore, and frozen BENCH/go2_x5.xml robot dynamics.
// Preserves all safety invariants (4-foot support, base height, zero forbidden self-collision,
// MuJoCo warnings, torque limits, 100 ms solve guard, latched HOLD).
#include "rl_sdk.hpp"
#include "fsm_go2_x5.hpp"
#include <mujoco/mujoco.h>
#include <sys/socket.h>
#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

void *make_solver32(const char *, const char *, const char *);
void solve32(void *, double, const double *, const double *, const double *, double *);
void finish_solver32(void *);

using Vec = std::vector<float>;
using Timer = std::chrono::steady_clock;

static void check(bool pass, const char *why) {
  if (!pass) throw std::runtime_error(why);
}

static long now_ns() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(Timer::now().time_since_epoch())
      .count();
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

  void apply(int mode, double *u) {
    auto &c = robot_command.motor_command;
    check(!HasExternalArmTarget(), "other owner");
    for (int i = 12; i < 18; ++i) {
      c.kp[i] = mode ? p[i] : 0;
      c.kd[i] = mode ? d[i] : 0;
      c.tau[i] = 0;
      c.q[i] = mode == 2 ? float(u[i - 12]) : 0.f;
      c.dq[i] = mode == 2 ? float(u[i - 6]) : 0.f;
    }
    control.ClearInput();
    SetCommand(&robot_command);
  }
};

struct WrenchEvent {
  int start_step, end_step;
  int body_id;
  double f[6];
};
struct StaleEvent {
  int start_step, end_step;
};
struct SlipEvent {
  int start_step, end_step;
  double open_m;
};

struct CmdPacket {
  double op, id, version, dx_m, dy_m, dz_m, dur_s, grip_m, token, r1, r2;
};

static bool recv_exact(int fd, void *buf, size_t n) {
  ssize_t got = recv(fd, buf, n, MSG_TRUNC);
  return got == ssize_t(n);
}

static void send_exact(int fd, const void *buf, size_t n) {
  ssize_t sent = send(fd, buf, n, MSG_NOSIGNAL);
  check(sent == ssize_t(n), "socket send failed");
}

int main(int argc, char **argv) try {
  // argv: scene.xml task.info cache_dir urdf phase shift duration_ticks dist_file [init_grip]
  check(argc >= 9 && std::getenv("R32_ISLAND"), "args");
  const int phase = std::stoi(argv[5]);
  const int shift = std::stoi(argv[6]);
  const int duration_ticks = std::stoi(argv[7]);
  const std::string dist_path = argv[8];
  const double init_grip = (argc >= 10) ? std::stod(argv[9]) : 0.0;
  check(phase >= 0 && phase < 4 && std::abs(shift) <= 40 && duration_ticks >= 200 &&
            duration_ticks <= 8000,
        "design bounds");

  const int fd = std::stoi(std::getenv("CHANNEL"));
  const int expected_token = std::stoi(std::getenv("TOKEN"));
  struct timeval tv;
  tv.tv_sec = 5;
  tv.tv_usec = 0;
  setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

  char err[1024] = {};
  auto *m = mj_loadXML(argv[1], nullptr, err, sizeof(err));
  check(m != nullptr, err);
  check(mj_version() == 327 && m->nu == 20 && m->opt.timestep == 0.002 && !m->opt.disableflags,
        "model signature");
  check(m->nq >= 27 && m->nv >= 26 && m->nsensordata >= 72, "robot dims");

  auto *data = mj_makeData(m);
  const int ee_site = mj_name2id(m, mjOBJ_SITE, "x5_ee");
  const int left_pad_geom = mj_name2id(m, mjOBJ_GEOM, "left_surface");
  const int right_pad_geom = mj_name2id(m, mjOBJ_GEOM, "right_surface");
  const int floor_geom = mj_name2id(m, mjOBJ_GEOM, "floor");
  const int table_body = mj_name2id(m, mjOBJ_BODY, "table");
  const int cube_body = mj_name2id(m, mjOBJ_BODY, "target_cube");
  const int cube_joint = mj_name2id(m, mjOBJ_JOINT, "cube_free");
  const int cube_qadr = (cube_joint >= 0) ? m->jnt_qposadr[cube_joint] : -1;
  const int cube_vadr = (cube_joint >= 0) ? m->jnt_dofadr[cube_joint] : -1;
  check(ee_site >= 0 && left_pad_geom >= 0 && right_pad_geom >= 0 && floor_geom == 0,
        "required ids");

  // Classify every geom once: 0=floor, 1=robot_foot, 2=robot_finger_pad, 3=robot_other,
  // 4=table, 5=cube
  std::vector<int> geom_kind(m->ngeom, 3);
  geom_kind[0] = 0;
  for (int g = 1; g < m->ngeom; ++g) {
    int b = m->geom_bodyid[g];
    if (b == table_body && table_body >= 0) {
      geom_kind[g] = 4;
    } else if (b == cube_body && cube_body >= 0) {
      geom_kind[g] = 5;
    } else if (g == left_pad_geom || g == right_pad_geom) {
      geom_kind[g] = 2;
    } else if (g >= 20 && g <= 56 && (g - 20) % 12 == 0) {
      geom_kind[g] = 1;
    } else {
      geom_kind[g] = 3;
    }
  }

  // Parse disturbance schedule (relative to origin_step!)
  std::vector<WrenchEvent> wrenches;
  std::vector<StaleEvent> stales;
  std::vector<SlipEvent> slips;
  bool has_cube_init = false;
  double cube_init_xyz[3] = {};
  if (dist_path != "NONE" && std::filesystem::exists(dist_path)) {
    std::ifstream df(dist_path);
    std::string line;
    while (std::getline(df, line)) {
      if (line.empty() || line[0] == '#') continue;
      std::istringstream iss(line);
      std::string kind;
      iss >> kind;
      if (kind == "WRENCH") {
        WrenchEvent w{};
        std::string bname;
        iss >> w.start_step >> w.end_step >> bname;
        for (int j = 0; j < 6; ++j) iss >> w.f[j];
        w.body_id = mj_name2id(m, mjOBJ_BODY, bname.c_str());
        check(w.body_id > 0, "unknown disturbance body");
        wrenches.push_back(w);
      } else if (kind == "STALE") {
        StaleEvent s{};
        iss >> s.start_step >> s.end_step;
        stales.push_back(s);
      } else if (kind == "GRIP_SLIP") {
        SlipEvent sl{};
        iss >> sl.start_step >> sl.end_step >> sl.open_m;
        slips.push_back(sl);
      } else if (kind == "CUBE_INIT") {
        iss >> cube_init_xyz[0] >> cube_init_xyz[1] >> cube_init_xyz[2];
        has_cube_init = true;
      }
    }
  }

  if (has_cube_init && cube_qadr >= 0) {
    data->qpos[cube_qadr + 0] = cube_init_xyz[0];
    data->qpos[cube_qadr + 1] = cube_init_xyz[1];
    data->qpos[cube_qadr + 2] = cube_init_xyz[2];
  }
  double grip_cmd = std::clamp(init_grip, 0.0, 0.044);
  double grip_target = grip_cmd;
  data->qpos[25] = grip_cmd;
  data->qpos[26] = grip_cmd;
  data->ctrl[18] = grip_cmd;
  data->ctrl[19] = grip_cmd;
  mj_forward(m, data);

  Dog dog;
  auto *api = make_solver32(argv[2], argv[3], argv[4]);

  std::ofstream f_states("states.bin", std::ios::binary);
  std::ofstream f_ticks("ticks.bin", std::ios::binary);
  std::ofstream f_markers("markers.csv");
  std::ofstream f_events("events.csv");
  f_markers << "step,cycle,event\n";
  f_events << "tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip\n" << std::setprecision(12);

  double u[32] = {};
  double ref7[7] = {};
  double step_cmd[5] = {};
  double latch[6] = {};
  int seq = 0, drive = 0, mode = 0;
  int epoch = 1, active_cmd_id = 0;
  std::set<int> used_ids;
  double last_solve_ms = 0.0;

  const int entry = 1300 + shift;
  const int B_start = entry + 200;
  const int origin_drive = B_start + 800;  // 1000 cycles = 5.0 s after OCS2 entry
  const int origin_step = (origin_drive * 5) / 2;
  const int total_cycles = origin_drive + 2 * duration_ticks + 120;
  const int total_steps = (total_cycles * 5) / 2;

  double b0[3] = {}, low = 1.0, high = 0.0;
  bool safety_stopped = false;
  std::string stop_reason;
  bool has_cached_obs = false;
  std::array<double, 38> cached_obs{};
  int hold_countdown = -1;

  for (int k = 0; k < total_steps; ++k) {
    check(std::abs(data->time - k * 0.002) < 1e-8, "sim time drift");
    double *s = data->sensordata;
    const double *xyz = data->site_xpos + 3 * ee_site;
    const double *rmat = data->site_xmat + 9 * ee_site;
    const bool fire = (k == ((drive * 5) / 2));
    auto mark = [&](const char *e) { f_markers << k << "," << drive << "," << e << "\n"; };

    // Contact classification
    int feet = 0, self_col = 0, table_col = 0, pad_contacts = 0, obj_support = 0;
    double pad_force_n = 0.0;
    for (int j = 0; j < data->ncon; ++j) {
      int g1 = data->contact[j].geom[0], g2 = data->contact[j].geom[1];
      int k1 = geom_kind[g1], k2 = geom_kind[g2];
      if (k1 > k2) {
        std::swap(g1, g2);
        std::swap(k1, k2);
      }
      if (k1 == 0 && k2 == 1) {
        feet |= 1 << ((g2 - 20) / 12);
      } else if (k1 == 0 && (k2 == 2 || k2 == 3)) {
        ++self_col;
      } else if ((k1 == 1 || k1 == 2 || k1 == 3) && (k2 == 1 || k2 == 2 || k2 == 3)) {
        ++self_col;
      } else if ((k1 == 1 || k1 == 3) && k2 == 4) {
        ++table_col;
      } else if (k1 == 2 && k2 == 5) {
        if (g1 == left_pad_geom) pad_contacts |= 1;
        if (g1 == right_pad_geom) pad_contacts |= 2;
        mjtNum cfrc[6] = {};
        mj_contactForce(m, data, j, cfrc);
        pad_force_n += std::max(0.0, cfrc[0]);
      } else if (k1 == 4 && k2 == 5) {
        obj_support |= 1;
      } else if (k1 == 0 && k2 == 5) {
        obj_support |= 2;
      }
    }

    for (auto &w : data->warning) {
      if (w.number != 0) {
        safety_stopped = true;
        stop_reason = "mujoco_warning";
      }
    }
    if (!safety_stopped && (mode >= 2 || (fire && drive == entry))) {
      if (feet != 15) {
        safety_stopped = true;
        stop_reason = "lost_foot_support";
      } else if (self_col > 0) {
        safety_stopped = true;
        stop_reason = "self_collision";
      } else if (table_col > 0) {
        safety_stopped = true;
        stop_reason = "table_collision";
      } else if (!(s[66] > 0.15 && s[66] < 0.50)) {
        safety_stopped = true;
        stop_reason = "base_height_violation";
      }
    }

    if (safety_stopped) {
      mark(("SAFETY_STOP:" + stop_reason).c_str());
      f_events << (k - origin_step) / 5 << "," << k << "," << data->time << "," << now_ns()
               << ",safety_stop:" << stop_reason << ",0," << epoch << ",0,0,0,0,0\n";
      // Send final safety_stop frame so client exits cleanly if active
      if (k >= origin_step) {
        std::array<double, 38> msg{};
        msg[0] = double((k - origin_step) / 5);
        msg[1] = data->time;
        msg[2] = data->time;
        msg[3] = double(now_ns());
        msg[4] = double(mode);
        msg[5] = double(epoch);
        msg[6] = double(active_cmd_id);
        msg[28] = double(feet);
        msg[29] = 1.0;
        send(fd, msg.data(), sizeof(msg), MSG_NOSIGNAL);
      }
      break;
    }

    const int rel_step = k - origin_step;

    // Apply scheduled Newtonian physical disturbances
    std::fill_n(data->xfrc_applied, 6 * m->nbody, 0.0);
    int dist_flags = 0;
    for (const auto &w : wrenches) {
      if (rel_step >= w.start_step && rel_step < w.end_step) {
        for (int j = 0; j < 6; ++j) data->xfrc_applied[6 * w.body_id + j] += w.f[j];
        dist_flags |= 1;
      }
    }
    bool stale_now = false;
    for (const auto &st : stales) {
      if (rel_step >= st.start_step && rel_step < st.end_step) {
        stale_now = true;
        dist_flags |= 2;
      }
    }
    bool slip_now = false;
    double slip_width = grip_target;
    for (const auto &sl : slips) {
      if (rel_step >= sl.start_step && rel_step < sl.end_step) {
        slip_now = true;
        slip_width = sl.open_m;
        dist_flags |= 4;
      }
    }

    if (fire) {
      dog.sensors = s;
      dog.motors = data->ctrl;
      dog.GetState(&dog.robot_state);
      if (drive == 40 || drive == 680) {
        dog.control.SetKeyboard(drive == 40 ? Input::Keyboard::Num0 : Input::Keyboard::Num1);
        mark(drive == 40 ? "getup" : "locomotion");
      }
      dog.StateController(&dog.robot_state, &dog.robot_command);
      if (drive >= 690)
        check(dog.rl_init_done &&
                  dog.fsm.current_state_->GetStateName() == "RLFSMStateRLLocomotion",
              "FSM left locomotion");
      if (drive == 780) {
        mode = 1;
        mark("HOME");
      }
      if (drive == entry) {
        check(dog.episode_length_buf > 100, "actor progress");
        mode = 2;
        mark("reset_OCS2");
        std::copy_n(xyz, 3, ref7);
        double q[4];
        mju_mat2Quat(q, rmat);
        for (int i = 0; i < 4; ++i) ref7[i + 3] = q[(i + 1) % 4];
      }
      if (drive == B_start) {
        low = 1.0;
        high = 0.0;
        std::copy_n(xyz, 3, b0);
        mark("B");
      }
      if (drive >= B_start && drive <= origin_drive) {
        low = std::min(low, s[66]);
        high = std::max(high, s[66]);
        check(high - low <= 0.03 && mju_dist3(xyz, b0) <= 0.03, "B envelope");
      }

      bool install = (drive == entry);
      if (drive == entry) {
        std::fill_n(step_cmd, 5, 0.0);
      }

      // 100 Hz synchronous Harness IPC once past origin_drive
      if (drive >= origin_drive && (drive - origin_drive) % 2 == 0) {
        const int tick = (drive - origin_drive) / 2;
        if (tick == 0) mark("origin");

        // Build fresh observation frame
        double ee_q_wxyz[4];
        mju_mat2Quat(ee_q_wxyz, rmat);
        std::array<double, 38> fresh{};
        fresh[0] = double(tick);
        fresh[1] = data->time;
        fresh[2] = data->time;
        fresh[3] = double(now_ns());
        fresh[4] = double(mode);
        fresh[5] = double(epoch);
        fresh[6] = double(active_cmd_id);
        fresh[7] = (mode == 2 && u[19] > 1.5 && data->time < u[21] - 1e-6) ? 1.0 : 0.0;
        for (int j = 0; j < 3; ++j) fresh[8 + j] = xyz[j];
        fresh[11] = ee_q_wxyz[1];
        fresh[12] = ee_q_wxyz[2];
        fresh[13] = ee_q_wxyz[3];
        fresh[14] = ee_q_wxyz[0];
        for (int j = 0; j < 3; ++j) fresh[15 + j] = data->qpos[j];
        for (int j = 0; j < 6; ++j) fresh[18 + j] = s[12 + j];
        fresh[24] = data->qpos[25];
        fresh[25] = data->qpos[26];
        fresh[26] = data->actuator_force[18];
        fresh[27] = data->actuator_force[19];
        fresh[28] = double(feet);
        fresh[29] = 0.0;
        if (cube_qadr >= 0) {
          for (int j = 0; j < 3; ++j) fresh[30 + j] = data->qpos[cube_qadr + j];
          for (int j = 0; j < 3; ++j) fresh[33 + j] = data->qvel[cube_vadr + j];
          fresh[36] = double(pad_contacts);
          fresh[37] = double(obj_support);
        }

        std::array<double, 38> out_msg = fresh;
        if (stale_now && has_cached_obs) {
          out_msg = cached_obs;
          // Keep current tick, current sim_time, mono_ns, mode, epoch fresh;
          // obs_sim_time ([2]) and all sensor measurements remain frozen at the stale snapshot!
          out_msg[0] = double(tick);
          out_msg[1] = data->time;
          out_msg[3] = double(now_ns());
          out_msg[4] = double(mode);
          out_msg[5] = double(epoch);
          out_msg[6] = double(active_cmd_id);
          out_msg[7] = fresh[7];
        } else {
          cached_obs = fresh;
          has_cached_obs = true;
        }

        send_exact(fd, out_msg.data(), sizeof(out_msg));
        CmdPacket pkt{};
        if (!recv_exact(fd, &pkt, sizeof(pkt))) {
          mark("agent_disconnected");
          break;
        }
        int op = int(std::llround(pkt.op));
        if (op != 0) {
          const int cid = int(std::llround(pkt.id));
          const int cver = int(std::llround(pkt.version));
          const int ctok = int(std::llround(pkt.token));
          const bool finite_ok = std::isfinite(pkt.dx_m) && std::isfinite(pkt.dy_m) &&
                                 std::isfinite(pkt.dz_m) && std::isfinite(pkt.dur_s) &&
                                 std::isfinite(pkt.grip_m);
          if (!finite_ok || ctok != expected_token || mode != 2 || cver != epoch) {
            f_events << tick << "," << k << "," << data->time << "," << now_ns()
                     << ",wrong_generation," << cid << "," << epoch << "," << pkt.dx_m << ","
                     << pkt.dy_m << "," << pkt.dz_m << "," << pkt.dur_s << "," << pkt.grip_m << "\n";
          } else if (used_ids.count(cid)) {
            f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",replayed,"
                     << cid << "," << epoch << ",0,0,0,0,0\n";
          } else {
            used_ids.insert(cid);
            if (op == 4) {  // RELEASE -> HOLD
              ++epoch;
              mode = 3;
              for (int j = 0; j < 6; ++j) latch[j] = dog.robot_state.motor_state.q[12 + j];
              hold_countdown = 120;  // record 0.24s post-HOLD settling
              mark("HOLD");
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",release,"
                       << cid << "," << epoch << ",0,0,0,0,0\n";
            } else if (op == 2) {  // CANCEL -> active cancel_and_hold without limp HOLD
              ++epoch;
              step_cmd[0] = step_cmd[1] = step_cmd[2] = 0.0;
              step_cmd[3] = 2.0;
              step_cmd[4] = 0.0;
              install = true;
              mark("cancel");
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",cancel,"
                       << cid << "," << epoch << ",0,0,0,0,0\n";
            } else if (op == 3) {  // GRIP
              grip_target = std::clamp(pkt.grip_m, 0.0, 0.044);
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",grip,"
                       << cid << "," << epoch << ",0,0,0,0," << grip_target << "\n";
            } else if (op == 1) {  // MOVE
              const double sn =
                  std::sqrt(pkt.dx_m * pkt.dx_m + pkt.dy_m * pkt.dy_m + pkt.dz_m * pkt.dz_m);
              const bool busy = (u[19] > 1.5 && data->time < u[21] - 1e-6);
              if (busy) {
                f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",busy,"
                         << cid << "," << epoch << "," << pkt.dx_m << "," << pkt.dy_m << ","
                         << pkt.dz_m << "," << pkt.dur_s << ",0\n";
              } else if (sn > 0.300001 || pkt.dur_s < 0.4 || pkt.dur_s > 4.0) {
                f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",outside,"
                         << cid << "," << epoch << "," << pkt.dx_m << "," << pkt.dy_m << ","
                         << pkt.dz_m << "," << pkt.dur_s << ",0\n";
              } else {
                step_cmd[0] = pkt.dx_m;
                step_cmd[1] = pkt.dy_m;
                step_cmd[2] = pkt.dz_m;
                step_cmd[3] = 1.0;
                step_cmd[4] = pkt.dur_s;
                install = true;
                active_cmd_id = cid;
                mark("intent");
                f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",submit,"
                         << cid << "," << epoch << "," << pkt.dx_m << "," << pkt.dy_m << ","
                         << pkt.dz_m << "," << pkt.dur_s << "," << grip_target << "\n";
              }
            }
          }
        }
      }

      double ns = 0.0;
      if (mode == 2) {
        auto t0 = Timer::now();
        solve32(api, data->time, s, install ? ref7 : nullptr, step_cmd, u);
        ns = std::chrono::duration<double, std::nano>(Timer::now() - t0).count();
        last_solve_ms = ns * 1e-6;
        if (ns > 100000000.0) {
          safety_stopped = true;
          stop_reason = "overdue_solve";
          mark("SAFETY_STOP:overdue_solve");
          break;
        }
        ++seq;
        dog.apply(mode, u);
      } else if (mode == 3) {
        double hold_u[32] = {};
        std::copy_n(latch, 6, hold_u);
        dog.apply(2, hold_u);
      } else {
        dog.apply(mode, u);
      }
      if (dog.rl_init_done && drive % 4 == phase) dog.infer();

      // Write 5 ms control tick record (24 doubles)
      double trec[24] = {double(k), double(drive), double(seq), ns,
                         double(dog.episode_length_buf), u[18], u[19], u[20], u[21],
                         u[22], u[23], u[24]};
      for (int j = 0; j < 6; ++j) trec[12 + j] = u[j];
      for (int j = 0; j < 6; ++j) trec[18 + j] = u[6 + j];
      f_ticks.write(reinterpret_cast<char *>(trec), sizeof(trec));
      ++drive;
    }

    // Rate-limited gripper actuation (smoothly tracks grip_target or slip_width)
    const double eff_grip_target = slip_now ? slip_width : grip_target;
    const double max_dg = 0.14 * 0.002;  // 0.14 m/s max finger speed
    const double dg = std::clamp(eff_grip_target - grip_cmd, -max_dg, max_dg);
    grip_cmd = std::clamp(grip_cmd + dg, 0.0, 0.044);
    data->ctrl[18] = grip_cmd;
    data->ctrl[19] = grip_cmd;

    // Record 2 ms ground-truth state row (64 doubles)
    double row[64] = {};
    row[0] = double(k);
    row[1] = data->time;
    row[2] = double(mode);
    row[3] = double(seq);
    row[4] = double(feet);
    row[5] = double(self_col);
    row[6] = double(table_col);
    row[7] = double(dist_flags);
    mju_copy(row + 8, data->qpos, 3);
    mju_copy(row + 11, data->qpos + 3, 4);
    mju_copy(row + 15, xyz, 3);
    mju_copy(row + 18, rmat, 9);
    mju_copy(row + 27, s + 12, 6);
    mju_copy(row + 33, s + 30, 6);
    if (cube_qadr >= 0) {
      mju_copy(row + 49, data->qpos + cube_qadr, 3);
      mju_copy(row + 52, data->qpos + cube_qadr + 3, 4);
      mju_copy(row + 56, data->qvel + cube_vadr, 3);
    }
    row[59] = double(pad_contacts);
    row[60] = pad_force_n;
    row[61] = double(obj_support);
    row[62] = u[24];
    row[63] = last_solve_ms;

    mj_step(m, data);
    mju_copy(row + 39, data->actuator_force + 12, 6);
    row[45] = data->qpos[25];
    row[46] = data->qpos[26];
    row[47] = data->actuator_force[18];
    row[48] = data->actuator_force[19];
    f_states.write(reinterpret_cast<char *>(row), sizeof(row));

    if (hold_countdown > 0) {
      --hold_countdown;
      if (hold_countdown == 0) break;
    }
  }

  f_markers << "END," << drive << ",simulation_end\n";
  f_states.flush();
  f_ticks.flush();
  f_markers.flush();
  f_events.flush();
  finish_solver32(api);
  mj_deleteData(data);
  mj_deleteModel(m);
  return safety_stopped ? 2 : 0;
} catch (const std::exception &e) {
  std::cerr << "\nTERMINATED: " << e.what() << "\n";
  return 1;
}
