"""Offline admission or a private no-actuator fixture. No online execution entry."""

import sys
from pathlib import Path

from r7_common import require
from r12_life import PRIVATE
from r13_environment import island
from r16_baseline import ROOT


def test(mode, tag):
    require(mode in ("feedback", "receiver") and tag.isalnum(), "fixture name")
    folder = ROOT / (mode + "-" + tag)
    folder.mkdir()
    island(
        folder,
        Path(__file__).parent,
        mode,
        PRIVATE.split("lttng-sessiond")[0] + '\n/usr/bin/python3 -Bu "$2/r16_$3.py"\n',
    )
    print((folder / "summary.json").read_text()[:500])


if __name__ == "__main__":
    if sys.argv[1] == "check":
        from r16_reference import check

        check()
    else:
        test(*sys.argv[1:])
