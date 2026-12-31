// R33 Mobile Loco-Manipulation Go2-X5 MuJoCo 3.2.7 physics plant.
// Links 100% unchanged frozen RL policy (N1_s29_175632), frozen OCS2 DDP/MRT,
// frozen WbcBridgeCore, and frozen BENCH/go2_x5.xml robot dynamics.
//
// Extensions over plant32.cpp (explicitly locked in PROTOCOL33.md):
//   1. OP_WALK = 5: bounded planar trotting command (vx, vy, wyaw, dur_s) routed directly into
//      frozen rl_sar control.{x, y, yaw} with smooth exponential stop decay (matching fsm_go2_x5.hpp),
//      while OCS2 continuously tracks a yaw-aligned gravity-level carry pose in front of the base.
//   2. Dual-state physical safety invariants:
//      - Trotting state (loco_active): base height [0.18, 0.48], tilt < 28 deg, zero self/table collision,
//        <= 100 ms active solve guard, feet >= 0 (normal trotting swing allowed; fall caught by height/tilt/self_col).
//      - Standing manipulation state (!loco_active && mode >= 2): strict 4-foot support (feet == 15) + all above!
//   3. Event-relative disturbances (ON_EVENT walk_start / release_b / walk_stop_b +offset dur ...):
//      eliminates fixed-time baseline shielding artifacts.
//   4. Optional ASYNC_REALTIME=1 mode for Study III-B real wall-clock asynchronous XR-Harness testing!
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
#include <thread>
#include <vector>

void *make_solver35a(const char *, const char *, const char *);
void solve35a(void *, double, const double *, const double *, const double *, double *);
void finish_solver35a(void *);
void dump_solver35a_state(void *, std::vector<double> &);

using Vec = std::vector<float>;
using Timer = std::chrono::steady_clock;

static void check(bool pass, const char *why) {
  if (!pass) throw std::runtime_error(why);
}

static long now_ns() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(Timer::now().time_since_epoch())
      .count();
}

static double quat_to_yaw(const double *q_wxyz) {
  const double w = q_wxyz[0], x = q_wxyz[1], y = q_wxyz[2], z = q_wxyz[3];
  return std::atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z));
}

static double quat_tilt_deg(const double *q_wxyz) {
  const double w = q_wxyz[0], x = q_wxyz[1], y = q_wxyz[2], z = q_wxyz[3];
  const double r22 = std::clamp(1.0 - 2.0 * (x * x + y * y), -1.0, 1.0);
  return std::acos(r22) * (180.0 / M_PI);
}

static void yaw_to_quat_xyzw(double yaw, double *q_xyzw) {
  q_xyzw[0] = 0.0;
  q_xyzw[1] = 0.0;
  q_xyzw[2] = std::sin(0.5 * yaw);
  q_xyzw[3] = std::cos(0.5 * yaw);
}

static void quat_mul_xyzw(const double *a, const double *b, double *out) {
  const double ax = a[0], ay = a[1], az = a[2], aw = a[3];
  const double bx = b[0], by = b[1], bz = b[2], bw = b[3];
  out[0] = aw * bx + ax * bw + ay * bz - az * by;
  out[1] = aw * by - ax * bz + ay * bw + az * bx;
  out[2] = aw * bz + ax * by - ay * bx + az * bw;
  out[3] = aw * bw - ax * bx - ay * by - az * bz;
}

struct Dog final : RL {
  std::vector<int> indices;
  Vec p, d;
  const double *sensors = nullptr;
  double *motors = nullptr;
  float cmd_vx = 0.0f, cmd_vy = 0.0f, cmd_wyaw = 0.0f;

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
    // Inject bounded planar velocity command directly into frozen RL obs.commands!
    control.x = cmd_vx;
    control.y = cmd_vy;
    control.yaw = cmd_wyaw;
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
    control.x = cmd_vx;
    control.y = cmd_vy;
    control.yaw = cmd_wyaw;
    SetCommand(&robot_command);
  }
};

struct WrenchEvent {
  int start_step, end_step;
  int body_id;
  std::string body_name;
  double f[6];
  std::string trigger_event;  // "" for absolute rel_step, else event name!
  std::string trigger_cause = "scheduled";
  int offset_steps = 0;
  int dur_steps = 0;
  int trigger_rel_step = -1;
  int trigger_abs_step = -1;
  int first_active_abs_step = -1;
  int last_active_abs_step = -1;
  int actual_active_steps = 0;
  double eff_impulse[3] = {0.0, 0.0, 0.0};
  bool armed = false;
};
struct StaleEvent {
  int start_step, end_step;
  std::string trigger_event;
  std::string trigger_cause = "scheduled";
  int offset_steps = 0;
  int dur_steps = 0;
  int trigger_rel_step = -1;
  int trigger_abs_step = -1;
  int first_active_abs_step = -1;
  int last_active_abs_step = -1;
  int actual_active_steps = 0;
  bool armed = false;
};
struct SlipEvent {
  int start_step, end_step;
  double open_m;
  std::string trigger_event;
  std::string trigger_cause = "scheduled";
  int offset_steps = 0;
  int dur_steps = 0;
  int trigger_rel_step = -1;
  int trigger_abs_step = -1;
  int first_active_abs_step = -1;
  int last_active_abs_step = -1;
  int actual_active_steps = 0;
  bool armed = false;
};

struct CmdPacket {
  double op, id, version, v0, v1, v2, dur_s, grip_m, token, r0, r1, r2;
};

static bool recv_exact(int fd, void *buf, size_t n, int flags = 0) {
  ssize_t got = recv(fd, buf, n, MSG_TRUNC | flags);
  return got == ssize_t(n);
}

static void send_exact(int fd, const void *buf, size_t n, int flags = 0) {
  ssize_t sent = send(fd, buf, n, MSG_NOSIGNAL | flags);
  if (!(flags & MSG_DONTWAIT)) check(sent == ssize_t(n), "socket send failed");
}

int main(int argc, char **argv) try {
  // argv: scene.xml task.info cache_dir urdf phase shift duration_ticks dist_file [init_grip]
  check(argc >= 9 && (std::getenv("R35A_ISLAND") || std::getenv("R34_ISLAND")), "args");
  const int phase = std::stoi(argv[5]);
  const int shift = std::stoi(argv[6]);
  const int duration_ticks = std::stoi(argv[7]);
  const std::string dist_path = argv[8];
  const double init_grip = (argc >= 10) ? std::stod(argv[9]) : 0.0;
  const bool async_realtime = (std::getenv("ASYNC_REALTIME") && std::string(std::getenv("ASYNC_REALTIME")) == "1");
  const bool extend_hold = (std::getenv("R35A_EXTEND_HOLD") && std::string(std::getenv("R35A_EXTEND_HOLD")) == "1");
  const int extra_cycles = std::getenv("R35A_EXTRA_CYCLES") ? std::stoi(std::getenv("R35A_EXTRA_CYCLES")) : 0;
  const int freeze_task_tick = std::getenv("R35A_FREEZE_TASK_TICK") ? std::stoi(std::getenv("R35A_FREEZE_TASK_TICK")) : 0;
  const bool prefix_screen_stop = std::getenv("R35A_PREFIX_SCREEN_STOP") && std::string(std::getenv("R35A_PREFIX_SCREEN_STOP")) == "1";
  bool checkpoint_dumped = false;
  const int checkpoint_tick = std::getenv("R35A_CHECKPOINT_TICK") ? std::stoi(std::getenv("R35A_CHECKPOINT_TICK")) : -1;
  bool post_deadline_walk_stopped = false;
  bool post_deadline_arm_cont_marked = false;
  int hold_mark_120_rem = -1;
  check(phase >= 0 && phase < 4 && std::abs(shift) <= 40 && duration_ticks >= 200 &&
            duration_ticks <= 12000,
        "design bounds");

  const int fd = std::stoi(std::getenv("CHANNEL"));
  const int expected_token = std::stoi(std::getenv("TOKEN"));
  struct timeval tv;
  tv.tv_sec = 8;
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
  const int table_a_body = mj_name2id(m, mjOBJ_BODY, "table_a");
  const int table_b_body = mj_name2id(m, mjOBJ_BODY, "table_b");
  const int cube_body = mj_name2id(m, mjOBJ_BODY, "target_cube");
  const int cube_joint = mj_name2id(m, mjOBJ_JOINT, "cube_free");
  const int cube_qadr = (cube_joint >= 0) ? m->jnt_qposadr[cube_joint] : -1;
  const int cube_vadr = (cube_joint >= 0) ? m->jnt_dofadr[cube_joint] : -1;
  check(ee_site >= 0 && left_pad_geom >= 0 && right_pad_geom >= 0 && floor_geom == 0,
        "required ids");

  // geom_kind: 0=floor, 1=robot_foot, 2=robot_finger_pad, 3=robot_other,
  //            4=table_a (or single table), 5=cube, 6=table_b
  std::vector<int> geom_kind(m->ngeom, 3);
  geom_kind[0] = 0;
  for (int g = 1; g < m->ngeom; ++g) {
    int b = m->geom_bodyid[g];
    if (b >= 0 && (b == table_body || b == table_a_body)) {
      geom_kind[g] = 4;
    } else if (b >= 0 && b == table_b_body) {
      geom_kind[g] = 6;
    } else if (b >= 0 && b == cube_body) {
      geom_kind[g] = 5;
    } else if (g == left_pad_geom || g == right_pad_geom) {
      geom_kind[g] = 2;
    } else if (g >= 20 && g <= 56 && (g - 20) % 12 == 0) {
      geom_kind[g] = 1;
    } else {
      geom_kind[g] = 3;
    }
  }

  // Parse disturbance schedule (supports absolute step AND ON_EVENT relative triggers!)
  std::vector<WrenchEvent> wrenches;
  std::vector<StaleEvent> stales;
  std::vector<SlipEvent> slips;
  bool has_cube_init = false;
  bool has_cube_quat = false;
  double cube_init_xyz[3] = {};
  double cube_init_quat[4] = {1.0, 0.0, 0.0, 0.0};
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
        w.body_name = bname; w.body_id = mj_name2id(m, mjOBJ_BODY, bname.c_str());
        check(w.body_id > 0, "unknown disturbance body");
        w.trigger_event = "absolute";
        w.trigger_cause = "scheduled";
        w.dur_steps = w.end_step - w.start_step;
        w.armed = true;
        wrenches.push_back(w);
      } else if (kind == "STALE") {
        StaleEvent s{};
        iss >> s.start_step >> s.end_step;
        s.trigger_event = "absolute";
        s.trigger_cause = "scheduled";
        s.dur_steps = s.end_step - s.start_step;
        s.armed = true;
        stales.push_back(s);
      } else if (kind == "GRIP_SLIP") {
        SlipEvent sl{};
        iss >> sl.start_step >> sl.end_step >> sl.open_m;
        sl.trigger_event = "absolute";
        sl.trigger_cause = "scheduled";
        sl.dur_steps = sl.end_step - sl.start_step;
        sl.armed = true;
        slips.push_back(sl);
      } else if (kind == "CUBE_INIT") {
        iss >> cube_init_xyz[0] >> cube_init_xyz[1] >> cube_init_xyz[2];
        has_cube_init = true;
      } else if (kind == "CUBE_INIT_QUAT") {
        iss >> cube_init_xyz[0] >> cube_init_xyz[1] >> cube_init_xyz[2]
            >> cube_init_quat[0] >> cube_init_quat[1] >> cube_init_quat[2] >> cube_init_quat[3];
        has_cube_init = true;
        has_cube_quat = true;
      } else if (kind == "ON_EVENT") {
        // ON_EVENT <ev_name> <offset_steps> <dur_steps> <WRENCH|GRIP_SLIP|STALE> ...
        std::string ev_name, sub_kind;
        int off_s = 0, dur_s = 0;
        iss >> ev_name >> off_s >> dur_s >> sub_kind;
        if (sub_kind == "WRENCH") {
          WrenchEvent w{};
          std::string bname;
          iss >> bname;
          for (int j = 0; j < 6; ++j) iss >> w.f[j];
          w.body_name = bname; w.body_id = mj_name2id(m, mjOBJ_BODY, bname.c_str());
          check(w.body_id > 0, "unknown ON_EVENT wrench body");
          w.trigger_event = ev_name;
          w.trigger_cause = "unfired";
          w.offset_steps = off_s;
          w.dur_steps = dur_s;
          w.armed = false;
          wrenches.push_back(w);
        } else if (sub_kind == "GRIP_SLIP") {
          SlipEvent sl{};
          iss >> sl.open_m;
          sl.trigger_event = ev_name;
          sl.trigger_cause = "unfired";
          sl.offset_steps = off_s;
          sl.dur_steps = dur_s;
          sl.armed = false;
          slips.push_back(sl);
        } else if (sub_kind == "STALE") {
          StaleEvent s{};
          s.trigger_event = ev_name;
          s.trigger_cause = "unfired";
          s.offset_steps = off_s;
          s.dur_steps = dur_s;
          s.armed = false;
          stales.push_back(s);
        }
      }
    }
  }

  if (has_cube_init && cube_qadr >= 0) {
    data->qpos[cube_qadr + 0] = cube_init_xyz[0];
    data->qpos[cube_qadr + 1] = cube_init_xyz[1];
    data->qpos[cube_qadr + 2] = cube_init_xyz[2];
    if (has_cube_quat) {
      const double qn = std::sqrt(cube_init_quat[0]*cube_init_quat[0] + cube_init_quat[1]*cube_init_quat[1] +
                                  cube_init_quat[2]*cube_init_quat[2] + cube_init_quat[3]*cube_init_quat[3]);
      for (int j = 0; j < 4; ++j) data->qpos[cube_qadr + 3 + j] = cube_init_quat[j] / std::max(qn, 1e-12);
    }
  }
  double grip_cmd = std::clamp(init_grip, 0.0, 0.044);
  double grip_target = grip_cmd;
  data->qpos[25] = grip_cmd;
  data->qpos[26] = grip_cmd;
  data->ctrl[18] = grip_cmd;
  data->ctrl[19] = grip_cmd;
  mj_forward(m, data);

  Dog dog;
  auto *api = make_solver35a(argv[2], argv[3], argv[4]);

  std::ofstream f_states("states.bin", std::ios::binary);
  std::ofstream f_ticks("ticks.bin", std::ios::binary);
  std::ofstream f_markers("markers.csv");
  std::ofstream f_events("events.csv");
  f_markers << "step,cycle,event\n";
  f_events << "tick,step,sim_time,mono_ns,event,id,epoch,dx,dy,dz,dur,grip\n" << std::setprecision(12);

  double u[32] = {};
  double ref7[7] = {};
  double step_cmd[6] = {};
  double latch[6] = {};
  int seq = 0, drive = 0, mode = 0;
  int epoch = 1, active_cmd_id = 0;
  std::set<int> used_ids;
  double last_solve_ms = 0.0;

  // Walk state & body-locked carry offset
  bool walk_active = false;
  double walk_end_t = 0.0;
  double walk_vx = 0.0, walk_vy = 0.0, walk_wyaw = 0.0;
  double carry_body_offset[3] = {0.28, 0.0, 0.25};
  double carry_world_z = 0.58;
  double carry_q_body_xyzw[4] = {0.0, 0.0, 0.0, 1.0};
  int post_walk_grace_steps = 0;
  int loco_settled_steps = 0;
  int rel_event_flags = 0;
  std::set<std::string> fired_triggers;

  const int entry = 1300 + shift;
  const int B_start = entry + 200;
  const int origin_drive = B_start + 800;
  const int origin_step = (origin_drive * 5) / 2;
  const int total_cycles = origin_drive + 2 * duration_ticks + 120 + extra_cycles;
  const int total_steps = (total_cycles * 5) / 2;

  bool safety_stopped = false;
  std::string stop_reason;
  bool has_cached_obs = false;
  std::array<double, 52> cached_obs{};
  int hold_countdown = -1;
  auto wall_origin = Timer::now();
  bool wall_started = false;

  auto fire_trigger = [&](const std::string &name, int rel_step_now, const char *cause) {
    if (fired_triggers.count(name)) return;
    fired_triggers.insert(name);
    const int abs_step_now = origin_step + rel_step_now;
    for (auto &w : wrenches) {
      if (!w.armed && w.trigger_event == name) {
        w.start_step = rel_step_now + w.offset_steps;
        w.end_step = w.start_step + w.dur_steps;
        w.trigger_rel_step = rel_step_now;
        w.trigger_abs_step = abs_step_now;
        w.trigger_cause = cause;
        w.armed = true;
      }
    }
    for (auto &sl : slips) {
      if (!sl.armed && sl.trigger_event == name) {
        sl.start_step = rel_step_now + sl.offset_steps;
        sl.end_step = sl.start_step + sl.dur_steps;
        sl.trigger_rel_step = rel_step_now;
        sl.trigger_abs_step = abs_step_now;
        sl.trigger_cause = cause;
        sl.armed = true;
      }
    }
    for (auto &st : stales) {
      if (!st.armed && st.trigger_event == name) {
        st.start_step = rel_step_now + st.offset_steps;
        st.end_step = st.start_step + st.dur_steps;
        st.trigger_rel_step = rel_step_now;
        st.trigger_abs_step = abs_step_now;
        st.trigger_cause = cause;
        st.armed = true;
      }
    }
  };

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
      } else if ((k1 == 1 || k1 == 3) && (k2 == 4 || k2 == 6)) {
        ++table_col;
      } else if (k1 == 2 && k2 == 5) {
        if (g1 == left_pad_geom) pad_contacts |= 1;
        if (g1 == right_pad_geom) pad_contacts |= 2;
        mjtNum cfrc[6] = {};
        mj_contactForce(m, data, j, cfrc);
        pad_force_n += std::max(0.0, cfrc[0]);
      } else if (k1 == 4 && k2 == 5) {
        obj_support |= 1;  // Station A (or single table)
      } else if (k1 == 5 && k2 == 6) {
        obj_support |= 4;  // Station B
      } else if (k1 == 0 && k2 == 5) {
        obj_support |= 2;  // Floor
      }
    }

    const double base_yaw = quat_to_yaw(s + 54);
    const double tilt_deg = quat_tilt_deg(s + 54);
    const double base_spd_xy = std::hypot(s[67], s[68]);
    const double base_wyaw = s[60];
    const bool loco_mode = walk_active || (post_walk_grace_steps > 0);
    if (post_walk_grace_steps > 0 && !walk_active) --post_walk_grace_steps;

    if (!walk_active && feet == 15 && base_spd_xy < 0.035 && std::abs(base_wyaw) < 0.08) {
      ++loco_settled_steps;
    } else {
      loco_settled_steps = 0;
    }

    for (auto &w : data->warning) {
      if (w.number != 0) {
        safety_stopped = true;
        stop_reason = "mujoco_warning";
      }
    }
    if (!safety_stopped && (mode >= 2 || (fire && drive == entry))) {
      if (!loco_mode && feet != 15) {
        safety_stopped = true;
        stop_reason = "lost_foot_support";
      } else if (self_col > 0) {
        safety_stopped = true;
        stop_reason = "self_collision";
      } else if (table_col > 0) {
        safety_stopped = true;
        stop_reason = "table_collision";
      } else if (!(s[66] > 0.16 && s[66] < 0.50)) {
        safety_stopped = true;
        stop_reason = "base_height_violation";
      } else if (tilt_deg > 28.0) {
        safety_stopped = true;
        stop_reason = "base_tilt_violation";
      }
    }

    const int rel_step = k - origin_step;

    if (safety_stopped) {
      mark(("SAFETY_STOP:" + stop_reason).c_str());
      f_events << rel_step / 5 << "," << k << "," << data->time << "," << now_ns()
               << ",safety_stop:" << stop_reason << ",0," << epoch << ",0,0,0,0,0\n";
      if (k >= origin_step) {
        std::array<double, 52> msg{};
        msg[0] = double(rel_step / 5);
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

    // Apply armed Newtonian disturbances
    std::fill_n(data->xfrc_applied, 6 * m->nbody, 0.0);
    int dist_flags = 0;
    for (auto &w : wrenches) {
      if (w.armed && rel_step >= w.start_step && rel_step < w.end_step) {
        for (int j = 0; j < 6; ++j) data->xfrc_applied[6 * w.body_id + j] += w.f[j];
        if (w.first_active_abs_step < 0) w.first_active_abs_step = k;
        w.last_active_abs_step = k;
        w.actual_active_steps += 1;
        for (int j = 0; j < 3; ++j) w.eff_impulse[j] += w.f[j] * 0.002;
        dist_flags |= 1;
      }
    }
    bool stale_now = false;
    for (auto &st : stales) {
      if (st.armed && rel_step >= st.start_step && rel_step < st.end_step) {
        stale_now = true;
        if (st.first_active_abs_step < 0) st.first_active_abs_step = k;
        st.last_active_abs_step = k;
        st.actual_active_steps += 1;
        dist_flags |= 2;
      }
    }
    bool slip_now = false;
    double slip_width = grip_target;
    for (auto &sl : slips) {
      if (sl.armed && rel_step >= sl.start_step && rel_step < sl.end_step) {
        slip_now = true;
        slip_width = sl.open_m;
        if (sl.first_active_abs_step < 0) sl.first_active_abs_step = k;
        sl.last_active_abs_step = k;
        sl.actual_active_steps += 1;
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
        mark("B");
      }
      if (drive == origin_drive) {
        mark("origin");
        wall_origin = Timer::now();
        wall_started = true;
      }

      bool install = (drive == entry);
      if (install) {
        step_cmd[0] = step_cmd[1] = step_cmd[2] = step_cmd[3] = step_cmd[4] = step_cmd[5] = 0.0;
      }

      // Check walk timer expiration & smooth exponential stop decay (matching fsm_go2_x5.hpp!)
      if (walk_active) {
        if (data->time >= walk_end_t - 1e-6) {
          walk_active = false;
          walk_vx = walk_vy = walk_wyaw = 0.0;
          post_walk_grace_steps = 450;  // 0.90 s trotting-to-4-foot stand settle grace!
          mark("walk_end");
          if (s[65] > 0.45 || std::abs(base_yaw) > 1.05) fire_trigger("walk_stop_b", rel_step, "walk_end");
        }
      }
      if (walk_active) {
        dog.cmd_vx = float(walk_vx);
        dog.cmd_vy = float(walk_vy);
        dog.cmd_wyaw = float(walk_wyaw);
      } else {
        // Exponential decay identical in spirit to fsm_go2_x5.hpp:614
        dog.cmd_vx *= 0.80f;
        dog.cmd_vy *= 0.80f;
        dog.cmd_wyaw *= 0.80f;
        if (std::abs(dog.cmd_vx) < 0.005f) dog.cmd_vx = 0.0f;
        if (std::abs(dog.cmd_vy) < 0.005f) dog.cmd_vy = 0.0f;
        if (std::abs(dog.cmd_wyaw) < 0.005f) dog.cmd_wyaw = 0.0f;
      }

      // During active walking (or brief stop coast unless an arm spline started), keep OCS2 EE target body-locked in XY/yaw and world-level in Z!
      const bool arm_spline_active = (u[19] > 1.5 && data->time < u[21] - 1e-6);
      if (mode == 2 && (walk_active || (post_walk_grace_steps > 380 && !arm_spline_active)) && !install) {
        const double cy = std::cos(base_yaw), sy = std::sin(base_yaw);
        ref7[0] = s[64] + cy * carry_body_offset[0] - sy * carry_body_offset[1];
        ref7[1] = s[65] + sy * carry_body_offset[0] + cy * carry_body_offset[1];
        ref7[2] = std::clamp(carry_world_z, 0.45, 0.74);
        double q_yaw[4];
        yaw_to_quat_xyzw(base_yaw, q_yaw);
        quat_mul_xyzw(q_yaw, carry_q_body_xyzw, ref7 + 3);
        step_cmd[0] = step_cmd[1] = step_cmd[2] = 0.0;
        step_cmd[3] = 3.0;  // carry_track flag
        step_cmd[4] = 0.0;
        step_cmd[5] = 0.0;
        install = true;
      }

      // 100 Hz IPC exchange after origin (active in both mode==2 tracking and mode==3 HOLD)
      if (drive >= origin_drive && (drive - origin_drive) % 2 == 0) {
        const int tick = (drive - origin_drive) / 2;
        std::array<double, 52> feed{};
        feed[0] = double(tick);
        feed[1] = data->time;
        feed[2] = data->time;
        feed[3] = double(now_ns());
        feed[4] = double(mode);
        feed[5] = double(epoch);
        feed[6] = double(active_cmd_id);
        feed[7] = (mode == 2 && u[19] > 1.5 && data->time < u[21] - 1e-6) ? 1.0 : 0.0;
        std::copy_n(xyz, 3, feed.data() + 8);
        double eq[4];
        mju_mat2Quat(eq, rmat);
        for (int i = 0; i < 4; ++i) feed[11 + i] = eq[(i + 1) % 4];
        std::copy_n(data->qpos, 3, feed.data() + 15);
        std::copy_n(s + 12, 6, feed.data() + 18);
        feed[24] = data->qpos[25];
        feed[25] = data->qpos[26];
        feed[26] = data->actuator_force[18];
        feed[27] = data->actuator_force[19];
        feed[28] = double(feet);
        feed[29] = 0.0;
        if (cube_qadr >= 0) {
          std::copy_n(data->qpos + cube_qadr, 3, feed.data() + 30);
          std::copy_n(data->qvel + cube_vadr, 3, feed.data() + 33);
        }
        feed[36] = double(pad_contacts);
        feed[37] = double(obj_support);
        feed[38] = (walk_active || post_walk_grace_steps > 380) ? 1.0 : 0.0;
        feed[39] = dog.robot_state.base.lin_vel[0];
        feed[40] = dog.robot_state.base.lin_vel[1];
        feed[41] = base_wyaw;
        feed[42] = base_yaw;
        feed[43] = base_spd_xy;
        feed[44] = pad_force_n;
        feed[45] = double(loco_settled_steps);
        feed[46] = double(rel_event_flags);
        feed[47] = tilt_deg;
        if (cube_qadr >= 0) {
          std::copy_n(data->qpos + cube_qadr + 3, 4, feed.data() + 48);
        }

        if (!stale_now || !has_cached_obs) {
          cached_obs = feed;
          has_cached_obs = true;
        }
        std::array<double, 52> to_send = stale_now ? cached_obs : feed;
        to_send[0] = double(tick);
        to_send[1] = data->time;
        to_send[3] = double(now_ns());
        to_send[5] = double(epoch);
        to_send[7] = feed[7];
        to_send[38] = feed[38];

        send_exact(fd, to_send.data(), sizeof(to_send), async_realtime ? MSG_DONTWAIT : 0);
        auto dump_plant_checkpoint = [&]() {
          if (checkpoint_dumped) return;
          checkpoint_dumped = true;
          std::ofstream f_bin("fork_checkpoint_plant.bin", std::ios::binary);
          std::ofstream f_meta("fork_checkpoint_plant.json");
          size_t off = 0;
          auto write_blk = [&](const char *name, const void *ptr, size_t nbytes, bool comma) {
            f_bin.write(reinterpret_cast<const char *>(ptr), nbytes);
            f_meta << "    \"" << name << "\": {\"offset\": " << off << ", \"nbytes\": " << nbytes << "}" << (comma ? "," : "") << "\n";
            off += nbytes;
          };
          std::vector<double> solver_buf;
          dump_solver35a_state(api, solver_buf);
          std::vector<double> rl_buf;
          rl_buf.push_back(double(dog.episode_length_buf));
          rl_buf.push_back(double(dog.cmd_vx));
          rl_buf.push_back(double(dog.cmd_vy));
          rl_buf.push_back(double(dog.cmd_wyaw));
          for (float v : dog.history_obs) rl_buf.push_back(double(v));
          for (float v : dog.output_dof_pos) rl_buf.push_back(double(v));
          for (float v : dog.output_dof_vel) rl_buf.push_back(double(v));
          std::vector<double> exec_buf = {
              double(k), double(drive), double(tick), double(seq), double(mode), double(epoch),
              double(active_cmd_id), double(used_ids.size()), data->time, grip_cmd, grip_target,
              walk_active ? 1.0 : 0.0, walk_end_t, walk_vx, walk_vy, walk_wyaw,
              double(post_walk_grace_steps), double(loco_settled_steps), double(rel_event_flags),
              double(fired_triggers.size()), carry_world_z,
              carry_body_offset[0], carry_body_offset[1], carry_body_offset[2],
              carry_q_body_xyzw[0], carry_q_body_xyzw[1], carry_q_body_xyzw[2], carry_q_body_xyzw[3],
              double(has_cached_obs ? 1 : 0)};
          for (const auto &w : wrenches) {
            exec_buf.push_back(w.armed ? 1.0 : 0.0);
            exec_buf.push_back(double(w.start_step));
            exec_buf.push_back(double(w.end_step));
          }
          for (const auto &sl : slips) {
            exec_buf.push_back(sl.armed ? 1.0 : 0.0);
            exec_buf.push_back(double(sl.start_step));
            exec_buf.push_back(double(sl.end_step));
          }
          for (const auto &st : stales) {
            exec_buf.push_back(st.armed ? 1.0 : 0.0);
            exec_buf.push_back(double(st.start_step));
            exec_buf.push_back(double(st.end_step));
          }
          f_meta << "{\n  \"k\": " << k << ", \"origin_step\": " << origin_step
                 << ", \"tick\": " << tick << ", \"drive\": " << drive
                 << ", \"sim_time\": " << std::setprecision(17) << data->time
                 << ", \"blocks\": {\n";
          write_blk("mujoco_qpos", data->qpos, size_t(m->nq) * sizeof(double), true);
          write_blk("mujoco_qvel", data->qvel, size_t(m->nv) * sizeof(double), true);
          write_blk("mujoco_ctrl", data->ctrl, size_t(m->nu) * sizeof(double), true);
          write_blk("ocs2_u", u, sizeof(u), true);
          write_blk("ref7_step_latch", ref7, sizeof(ref7), true);
          write_blk("step_cmd", step_cmd, sizeof(step_cmd), true);
          write_blk("latch", latch, sizeof(latch), true);
          write_blk("ocs2_solver_and_policy", solver_buf.data(), solver_buf.size() * sizeof(double), true);
          write_blk("rl_history_and_phase", rl_buf.data(), rl_buf.size() * sizeof(double), true);
          write_blk("plant_exec_and_disturbances", exec_buf.data(), exec_buf.size() * sizeof(double), true);
          write_blk("feed_pre_cmd", to_send.data(), sizeof(to_send), false);
          f_meta << "  }\n}\n";
          f_bin.flush();
          f_meta.flush();
        };
        if (checkpoint_tick >= 0 && !checkpoint_dumped && tick == checkpoint_tick) {
          dump_plant_checkpoint();
        }

        auto handle_pkt = [&](const CmdPacket &pkt) {
          const int op = int(std::llround(pkt.op));
          const int cid = int(std::llround(pkt.id));
          const int ver = int(std::llround(pkt.version));
          const int tok = int(std::llround(pkt.token));
          if (freeze_task_tick > 0 && tick == freeze_task_tick - 1 && (op == 1 || op == 3 || op == 5)) {
            mark("boundary_4199_active_cmd");
          }
          if (freeze_task_tick > 0 && tick >= freeze_task_tick) {
            if (walk_active && !post_deadline_walk_stopped) {
              post_deadline_walk_stopped = true;
              walk_active = false;
              walk_vx = walk_vy = walk_wyaw = 0.0;
              post_walk_grace_steps = 450;
              mark("post_deadline_walk_stop");
            }
            if (op == 1 || op == 3 || op == 5) {
              f_events << tick << "," << k << "," << data->time << "," << now_ns()
                       << ",post_deadline_blocked," << cid << "," << epoch << ","
                       << pkt.v0 << "," << pkt.v1 << "," << pkt.v2 << "," << pkt.dur_s << "," << pkt.grip_m << "\n";
              return;
            }
          }
          if (op == 0) return;
          if (mode == 3) {
            f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",holding,"
                     << cid << "," << ver << ",0,0,0,0,0\n";
            return;
          }
          if (tok != expected_token) {
            f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",bad_token,"
                     << cid << "," << ver << ",0,0,0,0,0\n";
            return;
          }
          if (used_ids.count(cid)) {
            f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",replayed,"
                     << cid << "," << ver << ",0,0,0,0,0\n";
            return;
          }
          if (ver != epoch) {
            f_events << tick << "," << k << "," << data->time << "," << now_ns()
                     << ",wrong_generation," << cid << "," << ver << ",0,0,0,0,0\n";
            return;
          }
          used_ids.insert(cid);
          if (op == 4) {  // RELEASE -> HOLD
            if (prefix_screen_stop) {
              dump_plant_checkpoint();
              mark("PREFIX_SCREEN_DECISION_STOP");
            }
            mode = 3;
            std::copy_n(s + 12, 6, latch);
            walk_active = false;
            walk_vx = walk_vy = walk_wyaw = 0.0;
            if (prefix_screen_stop) {
              hold_countdown = 10;
            } else if (extend_hold) {
              hold_countdown = -1;
              hold_mark_120_rem = 120;
            } else {
              hold_countdown = 120;
            }
            ++epoch;
            rel_event_flags |= 2;
            mark("HOLD");
            f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",release,"
                     << cid << "," << epoch << ",0,0,0,0,0\n";
          } else if (op == 2) {  // CANCEL (arm spline AND/OR active walk!)
            ++epoch;
            if (walk_active) {
              walk_active = false;
              walk_vx = walk_vy = walk_wyaw = 0.0;
              post_walk_grace_steps = 450;
              mark("cancel_walk");
              if (s[65] > 0.45 || std::abs(base_yaw) > 1.05) fire_trigger("walk_stop_b", rel_step, "cancel_walk");
            }
            step_cmd[0] = step_cmd[1] = step_cmd[2] = 0.0;
            step_cmd[3] = 2.0;
            step_cmd[4] = 0.0;
            step_cmd[5] = 0.0;
            install = true;
            active_cmd_id = cid;
            mark("cancel");
            f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",cancel,"
                     << cid << "," << epoch << ",0,0,0,0,0\n";
          } else if (op == 3) {  // GRIP
            const double prev_grip = grip_target;
            grip_target = std::clamp(pkt.grip_m, 0.0, 0.044);
            f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",grip,"
                     << cid << "," << epoch << ",0,0,0,0," << grip_target << "\n";
            if (prev_grip < 0.020 && grip_target >= 0.035 && cube_qadr >= 0 &&
                data->qpos[cube_qadr + 1] > 0.45) {
              fire_trigger("release_b", rel_step, "grip_release_b");
            }
          } else if (op == 5) {  // OP_WALK: bounded planar trotting!
            const double vx = pkt.v0, vy = pkt.v1, wy = pkt.v2, dur = pkt.dur_s;
            if (std::abs(vx) > 0.45 || std::abs(vy) > 0.32 || std::abs(wy) > 0.65 ||
                dur < 0.15 || dur > 6.0) {
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",walk_outside,"
                       << cid << "," << epoch << "," << vx << "," << vy << "," << wy << "," << dur
                       << ",0\n";
            } else {
              // Capture current body-relative EE offset & yaw-removed EE orientation as carry target!
              if (!walk_active) {
                const double ref_x = (u[19] >= 1.0) ? u[22] : xyz[0];
                const double ref_y = (u[19] >= 1.0) ? u[23] : xyz[1];
                const double ref_z = (u[19] >= 1.0) ? u[24] : xyz[2];
                const double dxw = ref_x - s[64], dyw = ref_y - s[65], dzw = ref_z - s[66];
                const double cy = std::cos(base_yaw), sy = std::sin(base_yaw);
                carry_body_offset[0] = std::clamp(cy * dxw + sy * dyw, 0.18, 0.56);
                carry_body_offset[1] = std::clamp(-sy * dxw + cy * dyw, -0.22, 0.22);
                carry_body_offset[2] = std::clamp(dzw, 0.14, 0.40);
                carry_world_z = std::clamp(ref_z, 0.45, 0.74);
                double eq2[4], eq_xyzw[4], q_nyaw[4];
                mju_mat2Quat(eq2, rmat);
                for (int i = 0; i < 4; ++i) eq_xyzw[i] = eq2[(i + 1) % 4];
                yaw_to_quat_xyzw(-base_yaw, q_nyaw);
                quat_mul_xyzw(q_nyaw, eq_xyzw, carry_q_body_xyzw);
              }
              walk_vx = vx;
              walk_vy = vy;
              walk_wyaw = wy;
              walk_end_t = data->time + dur;
              walk_active = true;
              active_cmd_id = cid;
              rel_event_flags |= 1;
              mark("walk_start");
              fire_trigger("walk_start", rel_step, "op_walk");
              if (pad_contacts == 3 && cube_qadr >= 0 && data->qpos[cube_qadr + 2] > 0.54) {
                fire_trigger("carry_walk_start", rel_step, "op_walk_carry");
              }
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",walk,"
                       << cid << "," << epoch << "," << vx << "," << vy << "," << wy << "," << dur
                       << "," << grip_target << "\n";
            }
          } else if (op == 1) {  // MOVE_ARM
            const double sn = std::sqrt(pkt.v0 * pkt.v0 + pkt.v1 * pkt.v1 + pkt.v2 * pkt.v2);
            const bool busy = (u[19] > 1.5 && data->time < u[21] - 1e-6) || walk_active;
            if (busy) {
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",busy,"
                       << cid << "," << epoch << "," << pkt.v0 << "," << pkt.v1 << "," << pkt.v2
                       << "," << pkt.dur_s << ",0\n";
            } else if (sn > 0.300001 || pkt.dur_s < 0.4 || pkt.dur_s > 4.0) {
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",outside,"
                       << cid << "," << epoch << "," << pkt.v0 << "," << pkt.v1 << "," << pkt.v2
                       << "," << pkt.dur_s << ",0\n";
            } else {
              step_cmd[0] = pkt.v0;
              step_cmd[1] = pkt.v1;
              step_cmd[2] = pkt.v2;
              step_cmd[3] = 1.0;
              step_cmd[4] = pkt.dur_s;
              step_cmd[5] = pkt.r0;
              install = true;
              active_cmd_id = cid;
              mark("intent");
              f_events << tick << "," << k << "," << data->time << "," << now_ns() << ",submit,"
                       << cid << "," << epoch << "," << pkt.v0 << "," << pkt.v1 << "," << pkt.v2
                       << "," << pkt.dur_s << "," << grip_target << "\n";
            }
          }
        };

        if (freeze_task_tick > 0 && tick >= freeze_task_tick) {
          if (walk_active && !post_deadline_walk_stopped) {
            post_deadline_walk_stopped = true;
            walk_active = false;
            walk_vx = walk_vy = walk_wyaw = 0.0;
            post_walk_grace_steps = 450;
            mark("post_deadline_walk_stop");
          }
          if (!post_deadline_arm_cont_marked && u[19] > 1.5 && data->time < u[21] - 1e-6) {
            post_deadline_arm_cont_marked = true;
            mark("prior_arm_motion_continuation");
          }
        }
        if (async_realtime) {
          // Non-blocking drain: apply any packets that arrived during real wall-clock physics!
          CmdPacket pkt{};
          while (recv_exact(fd, &pkt, sizeof(pkt), MSG_DONTWAIT)) {
            handle_pkt(pkt);
          }
        } else {
          CmdPacket pkt{};
          if (recv_exact(fd, &pkt, sizeof(pkt), 0)) {
            handle_pkt(pkt);
          }
        }
      }

      double ns = 0.0;
      if (mode == 2) {
        auto t0 = Timer::now();
        solve35a(api, data->time, s, install ? ref7 : nullptr, step_cmd, u);
        ns = std::chrono::duration<double, std::nano>(Timer::now() - t0).count();
        last_solve_ms = ns * 1e-6;
        // Enforce strict 100 ms solve guard after initial cold-reset warm-up (first 2 cycles load JIT/cache)
        if (drive >= entry + 2 && ns > 100000000.0) {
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

      double trec[24] = {double(k), double(drive), double(seq), ns,
                         double(dog.episode_length_buf), u[18], u[19], u[20], u[21],
                         u[22], u[23], u[24]};
      if (mode == 3) {
        for (int j = 0; j < 6; ++j) trec[12 + j] = latch[j];
        for (int j = 0; j < 6; ++j) trec[18 + j] = 0.0;
      } else {
        for (int j = 0; j < 6; ++j) trec[12 + j] = u[j];
        for (int j = 0; j < 6; ++j) trec[18 + j] = u[6 + j];
      }
      f_ticks.write(reinterpret_cast<char *>(trec), sizeof(trec));
      ++drive;
    }

    // Rate-limited gripper actuation
    const double eff_grip_target = slip_now ? slip_width : grip_target;
    const double max_dg = 0.14 * 0.002;
    const double dg = std::clamp(eff_grip_target - grip_cmd, -max_dg, max_dg);
    grip_cmd = std::clamp(grip_cmd + dg, 0.0, 0.044);
    data->ctrl[18] = grip_cmd;
    data->ctrl[19] = grip_cmd;

    // 64-double ground-truth 2 ms state record (exact compatible schema with R32!)
    double row[64] = {};
    row[0] = double(k);
    row[1] = data->time;
    row[2] = double(mode);
    row[3] = double(seq);
    row[4] = double(feet);
    row[5] = double(self_col);
    row[6] = double(table_col);
    row[7] = double(dist_flags | (loco_mode ? 8 : 0));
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
    row[62] = tilt_deg;
    row[63] = last_solve_ms;

    mj_step(m, data);
    mju_copy(row + 39, data->actuator_force + 12, 6);
    row[45] = data->qpos[25];
    row[46] = data->qpos[26];
    row[47] = data->actuator_force[18];
    row[48] = data->actuator_force[19];
    f_states.write(reinterpret_cast<char *>(row), sizeof(row));

    if (async_realtime && wall_started) {
      auto target_wall = wall_origin + std::chrono::microseconds(long(k - origin_step) * 2000L);
      auto now_t = Timer::now();
      if (target_wall > now_t) std::this_thread::sleep_until(target_wall);
    }

    if (hold_mark_120_rem > 0) {
      --hold_mark_120_rem;
      if (hold_mark_120_rem == 0) mark("HOLD_120_END");
    }
    if (hold_countdown > 0) {
      --hold_countdown;
      if (hold_countdown == 0) break;
    }
  }

  f_markers << "END," << drive << ",simulation_end\n";
  f_states.flush();
  {
    std::ofstream f_dist("disturbance_log.csv");
    f_dist << "rule_idx,kind,trigger_event,trigger_cause,target_body,fired,offset_steps,dur_steps,"
              "trigger_rel_step,trigger_abs_step,first_active_abs_step,last_active_abs_step,"
              "actual_active_steps,cmd_fx,cmd_fy,cmd_fz,eff_impulse_x_Ns,eff_impulse_y_Ns,eff_impulse_z_Ns\n"
           << std::setprecision(12);
    int ridx = 0;
    for (const auto &w : wrenches) {
      f_dist << ridx++ << ",WRENCH," << w.trigger_event << "," << w.trigger_cause << "," << w.body_name << ","
             << (w.armed ? 1 : 0) << "," << w.offset_steps << "," << w.dur_steps << ","
             << w.trigger_rel_step << "," << w.trigger_abs_step << ","
             << w.first_active_abs_step << "," << w.last_active_abs_step << ","
             << w.actual_active_steps << ","
             << w.f[0] << "," << w.f[1] << "," << w.f[2] << ","
             << w.eff_impulse[0] << "," << w.eff_impulse[1] << "," << w.eff_impulse[2] << "\n";
    }
    for (const auto &sl : slips) {
      f_dist << ridx++ << ",GRIP_SLIP," << sl.trigger_event << "," << sl.trigger_cause << ",gripper,"
             << (sl.armed ? 1 : 0) << "," << sl.offset_steps << "," << sl.dur_steps << ","
             << sl.trigger_rel_step << "," << sl.trigger_abs_step << ","
             << sl.first_active_abs_step << "," << sl.last_active_abs_step << ","
             << sl.actual_active_steps << ",0,0,0,0,0,0\n";
    }
    for (const auto &st : stales) {
      f_dist << ridx++ << ",STALE," << st.trigger_event << "," << st.trigger_cause << ",obs,"
             << (st.armed ? 1 : 0) << "," << st.offset_steps << "," << st.dur_steps << ","
             << st.trigger_rel_step << "," << st.trigger_abs_step << ","
             << st.first_active_abs_step << "," << st.last_active_abs_step << ","
             << st.actual_active_steps << ",0,0,0,0,0,0\n";
    }
    f_dist.flush();
  }
  f_ticks.flush();
  f_markers.flush();
  f_events.flush();
  finish_solver35a(api);
  mj_deleteData(data);
  mj_deleteModel(m);
  return safety_stopped ? 2 : 0;
} catch (const std::exception &e) {
  std::cerr << "\nTERMINATED: " << e.what() << "\n";
  return 1;
}
