"""Build an observation-only variant outside the repository. Leave all originals intact."""

import argparse
import hashlib
import json
import re
import shlex
import subprocess
from pathlib import Path

EXPECTED = "bab45d14a665cf42ee616af1b8cbf7905e435b7557a5f67ec9d991118817fcbe"
PROBE = r"""
#include <atomic>
#include <cstdlib>
#include <chrono>
#include <fcntl.h>
#include <unistd.h>
namespace rua_probe {
static std::atomic<unsigned long> inference{0}, received{0};
static unsigned long arm_applied=0, base_applied=0, coast=0;
static void capture(double sim, const double* q, int n) {
    if(n!=25 || !std::getenv("RUA_STATE_FILE")) return;
    static int fd=::open(std::getenv("RUA_STATE_FILE"),O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC,0600);
    if(fd<0) return;
    double row[32]={std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(),
                    sim,double(inference.load()),double(received.load()),double(arm_applied),
                    double(base_applied),double(coast)};
    for(int j=0;j<n;++j) row[j+7]=q[j];
    if(::write(fd,row,sizeof(row))!=sizeof(row)) { ::close(fd); fd=-1; }
}
}
"""


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def instrument(source):
    # Insert only counters and reads. The sample is taken inside the existing simulator lock.
    edits = [
        (r"^.*?actions\s*=\s*this->model->forward\(.*?;\s*$", "++rua_probe::inference;", 2),
        (r"^\s*ros_arm_target_valid_\s*= true;\s*$", "++rua_probe::received;", 1),
        (r"^\s*const bool use_target = .*?;\s*$", "if(use_target) ++rua_probe::arm_applied;", 1),
        (
            r"^\s*if \(wbc && locomotion\)\s*\{",
            "if(fresh) ++rua_probe::base_applied; else ++rua_probe::coast;",
            1,
        ),
        (r"^\s*PublishRosOdometry\(\);\s*$", "rua_probe::capture(d->time,d->qpos,m->nq);", 1),
    ]
    for pattern, statement, count in edits:
        source, n = re.subn(
            pattern, lambda m, extra=statement: m[0] + "\n" + extra + "\n", source, flags=re.M
        )
        if n != count:
            raise ValueError(f"Unexpected observation site count {n} for {pattern}")
    return PROBE + source


def build(root, out):
    if out.is_relative_to(Path(__file__).resolve().parents[2]) or out.is_relative_to(root):
        raise ValueError("Build to an external scratch directory")
    src = root / "src/ctrl/rl_sar/src/rl_sar/src/rl_sim_mujoco.cpp"
    if sha(src) != EXPECTED:
        raise ValueError(
            "Re-audit simulator observation sites before building a different revision"
        )
    work = root / "build/mujoco"
    meta = work / "CMakeFiles/rl_sim_mujoco.dir"
    flags = []
    for line in (meta / "flags.make").read_text().splitlines():
        if line.startswith(("CXX_FLAGS =", "CXX_DEFINES =", "CXX_INCLUDES =")):
            flags += shlex.split(line.split("=", 1)[1])
    out.mkdir(parents=True, exist_ok=True)
    obj = out / "telemetry.o"
    binary = out / "rl_sim_observed"
    cmd = shlex.split((meta / "link.txt").read_text())
    cmd[cmd.index("CMakeFiles/rl_sim_mujoco.dir/src/rl_sim_mujoco.cpp.o")] = str(obj)
    cmd[cmd.index("-o") + 1] = str(binary)
    subprocess.run(
        ["/usr/bin/c++", *flags, "-I", str(src.parent), "-x", "c++", "-c", "-", "-o", str(obj)],
        input=instrument(src.read_text()),
        text=True,
        cwd=work,
        check=True,
    )
    subprocess.run(cmd, cwd=work, check=True)
    record = {
        "sim_source": sha(src),
        "baseline": sha(work / "bin/rl_sim_mujoco"),
        "probe": sha(Path(__file__)),
        "binary": sha(binary),
        "flags": sha(meta / "flags.make"),
        "link": sha(meta / "link.txt"),
    }
    (out / "build.json").write_text(json.dumps(record, indent=2) + "\n")
    print(record)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    build(a.root.resolve(), a.out.resolve())
