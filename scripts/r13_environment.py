"""Graph-free overlay and isolation checks. No calls to rclpy.init in A0."""

import os
import subprocess
import sys
from pathlib import Path

from r7_common import WS, require, sha, write
from r12_life import PRIVATE
from r13_registry import LIFE, NODE, ORIGINAL, ROOT, reserve

from rua.evaluation.lifecycle import outcome

SRC = ROOT / "source"
INSIDE = r"""
/usr/bin/python3 -Bu - "$2" <<'IMPORT'
import sys,os,json,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from r8_life import isolated
isolated()
import rclpy
from go2_x5_planning import ee_trajectory_node as m
from ocs2_msgs.msg import MpcObservation,MpcTargetTrajectories
from rclpy.utilities import get_rmw_implementation_identifier
from rclpy.impl.implementation_singleton import rclpy_implementation
for t in (MpcObservation,MpcTargetTrajectories):
    t.__class__.__import_type_support__()
    assert t.__class__._TYPE_SUPPORT
root=Path(os.environ['WBC_ROOT_R8'])/'install'
assert Path(m.__file__).is_relative_to(root) and get_rmw_implementation_identifier()=='rmw_fastrtps_cpp'
assert not rclpy.ok()
dev=sorted(os.listdir('/dev'))
assert not set(dev)-{'shm','null','zero','random','urandom','fd','stdin','stdout','stderr'}
paths=[Path(m.__file__),Path(sys.executable),Path(rclpy.__file__),Path(rclpy_implementation.__file__),
    root/'share/go2_x5_ocs2/config/task_floating.info',root/'share/go2_x5_ocs2/launch/go2_x5_ros_mpc.launch.py']
paths+=[Path(line.split()[-1]) for line in Path('/proc/self/maps').read_text().splitlines()
    if line.split()[-1].startswith('/') and any(s in line.split()[-1] for s in ('libfast','librmw','libocs2_msgs','_rclpy'))]
Path("import.json").write_text(json.dumps(dict(graph=False,devices=dev,manager=m.__file__,python=sys.version,
    class_name=m.EETrajectoryManager.__name__,overlay=os.environ['AMENT_PREFIX_PATH'],domain=os.environ['ROS_DOMAIN_ID'],
    files={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})))
IMPORT
"""


def island(out, script, slot, program, extra=None):
    env = dict(
        HOME=str(Path.home()),
        PATH="/usr/sbin:/usr/bin:/bin",
        LANG="C.UTF-8",
        WBC_ROS_DOMAIN_ID="168",
        WBC_ROOT_R8=str(WS.resolve()),
        MAPPED_USER=str(os.getuid()),
        PYTHONDONTWRITEBYTECODE="1",
        **(extra or {}),
    )
    for name in ("net", "mnt", "ipc", "pid"):
        env["OUTER_" + name] = os.readlink("/proc/self/ns/" + name)
    cmd = [
        "unshare",
        "-Urnimpf",
        "--kill-child",
        "--mount-proc",
        "bash",
        "-ec",
        program,
        "slot",
        str(out.resolve()),
        str(script.resolve()),
        slot,
    ]
    with (out / "island.log").open("xb") as log:
        subprocess.run(cmd, env=env, stdout=log, stderr=log, timeout=60, check=True)


def start():
    out = reserve(
        "A0",
        "preflight",
        ["private virtual devices and imports", "R12 setup failure", "no A1 until clean"],
    )
    island(out, Path(__file__).parent, "A0", PRIVATE.split("lttng-sessiond")[0] + INSIDE)
    require(sha(ORIGINAL) == NODE and sha(SRC / "receiver_lifecycle.py") == LIFE, "identity")
    checks = []
    for code in (0, 1):
        parent = subprocess.run(
            [
                sys.executable,
                "-c",
                "import subprocess,sys;print(subprocess.run([sys.executable,'-c','raise SystemExit('+sys.argv[1]+')']).returncode)",
                str(code),
            ],
            capture_output=True,
            timeout=5,
            text=True,
        )
        leaf = int(parent.stdout)
        result = outcome(parent.returncode, {"receiver": leaf}, {"receiver"})
        require(
            parent.returncode == 0 and code == leaf and result == ("FAILED" if code else "CLEAN"),
            "masked",
        )
        checks.append(dict(leaf=leaf, parent=parent.returncode, result=result))
    write(out / "counterexamples.json", checks)
    print(checks)


if __name__ == "__main__":
    start()
