"""No ROS dependency. A returned parent cannot absolve its failed child."""

import subprocess
import sys

from rua.evaluation.lifecycle import outcome


def test_clean_parent_with_uncaught_callback_child_still_fails():
    parent = subprocess.run(
        [
            sys.executable,
            "-c",
            """import subprocess,sys
child=subprocess.run([sys.executable,'-c',"raise RuntimeError('callback')"])
print(child.returncode)
""",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    leaf = int(parent.stdout)
    assert leaf != 0 and "RuntimeError: callback" in parent.stderr
    assert outcome(parent.returncode, {"receiver": leaf}, {"receiver"}) == "FAILED"
    assert outcome(0, {}, {"receiver"}) == "UNKNOWN"
