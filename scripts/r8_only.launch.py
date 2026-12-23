"""No control graph. Select just one installed action in the diagnostic namespace."""

import os
import runpy
import sys
from pathlib import Path


def generate_launch_description():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from r8_life import isolated

    isolated()
    from launch import LaunchDescription
    from launch.actions import DeclareLaunchArgument
    from launch_ros.actions import Node

    launch = (
        Path(os.environ["WBC_ROOT_R8"])
        / "install/share/go2_x5_ocs2/launch/go2_x5_ros_mpc.launch.py"
    )
    items = runpy.run_path(str(launch))["generate_launch_description"]().entities
    (planner,) = [
        x
        for x in items
        if isinstance(x, Node)
        and x.node_package == "go2_x5_planning"
        and x.node_executable == "ee_trajectory_node"
    ]
    names = {
        "ee_reference_mode",
        "ee_trajectory_file",
        "ee_trajectory_json_topic",
        "start_traj_tracking_topic",
    }
    args = [x for x in items if isinstance(x, DeclareLaunchArgument) and x.name in names]
    if len(args) != 4 or {x.name for x in args} != names:
        raise RuntimeError("unexpected launch arguments")
    return LaunchDescription([*args, planner])
