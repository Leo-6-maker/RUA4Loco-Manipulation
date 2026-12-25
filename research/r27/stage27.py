"""Generate a private R27 testbed from the sealed R26 harness. No ROS or controller build."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from stage import once


def setup(o):
    y = Path(__file__).parent
    a = Path(os.environ["F"]) / "session"
    o.mkdir()
    for name in ("async_driver.hpp", "build.py", "cal.json", "launch.py"):
        shutil.copyfile(a / name, o / name)
    # Number of experiment bindings, independent of every per-command check.
    s = once((a / "solver.cpp").read_text(), "calls < 9", "calls < 10")
    (o / "solver.cpp").write_text(s)
    s = (a / "plant.cpp").read_text()
    s = once(
        s, '#include "async_driver.hpp"', '#include "async_driver.hpp"\n#include "intents.hpp"'
    )
    s = once(s, "duration <= 2200", "duration <= 5000")
    s = s[: s.index("  FILE *from")] + "  Inbox box;\n" + s[s.index("  double step[4]") :]
    s = (
        s[: s.index("  const int brake=")]
        + """
  bool paced=std::stoi(std::getenv("PACED"));
  std::unique_ptr<Pipeline> pipeline;
  double latch[6] = {};
  int seq=0,drive=0,mode=0;
  const int entry=1300+shift,B=entry+200,send=B+800;
  const int cycles=send+2*duration+2;
  check(duration>=360,"timeline");
"""
        + s[s.index("  for (int k = 0; k < (cycles") :]
    )
    s = (
        s[: s.index("        check(paced && same")]
        + """        if(paced)pipeline.reset(new Pipeline(api));
"""
        + s[s.index("        std::copy_n(xyz, 3, ref)") :]
    )
    s = (
        s[: s.index("      if (drive == stop")]
        + """
      if (drive==B) {
        low=1;high=0;
        std::copy_n(xyz,3,b0);
        event("B");
      }
      if(drive>=B && drive<=send){
        low=std::min(low,s[66]);high=std::max(high,s[66]);
        check(high-low<=.03 && mju_dist3(xyz,b0)<=.03,"B envelope");
      }
      double ns=0;
      bool install=drive==entry;
      if(drive>=send-100 && (drive-send)%2==0) {
        int tick=(drive-send)/2;
        int op=box.poll(tick,xyz,step,u,mode,duration);
        if(op==2 && mode==2) {
          mode=3;
          for(int j=0;j<6;++j)latch[j]=dog.robot_state.motor_state.q[12+j];
          event("HOLD");
        } else if(op==1){
          check(mode==2 && (!pipeline || !pipeline->pending),"pending");
          install=true;
          event("intent");
        }
      }
      if(mode==2){
        auto t=Timer::now();
        if(pipeline)pipeline->pump(drive-entry,data->time,s,install,ref,step,u);
        else solve(api,data->time,s,install?ref:nullptr,step,u);
        ns=std::chrono::duration<double,std::nano>(Timer::now()-t).count();
        check(ns<=100000000,"overdue solve");
        ++seq;
        dog.apply(mode,u,false);
      }else if(mode==3){
        std::fill_n(u,41,0.);
        std::copy_n(latch,6,u);
        dog.apply(2,u,false);
      }else dog.apply(mode,u,false);
"""
        + s[s.index("      if (dog.rl_init_done") :]
    )
    s = once(s, "    if (fire) {", "    box.measure(k-(send*5/2),xyz);\n    if (fire) {")
    s = s[: s.index("  check(holds==")] + s[s.index("  if(pipeline){pipeline->drain();") :]
    (o / "plant.cpp").write_text(s)
    shutil.copyfile(y / "intents.hpp", o / "intents.hpp")
    subprocess.run([sys.executable, o / "build.py", os.environ["W"], o / "build"], check=True)


if __name__ == "__main__":
    setup(Path(os.environ["O"]) / "rig")
