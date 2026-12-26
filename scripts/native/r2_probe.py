"""System ROS observer. One request in flight, no changes to ROS payloads."""

import json
import os
import time

import r1_probe as prior
import ros_probe as base


class Trial(prior.Trial):
    def phase_file(self):
        try:
            path = self.out / "phase.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(dict(phase=self.phase, controller_mode=self.last.get("mode", "START")))
            )
            tmp.replace(path)
        except OSError:
            pass

    def log(self, k, v):
        super().log(k, v)
        if k in ("phase", "mode"):
            self.phase_file()

    def key(self, value):
        self.log("create", dict(value=value, pid=os.getpid(), seq=self.count["issued"]))
        self.count["issued"] += 1
        for side, items in [
            ("publisher", self.node.get_publishers_info_by_topic(base.KEY)),
            ("receiver", self.node.get_subscriptions_info_by_topic(base.KEY)),
        ]:
            for item in items:
                self.log(
                    side,
                    dict(
                        name=item.node_name, gid=list(item.endpoint_gid), qos=str(item.qos_profile)
                    ),
                )
        if self.owners(base.KEY) != [base.SIM] or self.node.count_publishers(base.KEY) != 1:
            raise RuntimeError("Busy")
        msg = base.String(data=value)
        self.log("key", value)
        self.keys.publish(msg)
        self.log("published", value)

    def start(self, name, args):
        if name == "wbc" and os.environ.get("RUA_OVERLAY"):
            if args[:2] != ["./run.sh", "wbc"]:
                raise ValueError("Unknown native command")
            os.environ["AMENT_PREFIX_PATH"] = (
                os.environ["RUA_OVERLAY"] + ":" + os.environ["AMENT_PREFIX_PATH"]
            )
            args = [
                "ros2",
                "launch",
                "go2_x5_ocs2",
                "go2_x5_ros_mpc.launch.py",
                "rviz:=true",
                "ee_reference_mode:=marker",
                *args[2:],
            ]
        super().start(name, args)
        self.log("child", dict(role=name, pid=self.children[-1].pid, wall=time.monotonic()))

    def guard(self):
        super().guard()
        if self.condition == "Z-":
            p = self.last["ee"][1]
            if abs(sum(x * x for x in p[3:]) - 1) > 1e-4 or p[2] - 0.01 <= 0:
                raise ValueError("Negative envelope")


if __name__ == "__main__":
    if os.environ.get("RMW_IMPLEMENTATION") != "rmw_fastrtps_cpp":
        raise SystemExit("RMW")
    req = prior.request
    prior.request = lambda name: req({"Z+": "C2", "Z-": "E2"}.get(name, name))
    base.Trial = Trial
    raise SystemExit(base.main())
