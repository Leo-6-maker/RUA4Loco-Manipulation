"""Two fresh epochs with a measured HOLD boundary. Isolated plant only."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from matrix28 import invoke, spec
from stage import once

o = Path(os.environ["O"])
base = o / "lab"
out = o / "transfer"


def prepare():
    out.mkdir()
    for f in ("launch.py", "build.py", "cal.json", "solver.cpp", "intents.hpp"):
        shutil.copyfile(base / f, out / f)
    h = (base / "async_driver.hpp").read_text()
    h = once(h, 'stream{"arrival.csv"}', 'stream{"arrival.csv",std::ios::app}')
    h = once(h, '    stream << "id,', '    if(!stream.tellp()) stream << "id,')
    (out / "async_driver.hpp").write_text(h)
    w = (base / "agent.py").read_text()
    w = once(w, '"axis", "dist"', '"axis","dist","delta","after","again"')
    (out / "agent.py").write_text(w)
    s = (base / "plant.cpp").read_text()
    s = once(
        s,
        "  const int span=1500;",
        """  const int span=1500;
  int delta=std::stoi(std::getenv("DELTA"));
  int after=std::stoi(std::getenv("AFTER"));
  int again=std::stoi(std::getenv("AGAIN"));
  check((delta==0||delta==10||delta==5)&&rounds==2,"intent");
  double history[21][13]={}, prev[3]={}, goal[7]={};
  Timer::time_point tail;
  bool qualified=true,eligible=false,issued=false;
  int stop=1002;
  std::ofstream gate("gate.csv");
  gate<<"n,prior,gap,end,ready"<<std::endl;""",
    )
    s = once(s, "begin+span*rounds", "begin+span*rounds+((delta==5)?1480:740)")
    s = once(s, "const int epoch=std::max", "const int epoch=std::min(1,std::max").replace(
        "/span);\n    const int entry", "/span));\n    const int entry"
    )
    s = once(
        s,
        'check(mode==3 && !paced,"handoff");',
        """check(mode==3 && !pipeline,"handoff");
          for(int j=0;j<21;j++){
            check(mju_dist3(history[j],history[20])<=.00015,"C+ tcp");
            for(int z=3;z<9;z++)check(fabs(history[j][z]-history[20][z])<=.0006,"C+ arm");
            if(j>=10){
              auto r=history[j];
              check(r[9]<=.005&&r[10]<=.001&&r[11]<=.005,"C+ rates");
              if(j>10)check(mju_dist3(r,history[j-1])<=.00003,"C+ speed");
            }
          }
          event("Cplus");
          qualified=true;
          stop=1002+((delta==5)?1480:740);""",
    )
    s = once(
        s,
        "      if(n==1002){",
        """      if(n==stop){
        tail=Timer::now();""",
    )
    s = once(
        s,
        "      if(study && !installed && n>=window",
        """      if(mode==3){
        if(n>stop&&pipeline){pipeline->drain();pipeline.reset();}
        if(paced)std::this_thread::sleep_until(tail+Micros((n-stop)*5000));
        if(!epoch&&n>=1458&&n%2==0){
          auto r=history[(n-1458)/2];
          std::copy_n(xyz,3,r);std::copy_n(s+12,6,r+3);
          r[9]=mju_norm(s+30,6);r[10]=mju_norm3(s+67);r[11]=mju_norm3(s+58);
        }
      }
      if((epoch?after:study) && !installed && n>=window""",
    )
    s = once(s, "step[3]=study;", "step[3]=epoch?after:study;")
    s = once(
        s,
        "      const double* use=installed?candidate:ref;",
        """      const double* use=installed?candidate:ref;
      if(epoch&&n>=200&&n<1000 && (u[19]!=1||mju_dist3(u+22,xyz)>.01))qualified=false;
      if(epoch&&(n==1000||(n==1740&&delta==5&&issued))){
        const bool first=n==1000;
        const double dz=first?delta:again;
        std::copy_n(u+22,7,goal);
        goal[2]+=dz*.001;
        double g=mju_dist3(u+22,xyz),end=mju_dist3(goal,xyz);
        bool ready=qualified && g<=.010 && end<=.010 && (!after||installed)
                && !install && (!pipeline||!pipeline->pending)
                && u[19]==(first?1:51) && mju_dist3(first?use:prev,u+22)<1e-8
                && s[13]>=0 && s[14]>=0 && data->qpos[20]>=0 && data->qpos[21]>=0;
        gate<<std::setprecision(17)<<n<<","<<qualified<<","<<g<<","<<end<<","<<ready<<std::endl;
        if(ready){
          event(first?"offer":"resume");
          install=true;eligible=true;issued=true;
          std::copy_n(goal,3,prev);
          std::fill_n(step,4,0.);step[2]=dz;
        }else event("rejected");
      }
      if(eligible && !install && u[19]==51 && mju_dist3(prev,u+22)<1e-8)eligible=false;""",
    )
    s = once(
        s,
        "        ++seq;",
        """        if(eligible&&u[19]==51&&mju_dist3(prev,u+22)<1e-8){event("applied");eligible=false;}
        ++seq;""",
    )
    (out / "plant.cpp").write_text(s)
    (out / "design.json").write_text(
        json.dumps(
            dict(
                anchor="previous installed endpoint",
                qualify="all 800 B drives",
                matched="0 vs +10 mm, optional 5 then -3",
                no_reset_between_skills=True,
            )
        )
    )
    subprocess.run([sys.executable, out / "build.py", os.environ["W"], out / "build"], check=True)


def trials(block):
    if block == "pair":
        design = [(1, 8, False)]
    elif block == "confirm":
        design = [(0, 24, True), (2, -18, True), (3, 12, True)]
    elif block == "series":
        design = [(0, 24, True), (2, -18, True), (3, 12, True)]
    else:
        raise ValueError(block)
    result = {}
    for phase, shift, pace in design:
        for width in (14, 7):
            arms = [("H", 0, 0), ("C", 10, 0)] if block != "series" else [("S", 5, 0), ("D", 5, -3)]
            for role, d, z in arms[:: 1 if (phase + width) % 2 else -1]:
                result[f"{role}{width}_{phase}"] = dict(
                    spec(width, 28, phase, shift, pace, rounds=2), after=width, delta=d, again=z
                )
    return result


if __name__ == "__main__":
    if sys.argv[1] == "build":
        prepare()
    else:
        invoke(out, sys.argv[1], trials(sys.argv[1]), sys.argv[2:])
