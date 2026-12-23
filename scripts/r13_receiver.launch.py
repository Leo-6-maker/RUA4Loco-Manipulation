"""The diagnostic launch contains the installed marker manager in isolated WBC to HOLD replay."""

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
                    str(Path(__file__).with_name("r13_stream.py")),
                    "listen",
                ],
                name="r13_listener",
                output="screen",
            )
        ]
    )
