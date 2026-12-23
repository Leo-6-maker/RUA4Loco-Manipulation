"""Keep the offline CLI free of indirect engine imports through older evaluation scripts."""

import subprocess
import sys


def test_offline_module_boundary():
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            """import sys
sys.path.insert(0, 'scripts')
import r10_offline
assert not set(sys.modules).intersection({'mujoco','rospy','rclpy'})""",
        ],
        capture_output=True,
        text=True,
    )
    assert probe.returncode == 0, probe.stderr
