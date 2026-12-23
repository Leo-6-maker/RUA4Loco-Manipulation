"""Inner process of the isolated lifecycle test only."""

import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))


def isolated():
    if os.getuid() != 0 or Path("/proc/self/uid_map").read_text().split() != [
        "0",
        os.environ["MAPPED_USER"],
        "1",
    ]:
        raise RuntimeError("expected only an unprivileged user mapping")
    for name in ("pid", "ipc", "net", "mnt"):
        if os.readlink("/proc/self/ns/" + name) == os.environ["OUTER_" + name]:
            raise RuntimeError(name)
    if [
        line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]
    ] != ["lo"]:
        raise RuntimeError("external route")
    for path in ("/tmp", "/run", "/dev/shm"):
        if not any(
            line.split()[1:3] == [path, "tmpfs"]
            for line in Path("/proc/mounts").read_text().splitlines()
        ):
            raise RuntimeError("shared mount")
    if os.environ["ROS_DOMAIN_ID"] != "168" or os.environ["FASTDDS_BUILTIN_TRANSPORTS"] != "SHM":
        raise RuntimeError("unexpected DDS")


def processes():
    result = {}
    for d in Path("/proc").glob("[0-9]*"):
        try:
            parts = (d / "stat").read_text().rsplit(")", 1)[1].split()
            result[d.name] = dict(
                parent=parts[1],
                pgid=parts[2],
                session=parts[3],
                start_tick=parts[19],
                cmd=(d / "cmdline").read_bytes().replace(b"\0", b" ").decode(),
            )
        except FileNotFoundError:
            continue
    return result


def baseline(mode):
    import rclpy

    rclpy.init()
    ex = rclpy.get_global_executor()
    print(sys.version, rclpy.__file__, type(ex), flush=True)
    if mode == "empty":
        ex.spin_once(timeout_sec=0.05)
        rclpy.shutdown()
        print("CLOSED", flush=True)
        return
    node = rclpy.create_node("r8_empty", enable_rosout=False, start_parameter_services=False)
    print("EMPTY READY", flush=True)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


def observe(n):
    from rua.evaluation.lifecycle import Owned, outcome

    root = Path(os.environ["WBC_ROOT_R8"])
    py = "/usr/bin/python3"
    manager = root / "install/lib/go2_x5_planning/ee_trajectory_node"
    marker = "EE reference manager -> /mobile_manipulator_mpc_target (marker)"
    cmd, ready = {
        "1": ([py, "-Bu", __file__, "empty"], "CLOSED"),
        "2": ([py, "-Bu", __file__, "node"], "EMPTY READY"),
        "3": (
            [
                str(manager),
                "--ros-args",
                "-r",
                "__node:=go2_x5_ee_trajectory_manager",
                "-p",
                "mode:=marker",
            ],
            marker,
        ),
        "4": (["ros2", "launch", str(HERE / "r8_only.launch.py")], marker),
    }[n]
    before = processes()
    print(json.dumps(before), flush=True)
    group = Owned()
    path = Path("child.log")
    start = time.monotonic_ns()
    with path.open("xb") as log:
        child = group.start(cmd, stdout=log, stderr=log)
        try:
            for _ in range(800):
                if ready in path.read_text(errors="replace") or child.poll() is not None:
                    break
                time.sleep(0.025)
            active = processes()
            if n == "1":
                child.wait(timeout=5)
            elif child.poll() is None:
                time.sleep(1)
        finally:
            closed = group.close(child)
    finished = time.monotonic_ns()
    body = path.read_text(errors="replace")
    leaf = closed.code
    if n == "4":
        leaf = 0 if "[ee_trajectory_node-1]: process has finished cleanly" in body else None
        if "process has died" in body:
            leaf = 1
    result = outcome(
        closed.code,
        {"required": leaf},
        {"required"},
        traceback="Traceback" in body,
        forced=len(closed.signals) > 1,
        complete=ready in body,
    )
    record = dict(
        before=before,
        during=active,
        after=processes(),
        pid=child.pid,
        start=start,
        finished=finished,
        ready=ready in body,
        closure=asdict(closed),
        leaf=leaf,
        result=result,
    )
    Path("account.json").write_text(json.dumps(record, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    isolated()
    mode = sys.argv[1]
    if mode in ("empty", "node"):
        baseline(mode)
    else:
        observe(mode)
