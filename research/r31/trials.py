"""Run one independent cold MuJoCo/OCS2 generator at a time, with no ROS or reachable hardware."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

o, y, rig, p30 = [Path(os.environ[k]) for k in ("O", "Y", "B", "P30")]
bench = rig / "rig"


def obj(p):
    return json.loads(p.read_text())


def save(p, x):
    with p.open("x") as f:
        json.dump(x, f, indent=2, allow_nan=False)


def digest(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify():
    for path, h in (obj(bench / "build/sha.json") | obj(p30 / "identity.json")["frozen"]).items():
        assert digest(path) == h, path
    assert (p30 / "STOP").exists() and digest(
        p30.parent / "SHA256SUMS"
    ) == "8f7719613afa206a256f2fb4b2b1661751a4e57b1153c027a94231ff5c11df90"
    assert (
        digest(o / "task.md") == "33606e1ce13944b45c7416011a2ab5f7fc0b152dfab5f58de9d33869161668b2"
    )


def setup(d):
    (d / "build").mkdir(parents=True)
    for name in ["launch.py", "build.py", "cal.json", "build/testbed"]:
        shutil.copy2(bench / name, d / name)
    shutil.copy2(rig / "agents/agent.py", d / "agent.py")
    shutil.copy2(y / "controller.py", d / "script27.py")


def spec(
    key, ph, shift, wait, arm, task="z", paced=False, bias=(0.00031, 0.00006, 0.0), threshold=0.34
):
    return dict(
        id=key + "_" + arm,
        token=int(hashlib.sha256((key + arm).encode()).hexdigest()[:7], 16),
        agent="script",
        phase=ph,
        shift=shift,
        wait=wait,
        method="same",
        paced=paced,
        brake=360,
        duration=360 + wait + 380 + (740 if task == "via" else 360) + 245,
        task=task,
        bias=bias,
        threshold=threshold,
        strategy=arm,
    )


def run(d, design):
    verify()
    if not d.exists():
        setup(d)
    sys.path.insert(0, str(d))
    import launch

    assert digest(d / "script27.py") == digest(y / "controller.py")
    for s in design:
        name = s["id"]
        if (d / name).exists():
            assert obj(d / name / "scenario.json") == s
            assert any(
                json.loads(line)["case"] == name
                for line in (d / "islands.jsonl").read_text().splitlines()
            )
            continue
        try:
            launch.run(d, name, s)
        except RuntimeError:
            assert launch.ownership() == launch.FREE
            if not (d / name / "exception.log").exists():
                raise
            print("retained stop", name, flush=True)


if __name__ == "__main__":
    d = o / sys.argv[1]
    if len(sys.argv) > 2:
        design = [
            spec("d" + str(j), ph, shift, w, arm)
            for j, (ph, shift, w) in enumerate([(1, 8, 10), (0, -30, 500), (2, 22, 1000)])
            for arm in sys.argv[2]
        ]
        save(d.with_suffix(".json"), design)
    run(d, obj(d.with_suffix(".json")))
