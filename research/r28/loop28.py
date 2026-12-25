"""Real installed manager, MPC and MRT. Private simulation consumer only."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from paired import obj
from port27 import MPC, PROGRAM, TASK, URDF, WS, island, legacy, own, ownership, write
from r7_common import BENCH

o = Path(os.environ["O"])
root = o / os.getenv("RIG28", "loop")
src = Path(__file__).parent


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def prepare():
    r = o / "lab"
    root.mkdir()
    shutil.copyfile(r / "build.py", root / "build.py")
    shutil.copyfile(r / "solver.cpp", root / "solver.cpp")
    (root / "build").mkdir()
    shutil.copyfile(r / "build/solver.o", root / "build/solver.o")
    s = (r / "plant.cpp").read_text()

    def swap(a, b, value):
        nonlocal s
        i = s.index(a)
        s = s[:i] + value + "\n" + s[s.index(b, i) :]

    swap(
        "// R26",
        "#include",
        "// Simulation only, commands from installed OCS2 via inherited FD, no hardware.",
    )
    swap(
        '#include "async_driver.hpp"',
        "int main",
        """#include <thread>
#include <sys/socket.h>
using Micros=std::chrono::microseconds;
double now(){return std::chrono::duration<double>(Timer::now().time_since_epoch()).count();}""",
    )
    swap(
        "  const int study=",
        "  char err",
        """  const int span=1500,rounds=std::stoi(std::getenv("ROUNDS"));
  check(rounds>=1&&rounds<=2,"epochs");
  const int sock=std::stoi(std::getenv("PAIR_FD"));
  double last=0,born=0,history[21][12]={};
  Timer::time_point start;""",
    )
    swap("  auto *api", "  std::ofstream f", "")
    swap("  bool paced", "  int seq", "")
    swap(
        "      if (drive == entry)", "      if (dog.rl_init_done", (src / "channel.inc").read_text()
    )
    s = (
        s.replace(",B=entry+200,send=B+800", "")
        .replace("  if(pipeline){pipeline->drain();pipeline.reset();}", "")
        .replace("  finish_solver(api);", "")
    )
    if root.name == "line":
        s = s.replace("begin+span*rounds", "begin+span*rounds+extra").replace(
            "const int cycles=",
            'const int extra=std::stoi(std::getenv("EXTEND")); const int cycles=',
        )
        s = s.replace(
            "std::max(0,(drive-begin)/span)", "std::min(1,std::max(0,(drive-begin)/span))"
        )
        s = s.replace("if(n==1002)", "if(n==1002+epoch*extra)").replace(
            "if(mode==3&&n>=1458", "if(mode==3&&!epoch&&n>=1458"
        )
        s = s.replace("if(mode==2){\n    check(now()", "if(mode==2){\n    check(now()")
        assert "1002+epoch" in s
    (root / "plant.cpp").write_text(s)
    subprocess.run(
        [sys.executable, root / "build.py", os.environ["W"], root / "build", "plant", "link"],
        check=True,
    )


def run(name):
    frozen = obj(Path(os.environ["F"]) / "identity.json")["frozen"]
    bridge = next(k for k in frozen if k.endswith("/go2_x5_ocs2_node"))
    assert all(sha(p) == h for p, h in frozen.items())
    for p, h in obj(root / "build/sha.json").items():
        assert sha(p) == h
    d = root / name
    d.mkdir()
    shutil.copyfile(src / "ros28.py", d / "ros28.py")
    cmd = PROGRAM.replace("$1/../tools/owner.py", "$1/ros28.py")
    study, window, rounds, phase, shift = name.split("_")[:5]
    params = dict(
        R24_ISLAND="1",
        TASK=str(TASK),
        URDF=str(URDF),
        MPC=str(MPC),
        BRIDGE=bridge,
        EXE=str(root / "build/testbed"),
        SCENE=str((BENCH / "scene.xml").resolve()),
        STUDY=study,
        WINDOW=window,
        ROUNDS=rounds,
        PH=phase,
        SHIFT=shift,
    )
    if root.name == "line":
        op = name.split("_")[5]
        assert op in ["H", "C", "D", "S", "A", "B", "R", "Z", "Q", "Y"] and rounds == "2"
        params.update(
            OP=op,
            EXTEND="6080" if op in ("R", "Z", "Q", "Y") else "760" if op in ("H", "C") else "1520",
        )
    clean = dict(processes=[], released_after_check=3)
    assert ownership() == clean
    write(
        d / "scenario.json",
        dict(
            ownership=clean,
            env=params,
            source=sha(d / "ros28.py"),
            git=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        ),
    )
    try:
        with own(WS, legacy.native.r3.r2.OUT):
            island(d, Path("scripts"), name, cmd, params)
    finally:
        write(d / "after.json", ownership())
        assert ownership() == clean
    print(name, obj(d / "events.json")[-4:], flush=True)


if __name__ == "__main__":
    for k in sys.argv[1:]:
        if k == "build":
            prepare()
        else:
            run(k)
