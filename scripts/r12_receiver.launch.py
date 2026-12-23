"""The diagnostic launch contains the installed marker manager in dual-state marker wait."""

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
                    str(Path(__file__).with_name("r12_stream.py")),
                    "listen",
                ],
                name="r12_listener",
                output="screen",
            )
        ]
    )
