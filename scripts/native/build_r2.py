"""External observation-only build. Never edit or install over the original simulator."""

import argparse
import hashlib
import json
import shlex
import subprocess
from pathlib import Path

import build_probe as v1

PINS = {
    "src/ctrl/rl_sar/src/rl_sar/src/rl_sim_mujoco.cpp": (
        "mujoco",
        "rl_sim_mujoco",
        v1.EXPECTED,
        "sim2",
    ),
    "src/ctrl/ocs2_ros2/robotics/ocs2_ros_interfaces/src/mrt/MRT_ROS_Interface.cpp": (
        "ocs2_ros_interfaces",
        "ocs2_ros_interfaces",
        "0a5b7df5b2940b07b3583f0bfdd2c7d7ec0688a6b07ca5d930d323eb0aee2acd",
        "rx",
    ),
    "src/ctrl/ocs2_ros2/mpc/ocs2_mpc/src/MRT_BASE.cpp": (
        "ocs2_mpc",
        "ocs2_mpc",
        "fddfcd76f9a7b55d21c2b30f07ea625aff4d111ea7c3136e087f5558bc22fe27",
        "update",
    ),
    "src/ctrl/go2_x5_ocs2/src/WbcBridgeCore.cpp": (
        "go2_x5_ocs2",
        "go2_x5_ocs2_node",
        "bc21fd6d32754d3713479205a035e5377e5557c061d009770a28c7b5cf2b1f0e",
        "bridge",
    ),
}
HEADER = r"""
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <string>
namespace {
namespace log2r {
constexpr unsigned N=32768, W=88;
static std::atomic<unsigned> idx{0};
static std::atomic<unsigned> received{0};
static double* storage(){
 const char* home=getenv("RUA_TRACE");
 if(!home) return nullptr;
 int fd=open((std::string(home)+"/@NAME@.bin").c_str(),O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC,0600);
 const auto len=sizeof(double)*W*(N+1);
 if(fd<0||ftruncate(fd,len)) return nullptr;
 void* ptr=mmap(nullptr,len,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
 close(fd);
 return ptr==MAP_FAILED?nullptr:static_cast<double*>(ptr);
}
struct Row {
 double* p;
 unsigned n;
 double spare[W]={};
 Row(int kind,double a=0,double b=0,double c=0,double d=0){
  static double* buf=storage();
  n=idx.fetch_add(1);
  p=buf&&n<N?buf+(n+1)*W:spare;
  if(buf&&n==N)buf[0]=1;
  p[1]=std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
  p[2]=getpid();p[3]=kind;p[4]=a;p[5]=b;p[6]=c;p[7]=d;
 }
 ~Row(){p[0]=n+1;}
};
}
}
"""


def single(s, key, before="", after=""):
    if s.count(key) != 1:
        raise ValueError((key, s.count(key)))
    return s.replace(key, before + key + after)


def instrument(s, name):
    if name == "sim2":
        s = v1.instrument(s)
        s = single(
            s,
            "this->InjectKey(msg->data);",
            'log2r::Row(1,msg->data=="2",int(this->control.current_keyboard));',
            'log2r::Row(2,msg->data=="2",int(this->control.current_keyboard),int(Input::Keyboard::Num2));',
        )
        s = single(
            s,
            "const auto key = this->control.current_keyboard;",
            after="""
        log2r::Row(3,int(key),key==Input::Keyboard::Num2, d->time,
            this->fsm.current_state_ && this->fsm.current_state_->GetStateName()=="RLFSMStateRLLocomotion");
        """,
        )
        s = single(
            s, "this->RosArmModeCallback(request);", before='log2r::Row(4,key_mode=="HOLD");'
        )
        s = single(s, "ros_arm_mode_ = mode;", after='log2r::Row(5,mode=="HOLD",was_mpc);')
        s = single(
            s,
            "this->control.ClearInput();",
            "log2r::Row(6,int(this->control.current_keyboard),this->control.current_keyboard==Input::Keyboard::Num2);",
            "log2r::Row(7,int(this->control.current_keyboard),this->control.current_keyboard==Input::Keyboard::Num2);",
        )
        s = single(
            s,
            "++rua_probe::received;",
            after="""
          { log2r::Row r(8,++log2r::received);
          for(int j=0;j<6;j++) r.p[8+j]=ros_arm_target_q_[j]; }
        """,
        )
        s = single(
            s,
            "if(use_target) ++rua_probe::arm_applied;",
            after="""
          log2r::Row(9,use_target,log2r::received.load(),rua_probe::arm_applied,ros_arm_mode_=="HOLD");
        """,
        )
        s = single(
            s,
            "this->SetCommand(&this->robot_command);",
            after="""
        {log2r::Row r(10,d->time,rua_probe::arm_applied,rua_probe::base_applied,d->ncon);
        for(int j=0;j<6;j++){
            r.p[8+j]=robot_command.motor_command.q[12+j];
            r.p[14+j]=robot_command.motor_command.dq[12+j];
            r.p[20+j]=d->qpos[19+j]; r.p[26+j]=d->qvel[18+j];
            r.p[32+j]=d->ctrl[12+j]; r.p[38+j]=d->actuator_force[12+j];
            r.p[44+j]=d->qfrc_bias[18+j]; r.p[50+j]=robot_command.motor_command.kp[12+j];
            r.p[56+j]=robot_command.motor_command.kd[12+j]; r.p[62+j]=d->qfrc_constraint[18+j];
        }}
        """,
        )
    if name == "rx":
        s = single(
            s,
            "readPolicyMsg(*msg, *commandPtr, *primalSolutionPtr, *performanceIndicesPtr);",
            before="log2r::Row(11,msg->init_observation.time);",
        )
    if name == "update":
        s = single(
            s,
            "activeCommandPtr_.swap(bufferCommandPtr_);",
            after="""
          log2r::Row(12,activeCommandPtr_->mpcInitObservation_.time);
        """,
        )
    if name == "bridge":
        s = single(
            s,
            "out.solver_ok = 1;",
            after="""
        {
          const auto& cmd=mrt_.getCommand();
          const auto& target=cmd.mpcTargetTrajectories_;
          log2r::Row row(13, observation.time,eval_time,cmd.mpcInitObservation_.time,
                std::min(observation.time+std::max(config_.arm_pose_lookahead_s,config_.delay_compensation_s),mrt_.getPolicy().timeTrajectory_.back()));
          for(int j=0;j<12;j++){
            row.p[8+j]=opt_state(j); row.p[20+j]=opt_input(j);
            row.p[32+j]=arm_pose_state(j);row.p[44+j]=observation.state(j);
          }
          for(int j=0;j<6;j++){
            row.p[56+j]=out.arm_q_cmd[j];row.p[62+j]=out.arm_dq_cmd[j];row.p[68+j]=pose_state(j);
          }
          if(!target.empty()){
            row.p[74]=target.timeTrajectory.front();row.p[75]=target.timeTrajectory.back();
            const auto x=ocs2::LinearInterpolation::interpolate(eval_time,target.timeTrajectory,target.stateTrajectory);
            for(int j=0;j<7;j++)row.p[76+j]=x(j);
            row.p[83]=target.size();
          }
          row.p[84]=arm_clamp_count_;
        }
        """,
        )
    return HEADER.replace("@NAME@", name) + s


def build(ws, out):
    if out.is_relative_to(ws) or out.is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("External cache only")
    out.mkdir(exist_ok=True, parents=True)
    inputs = {}
    objects = {}
    for path, (work, target, sha, name) in PINS.items():
        src = ws / path
        if v1.sha(src) != sha:
            raise ValueError(path)
        cwd = ws / "build" / work
        meta = cwd / "CMakeFiles" / (target + ".dir")
        flags = []
        for line in (meta / "flags.make").read_text().splitlines():
            if line.startswith(("CXX_FLAGS =", "CXX_DEFINES =", "CXX_INCLUDES =")):
                flags += shlex.split(line.split("=", 1)[1])
        obj = out / (name + ".o")
        text = instrument(src.read_text(), name)
        identity = hashlib.sha256((text + str(flags)).encode()).hexdigest()
        stamp = obj.with_suffix(".key")
        if not stamp.exists() or stamp.read_text() != identity or not obj.exists():
            print("Compiling", name, flush=True)
            subprocess.run(
                [
                    "/usr/bin/c++",
                    *flags,
                    "-I",
                    str(src.parent),
                    "-x",
                    "c++",
                    "-c",
                    "-",
                    "-o",
                    str(obj),
                ],
                input=text,
                text=True,
                cwd=cwd,
                check=True,
            )
            stamp.write_text(identity)
        objects[name] = str(obj)
        for p in (src, meta / "link.txt", meta / "flags.make"):
            inputs[str(p.relative_to(ws))] = v1.sha(p)
        if name in ("sim2", "bridge"):
            cmd = shlex.split((meta / "link.txt").read_text())
            cmd[cmd.index(f"CMakeFiles/{target}.dir/src/{src.name}.o")] = str(obj)
            if name == "bridge":
                cmd[1:1] = [objects["rx"], objects["update"]]
            dest = out / ("sim" if name == "sim2" else "lib/go2_x5_ocs2/go2_x5_ocs2_node")
            dest.parent.mkdir(parents=True, exist_ok=True)
            cmd[cmd.index("-o") + 1] = str(dest)
            subprocess.run(cmd, cwd=cwd, check=True)
    for f in ("share/ament_index/resource_index/packages/go2_x5_ocs2", "share/go2_x5_ocs2"):
        dst = out / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            dst.symlink_to(ws / "install" / f)
        if dst.resolve() != (ws / "install" / f).resolve():
            raise ValueError("Unexpected overlay")
    spec = dict(
        inputs=inputs,
        probe=v1.sha(Path(__file__)),
        compiler=v1.sha(Path("/usr/bin/c++")),
        products={f: v1.sha(out / f) for f in ("sim", "lib/go2_x5_ocs2/go2_x5_ocs2_node")},
    )
    (out / "build.json").write_text(json.dumps(spec, indent=2))
    print(spec["products"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("workspace", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    build(a.workspace.resolve(), a.out.resolve())
