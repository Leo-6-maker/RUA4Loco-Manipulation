"""Budgeted X0b. Always enter private user, PID, IPC, network and mount spaces."""

import os
import subprocess
import sys
from pathlib import Path

from r8_campaign import ROOT, WS, read, require, sha, stage

ISLAND = r"""
ulimit -c 0
test "$$" = 1
for p in /dev/shm /tmp /run; do mount -t tmpfs tmpfs "$p"; done
ip link set lo up
test -z "$(ip route list)"
test -z "$(ls -A /dev/shm)"
for ns in net pid ipc mnt; do readlink "/proc/self/ns/$ns"; done
cat /proc/net/dev /proc/self/uid_map
ps -eo pid,ppid,pgid,cmd
source "$WBC_ROOT_R8/local_mujoco/env-local.sh"
cd "$1"
export HOME=/tmp ROS_HOME=/tmp/ros ROS_LOG_DIR="$1/logs"
mkdir -p "$ROS_HOME" "$ROS_LOG_DIR"
lttng-sessiond --group=root --no-kernel --daemonize
lttng create isolated --output="$1/trace"
lttng enable-channel -u --subbuf-size=256K --num-subbuf=4 chan
lttng enable-event -u -c chan 'ros2:*'
lttng start
rc=0
/usr/bin/python3 -Bu "$2" "$3" || rc=$?
lttng status
lttng stop
lttng destroy
ps -eo pid,ppid,pgid,cmd
exit "$rc"
"""


def diagnostic(n):
    require(1 <= n <= 4, "no repair qualified")
    deps = ["X0a"] if n == 1 else [f"D-{n - 1}"]
    if n > 1:
        status = read(ROOT / "state.json")["results"]
        require(status[deps[0]].startswith("CLEAN"), "check interruption first")
    env = dict(
        HOME=str(Path.home()),
        PATH="/usr/sbin:/usr/bin:/bin",
        LANG="C.UTF-8",
        WBC_ROS_DOMAIN_ID="168",
        WBC_ROOT_R8=str(WS.resolve()),
        MAPPED_USER=str(os.getuid()),
        PYTHONDONTWRITEBYTECODE="1",
    )
    for ns in ("net", "pid", "ipc", "mnt"):
        env["OUTER_" + ns] = os.readlink("/proc/self/ns/" + ns)
    with stage(f"D-{n}", deps, sha(ROOT / "B0/contract.json")) as (out, result):
        cmd = [
            "unshare",
            "-Urnimpf",
            "--kill-child",
            "--mount-proc",
            "bash",
            "-ec",
            ISLAND,
            "slot",
            str(out.resolve()),
            str(Path(__file__).with_name("r8_life.py").resolve()),
            str(n),
        ]
        with (out / "island.log").open("xb") as log:
            subprocess.run(cmd, env=env, stdout=log, stderr=log, check=True, timeout=60)
        data = read(out / "account.json")
        result.append(data["result"] + " isolated only; not exit qualification")


if __name__ == "__main__":
    diagnostic(int(sys.argv[1]))
