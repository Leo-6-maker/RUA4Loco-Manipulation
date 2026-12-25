"""Prepare an isolated numerical plant. Only our harness and its reference inputs change."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from stage import once

B = Path(os.environ["B"])
HERE = Path(__file__).parent
O = Path(os.environ["O"])  # noqa: E741


def stage(folder):
    folder.mkdir()
    for f in ("launch.py", "build.py", "cal.json", "intents.hpp", "async_driver.hpp"):
        shutil.copyfile(B / "rig" / f, folder / f)
    shutil.copyfile(HERE / "worker28.py", folder / "agent.py")
    solver = (B / "rig/solver.cpp").read_text()
    solver = once(
        solver,
        "  int calls = 0;",
        """  int calls = 0;
  std::ofstream plans{"plans.bin"};
  std::ofstream installs{"installed.csv"};""",
    )
    solver = once(
        solver,
        "    if (anchor)\n      bind(t, anchor, step);",
        """
    if (anchor && step[3] >= 7){
      need(expected.size()==1 && calls==0, "static predecessor");
      vector_t target(7);
      target=Eigen::Map<const vector_t>(anchor,7);
      need((target.head(3)-reset.head(3)).norm()<=.010000001 && fabs(target.tail(4).norm()-1)<1e-6,"bounds");
      if(step[3]==14){
        target.conservativeResize(14);
        target.segment<3>(7)=obs.state.head(3);
        Eigen::Quaterniond q(Eigen::AngleAxisd(obs.state(3),Eigen::Vector3d::UnitZ())*
              Eigen::AngleAxisd(obs.state(4),Eigen::Vector3d::UnitY())*
              Eigen::AngleAxisd(obs.state(5),Eigen::Vector3d::UnitX()));
        target.tail(4)=q.coeffs();
      }
      expected=TargetTrajectories({t},{target},{vector_t::Zero(12)});
      mrt.getReferenceManager().setTargetTrajectories(expected);
      installs<<std::setprecision(17)<<t;
      for(int j=0;j<target.size();j++)installs<<","<<target[j];
      installs<<std::endl;
      ++calls;
    }else if(anchor) bind(t,anchor,step);""".replace(
            "expected.size()", "expected.timeTrajectory.size()"
        ),
    )
    solver = once(
        solver,
        "    CmdMsg u{};",
        """    const auto& pi=mrt.getPolicy();
    auto record=[&](const vector_t& v){plans.write((const char*)v.data(),8*v.size());};
    plans.write((const char*)&t,8);
    record(obs.state);
    for(double h:{.01,.15,.3}){
      const double tt=std::min(t+h,pi.timeTrajectory_.back());
      record(LinearInterpolation::interpolate(tt,pi.timeTrajectory_,pi.stateTrajectory_));
    }
    record(pi.stateTrajectory_.back());
    record(LinearInterpolation::interpolate(t+.01,pi.timeTrajectory_,pi.inputTrajectory_));
    CmdMsg u{};""",
    )
    (folder / "solver.cpp").write_text("#include <ocs2_core/misc/LinearInterpolation.h>\n" + solver)
    s = (B / "rig/plant.cpp").read_text()
    s = once(
        s,
        "  Inbox box;",
        """  const int study=std::stoi(std::getenv("STUDY"));
  const int window=std::stoi(std::getenv("WINDOW"));
  const int rounds=std::stoi(std::getenv("ROUNDS"));
  const int axis=std::stoi(std::getenv("AXIS"));
  const double distance=std::stod(std::getenv("DIST"));
  check(abs(axis)<=6 && fabs(distance)<=9.9 && rounds>=1 && rounds<=6,"design");
  const int span=1500;
  bool installed=false;
  double candidate[7]={};
  std::ofstream choices{"decisions.csv"};""",
    )
    s = once(s, "const int entry=1300+shift,B=entry+200,send=B+800;", "const int begin=1300+shift;")
    s = once(s, "const int cycles=send+2*duration+2;", "const int cycles=begin+span*rounds;")
    s = once(
        s,
        "    const bool fire",
        """    const int epoch=std::max(0,(drive-begin)/span);
    const int entry=begin+epoch*span,B=entry+200,send=B+800;
    const bool fire""",
    )
    s = once(
        s,
        "        mode = 2;",
        """        if(epoch){
          check(mode==3 && !paced,"handoff");
          check(mju_norm(s+30,6)<.005 && mju_norm3(s+67)<.001 && mju_norm3(s+58)<.005,"quiet rates");
          reset_epoch(api);
        }
        std::fill_n(step,4,0.);
        installed=false;
        mode = 2;""",
    )
    s = s.replace("    box.measure(k-(send*5/2),xyz);", "")
    start = s.index("      if(drive>=send-100")
    end = s.index("      if(mode==2){", start)
    s = (
        s[:start]
        + """      const int n=drive-entry;
      if(n==1002){
        mode=3;
        for(int j=0;j<6;j++)latch[j]=dog.robot_state.motor_state.q[12+j];
        event("HOLD");
      }
      if(study && !installed && n>=window && n<195 && mode==2){
        std::copy_n(xyz,3,candidate);
        double q[4];
        mju_mat2Quat(q,rv);
        if(axis){
          std::copy_n(ref,7,candidate);
          if(axis<=3)candidate[axis-1]+=distance*.001;
          else{
            double u[]={0,0,0},rot[4],initial[]={ref[6],ref[3],ref[4],ref[5]};
            u[axis-4]=1;
            mju_axisAngle2Quat(rot,u,distance*.01);
            mju_mulQuat(q,rot,initial);
          }
        }
        if(!axis || axis>3)for(int j=0;j<4;++j)candidate[3+j]=q[(j+1)%4];
        const double d0=mju_dist3(ref,xyz),d1=mju_dist3(candidate,xyz);
        const bool valid=d0<=.01 && d1<=.01 && mju_dist3(ref,candidate)<=.01 &&
          s[13]>=0 && s[14]>=0 && data->qpos[20]>=0 && data->qpos[21]>=0;
        choices<<std::setprecision(17)<<epoch<<","<<n<<","<<d0<<","<<d1<<","<<valid<<std::endl;
        if(valid){
          check(!pipeline||!pipeline->pending,"outstanding");
          installed=true;install=true;step[3]=study;
          event("static");
        }
      }
      const double* use=installed?candidate:ref;
"""
        + s[end:]
    )
    s = s.replace("s,install,ref,step,u", "s,install,use,step,u").replace(
        "s,install?ref:nullptr", "s,install?use:nullptr"
    )
    (folder / "plant.cpp").write_text(s)
    subprocess.run(
        [sys.executable, folder / "build.py", os.environ["W"], folder / "build"], check=True
    )
    (folder / "design.json").write_text(json.dumps({"source": str(B), "period": 0.002}))


if __name__ == "__main__":
    stage(O / "lab")
