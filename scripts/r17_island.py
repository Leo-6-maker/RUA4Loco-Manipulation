"""No hardware routes. Run the installed planner/solver or a publisher test in R13 isolation."""

import sys
from pathlib import Path

from r7_common import WS, git, require, sha, write
from r12_life import PRIVATE
from r13_environment import island

OUT = Path("outputs/SYS0-R17/c01")
TASK = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
MPC = WS / "install/lib/ocs2_mobile_manipulator_ros/mobile_manipulator_mpc_node"
URDF = WS / "install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"


def run(mode, tag):
    require(
        mode in ("r16_feedback", "r17_feed", "r17_mpc", "r17_preview", "r17_faults")
        and tag.isalnum(),
        "fixture",
    )
    folder = OUT / (mode + "-" + tag)
    folder.mkdir()
    script = Path("scripts") / (mode + ".py")
    write(
        folder / "inputs.json",
        dict(
            revision=git("rev-parse", "HEAD"),
            status=git("status", "--porcelain"),
            inputs={
                str(p): sha(p) for p in [script, TASK, MPC, URDF, *Path("scripts").glob("r17*.py")]
            },
            tag=tag,
        ),
    )
    program = (
        PRIVATE.split("lttng-sessiond")[0]
        + """
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
export OCS2_CODEGEN_DIR="$1/cache" OPENBLAS_NUM_THREADS=1
/usr/bin/python3 -Bu "$2/$3.py"
"""
    )
    island(
        folder,
        script.parent,
        mode,
        program,
        dict(TASK=str(TASK), MPC=str(MPC), URDF=str(URDF), TAG=tag),
    )
    print((folder / "summary.json").read_text()[:360])


if __name__ == "__main__":
    run(*sys.argv[1:])
