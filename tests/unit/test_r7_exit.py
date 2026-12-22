"""No ROS. A supervisor can report zero despite a failing child."""

import subprocess
import sys
from dataclasses import replace

import pytest

from rua.evaluation.exit_review import Shutdown, classify_exit


@pytest.fixture
def baseline():
    return Shutdown(
        roots=(0, 0),
        launcher=0,
        signals=(1, 1, 1),
        hold_calls=1,
        ack=True,
        late=0,
        pending=0,
        protection=False,
        halt_before_signal=True,
        clean_nodes=3,
        failure_after_signal=False,
        error=False,
        traceback=False,
        sim_end=True,
        order_ok=True,
    )


def test_parent_status_is_insufficient(baseline):
    parent = subprocess.run(
        [
            sys.executable,
            "-c",
            "import subprocess, sys; print(subprocess.run([sys.executable,'-c','raise SystemExit(1)']).returncode)",
        ],
        timeout=5,
        capture_output=True,
        text=True,
        check=False,
    )
    assert parent.returncode == 0 and int(parent.stdout) == 1
    actual = replace(
        baseline,
        launcher=parent.returncode,
        clean_nodes=2,
        failure_after_signal=True,
        error=True,
        traceback=True,
    )
    assert classify_exit(actual) == "NODE_EXCEPTION_ON_EXIT"


@pytest.mark.parametrize(
    ("diff", "status"),
    [
        ({}, "CLEAN"),
        (dict(hold_calls=2), "DUPLICATE_EXIT"),
        (dict(signals=(1, 2, 1)), "DUPLICATE_EXIT"),
        (dict(signals=(1, 1, 0)), "MISSING_EXIT_EVIDENCE"),
        (dict(protection=True, traceback=True), "PROTECTION"),
        (dict(pending=1), "UNRESOLVED_CONTROL"),
        (dict(late=1), "UNRESOLVED_CONTROL"),
        (dict(ack=False), "UNRESOLVED_CONTROL"),
        (dict(halt_before_signal=False), "UNRESOLVED_CONTROL"),
        (dict(order_ok=False), "MISSING_EXIT_EVIDENCE"),
        (dict(clean_nodes=2), "MISSING_EXIT_EVIDENCE"),
        (dict(sim_end=False), "MISSING_EXIT_EVIDENCE"),
        (dict(traceback=True), "PROCESS_FAILURE"),
        (dict(launcher=1), "PROCESS_FAILURE"),
        (dict(roots=(0, 1)), "PROCESS_FAILURE"),
    ],
)
def test_no_exit_credit(baseline, diff, status):
    assert classify_exit(replace(baseline, **diff)) == status
