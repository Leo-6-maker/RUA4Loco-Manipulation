"""Matched feedback tasks. Uses either local dispatch, recorded tool-call format, or XR."""

import os
import shutil
import sys
from pathlib import Path

from chain27 import C
from run27 import OUT, Y, run, spec


def stage(folder):
    root = OUT / folder
    if root.exists():
        return
    root.mkdir()
    (root / "build").mkdir()
    for name in ("build/testbed", "cal.json", "build.py", "launch.py"):
        shutil.copy2(OUT / "rig" / name, root / name)
    for src in [Y / "script27.py", Y / "xr27.py", Path("src/rua/harness/session_tools.py")]:
        shutil.copyfile(src, root / src.name)
    if folder.startswith("xr"):
        # The verified R18 environment lives outside the read-only installed robot workspace.
        # Keep the numeric Agent channel local to this island.
        p = root / "launch.py"
        home = Path(os.environ["XR"])
        s = p.read_text().replace(
            'Path.cwd() / ".venv/bin/python"', f'Path("{home}/xrenv/bin/python")'
        )
        s = s.replace(
            "unset PYTHONPATH",
            f'unset PYTHONPATH\\nexport XR27="{home}/xr" GRPC_DNS_RESOLVER=native',
        )
        p.write_text(s)


def job(name, task="normal", agent="direct", phase=1, shift=8, law=2):
    a, b, wait = dict(
        normal=(5, 2, 100),
        change=(5, 3.5, 100),
        same=(5, 2, 100),
        retry=(5, 2, 100),
        out=(20, 0, 0),
        inflight=(5, 2, 100),
        release=(5, 2, 100),
        adaptive=(5, 2, 1000),
        compare=(5, 2, 500),
        **{"return": (4, 0, 200)},
    )[task]
    x = spec(name, (a, b), wait, law, phase, shift, task=task, agent=agent)
    x["correction"] = C
    if task == "out":
        x["duration"] = 370
    if task == "adaptive":
        x["duration"] += 400
    if task == "release":
        x["duration"] += 215
    return x


def cases(label):
    if label == "trial":
        return [job("Demo")]
    if label == "xr":
        return [job("XR_" + k, k, "xr") for k in ("normal", "change", "retry", "return")]
    if label == "tool":
        work = [
            job("D_" + k, k)
            for k in (
                "normal",
                "return",
                "change",
                "same",
                "retry",
                "out",
                "inflight",
                "release",
                "adaptive",
            )
        ]
        work.append(job("ToolReplay", "normal", "replay"))
        return work
    if label == "contrast":
        return [
            job("C_" + name + str(law), "compare", "direct", ph, sh, law)
            for name, ph, sh in [("a", 0, -12), ("b", 2, 16), ("c", 1, -28)]
            for law in ([1, 2] if name != "b" else [2, 1])
        ]
    raise ValueError(label)


if __name__ == "__main__":
    label = sys.argv[1]
    folder = "xr" if label == "xr" else "agents"
    stage(folder)
    run(cases(label), label, sys.argv[2:], folder)
