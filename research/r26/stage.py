"""Build graph-free variants from the same R24 bench. Never edit the installed controller."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def once(s, old, new):
    assert s.count(old) == 1, old
    return s.replace(old, new)


def generate(src):
    s = once(
        src,
        "// Controlled numerical",
        """// R26: simulated modes 0 damp, 1 home, 2 OCS2, 3 latched HOLD.
// Controlled numerical""",
    )
    s = once(
        s,
        "int main(",
        """#include "async_driver.hpp"
void reset_epoch(void *);
int main(""",
    )
    s = once(
        s,
        "  int seq = 0",
        """  const int brake=std::stoi(std::getenv("BRAKE"));
  const bool same=std::stoi(std::getenv("SAME"));
  const bool paced=std::stoi(std::getenv("PACED"));
  std::unique_ptr<Pipeline> pipeline;
  double latch[6] = {};
  int again=-1, seen=0, holds=0;
  bool intent=false, follow=false;
  int seq = 0""",
    )
    s = once(
        s,
        "  const int cycles = send + 2 * duration + 20;",
        """  const int stop = send + brake*2;
  const int cycles = stop + 2 * duration + 2;
  check(brake>=60 && brake<=360 && duration>=180 && duration<=1500,"timeline");""",
    )
    s = once(s, "if (mode == 2 || (fire", "if (mode >= 2 || (fire")
    s = once(
        s,
        "      if (drive == B) {",
        """      if (drive == stop && !same) {
        // No IPC, prediction, wait or request logging before applying HOLD.
        mode=3;
        for(int j=0;j<6;++j)latch[j]=dog.robot_state.motor_state.q[12+j];
        ++holds;
      }
      if (drive == B || (again>=0 && drive==again+200)) {
        low=1; high=0;""",
    )
    s = once(
        s,
        "if (drive >= B && drive <= send)",
        "if ((drive >= B && drive <= send) || (again>=0 && drive>=again+200 && drive<=again+1000))",
    )
    i = s.index("      if (mode == 2) {")
    j = s.index("      if (dog.rl_init_done", i)
    s = (
        s[:i]
        + r"""      bool install=drive==entry;
      if (drive>=send && drive!=stop && (drive-send)%2==0) {
        auto begin=Timer::now();
        const int tick=(drive-stop)/2;
        fprintf(to,"%d %.17g %.17g %.17g %.17g %d %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g %.17g\n",
                tick,data->time,xyz[0],xyz[1],xyz[2],mode,s[12],s[13],s[14],s[15],s[16],s[17],
                mju_norm(s+30,6),mju_norm3(s+67),mju_norm3(s+58));
        fflush(to);
        int id,action;
        check(fscanf(from,"%d%d%lf%lf%lf",&id,&action,step,step+1,step+2)==5 &&
                id==tick && action>=0 && action<=2,"protocol");
        ++seen;
        check(std::chrono::duration<double>(Timer::now()-begin).count()<=.1,"stale decision");
        if(action==1){
          check(mode==2 && mju_norm3(step)<=10 && tick<duration,"limit");
          if (tick<0) {check(drive==send && !intent,"predecessor");intent=true;event("prior");}
          else {check(((same && brake==360 && drive==stop+20) || (again>=0 && drive==again+1000)) && !follow,"successor");follow=true;event("next");}
          step[3]=1; install=true;
        }
        if (action==2) {
          check(mode==3 && again<0 && tick>=20 && tick<=200 && holds==1,"handoff");
          again=drive;
          mode=2;
          event("reenter");
          reset_epoch(api);
          std::fill_n(u,41,0.);
          std::fill_n(step,4,0.);
          std::copy_n(xyz,3,ref);
          double q[4]; mju_mat2Quat(q,rv);
          for(int i=0;i<4;++i)ref[i+3]=q[(i+1)%4];
          install=true;
          if(paced)pipeline.reset(new Pipeline(api));
        }
      }
      if (mode==2) {
        auto t=Timer::now();
        if(pipeline) pipeline->pump(drive-again,data->time,s,install,ref,step,u);
        else solve(api,data->time,s,install?ref:nullptr,step,u);
        ns=std::chrono::duration<double,std::nano>(Timer::now()-t).count();
        check(ns<=100000000,"overdue solve");
        ++seq;
      }
      if(mode==3){
        std::fill_n(u,41,0.);
        std::copy_n(latch,6,u);
        dog.apply(2,u,false);
        if(drive==stop)event("HOLD_applied");
      }else dog.apply(mode,u,false);
"""
        + s[j:]
    )
    s = once(
        s,
        '  check(seq == (cycles - entry), "solver count");',
        """  check(holds==int(!same) && seen==brake+duration && seq==(same ? cycles-entry : stop-entry+(again<0 ? 0 : cycles-again)),"solver count");
  if(pipeline){pipeline->drain();pipeline.reset();}""",
    )
    return s


def stage(folder):
    here = Path(__file__).resolve().parent
    old = here.parent / "r24"
    folder.mkdir()
    for f in ["build.py", "cal.json", "async_driver.hpp"]:
        shutil.copyfile(old / f, folder / f)
    (folder / "launch.py").write_text(
        (old / "launch.py")
        .read_text()
        .replace(
            "args = dict(PH=",
            'args = dict(BRAKE=spec["brake"],PACED=int(spec["paced"]),SAME=int(spec["method"]=="same"),PH=',
        )
    )
    (folder / "plant.cpp").write_text(generate((old / "plant.cpp").read_text()))
    (folder / "solver.cpp").write_text(
        (old / "solver.cpp").read_text()
        + """
void reset_epoch(void *ptr) {
  auto &b=*static_cast<Bench *>(ptr);
  b.bridge.Reset();
  b.reset.resize(0);
  b.calls=0;
  // The next first bind invokes the same measured-reset path as initial entry.
}
"""
    )
    shutil.copyfile(here / "client.py", folder / "agent.py")
    shutil.copyfile(here / "settle.py", folder / "settle.py")
    (folder / "study.json").write_text(
        json.dumps(
            dict(parent="research/r24", hold="latch sensor, dq=0, fixed PD", backend="isolated")
        )
    )
    subprocess.run(
        [sys.executable, folder / "build.py", os.environ["W"], folder / "build"], check=True
    )


if __name__ == "__main__":
    stage(Path(os.environ["O"]) / "lab")
