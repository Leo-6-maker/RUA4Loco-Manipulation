"""Immutable assignments. New run ids on every intervention, one unshared island at a time."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

OUT = Path(os.environ["O"])
Y = Path(__file__).parent


def spec(idx, goals=(5, 2), wait=10, law=2, phase=1, shift=8, silent=False, **kw):
    ts = [i * (360 + wait) for i in range(len(goals))]
    return dict(
        token=int(hashlib.sha256(idx.encode()).hexdigest()[:7], 16),
        id=idx,
        goals_mm=goals,
        at=ts,
        duration=ts[-1] + 380,
        brake=360,
        method="same",
        paced=True,
        phase=phase,
        shift=shift,
        law=law,
        correction=[0, 0, 0],
        silent=silent,
        **kw,
    )


def pilots():
    return [spec("T0"), spec("T1", (5, 2, 0, 4, 0), 0), spec("T2", (4, 0, 4, 0, 4), 0, 1)]


def run(cases, label, select=(), folder="rig"):
    rig = OUT / folder
    sys.path.insert(0, str(rig))
    import launch

    manifest = OUT / (label + ".json")
    if not manifest.exists():
        manifest.write_text(json.dumps(cases, indent=2, allow_nan=False))
    assert json.loads(manifest.read_text()) == json.loads(json.dumps(cases))
    if not (rig / "agent.py").exists():
        shutil.copyfile(Y / "driver27.py", rig / "agent.py")
    assert (Y / "driver27.py").read_bytes() == (rig / "agent.py").read_bytes()
    for s in cases:
        k = s["id"]
        if select and k not in select:
            continue
        assert not (rig / k).exists()
        with (OUT / "starts.jsonl").open("a") as f:
            print(
                json.dumps(
                    dict(
                        name=k,
                        group=label,
                        revision=subprocess.check_output(
                            ["git", "rev-parse", "HEAD"], text=True
                        ).strip(),
                        dirty=subprocess.check_output(["git", "status", "--porcelain"], text=True),
                        folder=folder,
                    )
                ),
                file=f,
            )
        launch.run(rig, k, s)


if __name__ == "__main__":
    run(pilots(), "pilots", sys.argv[1:])
