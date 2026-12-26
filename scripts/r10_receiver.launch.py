"""The diagnostic launch contains only an inert subscription process."""

import sys
from pathlib import Path


def generate_launch_description():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from r8_life import isolated

    isolated()
    from launch import LaunchDescription
    from launch.actions import ExecuteProcess

    return LaunchDescription(
        [
            ExecuteProcess(
                cmd=[
                    sys.executable,
                    "-Bu",
                    str(Path(__file__).with_name("r10_stream.py")),
                    "listen",
                ],
                name="r9_listener",
                output="screen",
            )
        ]
    )
