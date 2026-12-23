"""Real OS children, no ROS, subscriber, simulator or device."""

import subprocess
import sys

import pytest

from rua.evaluation.lifecycle import Owned, outcome


def test_failed_leaf_is_not_hidden(tmp_path):
    p = Owned()
    code = "import subprocess,sys; q=subprocess.run([sys.executable,'-c','raise SystemExit(1)']); print(q.returncode)"
    child = p.start([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    leaf = int(child.stdout.readline())
    assert child.wait() == 0
    assert outcome(child.returncode, {"leaf": leaf}, {"leaf"}) == "FAILED"
    assert outcome(0, {}, {"leaf"}) == "UNKNOWN"
    assert outcome(0, {"leaf": 0}, {"leaf"}, traceback=True) == "FAILED"
    assert outcome(0, {"leaf": 0}, {"leaf"}, complete=False) == "UNKNOWN"
    assert p.close(child).signals == ()


def test_cleanup_once():
    group = Owned()
    p = group.start(
        [
            sys.executable,
            "-u",
            "-c",
            "import signal,time,sys;signal.signal(2,lambda *_:sys.exit(0));print(1);time.sleep(6)",
        ],
        stdout=subprocess.PIPE,
    )
    assert p.stdout.readline()
    first = group.close(p)
    assert first.signals == ("SIGINT",) and first.code == 0
    assert group.close(p) is first
    assert outcome(0, {"leaf": 0}, {"leaf"}) == "CLEAN"


def test_timeout_and_foreign():
    other = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(.25)"])
    g = Owned()
    with pytest.raises(ValueError, match="unowned"):
        g.close(other)
    assert other.poll() is None
    p = g.start(
        [
            sys.executable,
            "-u",
            "-c",
            "import signal,time;signal.signal(2,signal.SIG_IGN);print(1);time.sleep(6)",
        ],
        stdout=subprocess.PIPE,
    )
    assert p.stdout.readline()
    assert g.close(p, timeout=0.05).signals == ("SIGINT", "SIGTERM")
    assert other.wait() == 0
    assert outcome(0, {"leaf": 0}, {"leaf"}, forced=True) == "FAILED"
