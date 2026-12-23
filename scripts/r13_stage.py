"""Resolve private ROS executables, leaf binaries, macro, bench and management offline."""

import os
from pathlib import Path

from r7_common import BENCH, R6, WS, read, require, sha, write
from r10_campaign import index
from r12_life import PRIVATE
from r13_environment import island
from r13_registry import BIN, LIFE, ROOT, reserve

PREFIX = ROOT / "staging-v2"
SCRIPT = Path(__file__).resolve().parent
PROBE = Path.home() / ".cache/rua-e003-r2"
CONTRACT = Path("../rua-sys0-r9/outputs/SYS0-R9/m01/M1-f1/contract.json")
PACKAGE = "go2_x5_planning"
BODY = (
    PRIVATE.split('cd "$1"')[0]
    + """
export AMENT_PREFIX_PATH="$RUA_OVERLAY:$AMENT_PREFIX_PATH"
export ROS_LOG_DIR="$1/logs" ROS_HOME=/tmp/ros
mkdir -p "$ROS_LOG_DIR" "$ROS_HOME"
cd "$1"
xvfb-run -a -s '-screen 0 800x600x24' /usr/bin/python3 -B - "$2" <<'PY'
import os,sys,json,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from r13_trial import private,build
from r13_manager import resolve
from ament_index_python.packages import get_package_prefix
import sys0_probe
private()
run,ros,manager=resolve()
def exe(package,name):
    binary=Path(get_package_prefix(package))/"lib"/package/name
    assert os.access(binary,os.X_OK)
    return [str(binary),hashlib.sha256(binary.read_bytes()).hexdigest()]
binaries={key:exe(pkg,key) for pkg,key in [
    ("go2_x5_planning","ee_trajectory_node"),("go2_x5_planning","ee_path_viz_node"),
    ("go2_x5_ocs2","go2_x5_ocs2_node"),
    ("ocs2_mobile_manipulator_ros","mobile_manipulator_mpc_node")]}
assert not ros.ok()
import inspect
trial=build(sys0_probe,"Q-D","no graph")
assert trial.action is sys0_probe.Trial.action and trial.close is sys0_probe.Trial.close
assert trial.exercise is not sys0_probe.Trial.exercise
Path('resolve.json').write_text(json.dumps(dict(binaries=binaries,graph=False,
    interpreter=sys.executable,manager=manager.__name__,life=run.__code__.co_filename,
    macro=inspect.getsourcefile(sys0_probe.Trial.exercise),mode="unshare-xvfb")))
PY
"""
)


def environment(root=ROOT):
    prefix = root / "staging-v2"
    return dict(
        WBC_ROS_DOMAIN_ID="72",
        R13_LIFE=str((root / "source/receiver_lifecycle.py").resolve()),
        RUA_OVERLAY=f"{prefix.resolve() / 'overlay'}:{PROBE}",
    )


def validate(root=ROOT, script=SCRIPT):
    prefix = root / "staging-v2"
    require(
        sha(CONTRACT)
        == read(CONTRACT.parent.parent / "seal.json")["M1-f1/contract.json"]
        == "2789bc1f51865f45901812944c931fca265c48b7273e62dfb484cbc3ce152e22",
        "frozen M1",
    )
    contract = read(CONTRACT)
    for path, h in (contract["sources"] | contract["scoring_files"]).items():
        require(sha(Path(path)) == h, path)
    require(sha(Path(environment(root)["R13_LIFE"])) == LIFE, "executor")
    (base,) = R6.glob("runs/*83e643a0")
    prior = read(base / "loaded.json")
    require(
        sha(BIN) == prior["fixed"]["sha"]
        and sha(BENCH / "go2_x5.xml") == read(base / "manifest.json")["sys0"]["model"],
        "build",
    )
    data = read(prefix / "resolve.json")
    for name, (exe, h) in data["binaries"].items():
        require(sha(Path(exe)) == h and (name not in prior or h == prior[name]["sha"]), name)
    require(
        Path(data["binaries"]["ee_trajectory_node"][0]).is_relative_to(prefix.resolve() / "overlay")
        and not data["graph"]
        and Path(data["macro"]) == script / "native/sys0_probe.py",
        "mapping",
    )
    return contract


def main():
    out = reserve(
        "staging-v2",
        "no-graph",
        [
            "Resolve original M0 provider and private lifecycle under domain 72 without init",
            "Separate missing overlay and changed OCS2 executables from actual graph failures",
            "Failure prohibits X. Resolution does not establish formal management authority.",
        ],
    )
    prefix = out / "overlay"
    mark = prefix / "share/ament_index/resource_index/packages" / PACKAGE
    mark.parent.mkdir(parents=True)
    mark.touch(exist_ok=False)
    pkg = prefix / "lib" / PACKAGE
    pkg.mkdir(parents=True)
    os.symlink(WS / "install/lib" / PACKAGE / "ee_path_viz_node", pkg / "ee_path_viz_node")
    entry = pkg / "ee_trajectory_node"
    entry.write_text(
        f"#!/usr/bin/python3\nimport sys\nsys.path.insert(0,{str(SCRIPT)!r})\nfrom r13_manager import launch\nlaunch()\n"
    )
    entry.chmod(0o700)
    env = environment()
    require(env.pop("WBC_ROS_DOMAIN_ID") == "72", "domain")
    island(out, SCRIPT, "staging-v2", "export WBC_ROS_DOMAIN_ID=72\n" + BODY, env)
    record(out)


def record(out):
    contract = validate()
    write(
        out / "sources.json",
        dict(
            inherited=sha(CONTRACT),
            level=contract["level"],
            scripts={k: sha(SCRIPT / k) for k in ["r13_trial.py", "r13_manager.py"]},
            overlay=index(out / "overlay"),
            approval="not implied by resolution",
        ),
    )


if __name__ == "__main__":
    main()
