"""Run matched offline replicas in one locked island. No shared state or messages."""

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path


def children():
    paths = json.loads(Path("paths.json").read_text())
    tasks = []
    for folder in paths:
        path = Path(folder)
        s = json.loads((path / "scenario.json").read_text())
        (path / "cache").mkdir()
        env = dict(
            os.environ,
            PH=str(s["phase"]),
            SHIFT=str(s["shift"]),
            DURATION=str(s["duration"]),
            OCS2_CODEGEN_DIR=str(path / "cache"),
        )
        with (path / "process.log").open("xb") as stream:
            proc = subprocess.Popen(
                [sys.executable, "-B", env["AGENT31"]],
                cwd=path,
                env=env,
                stdout=stream,
                stderr=stream,
            )
        tasks.append((path, proc))
    for path, proc in tasks:
        (path / "rc").write_text(str(proc.wait()))


def batch(mod, root, group, design):
    from trials import digest, save

    assert mod.ownership() == mod.FREE and __debug__
    d = root / group
    d.mkdir()
    paths = [root / s["id"] for s in design]
    save(d / "paths.json", list(map(str, paths)))
    files = dict(
        AGENT=root / "group31.py",
        AGENT31=root / "agent.py",
        WORKERPY=Path.cwd() / ".venv/bin/python",
        EXE=root / "build/testbed",
        SCENE=(mod.BENCH / "scene.xml").resolve(),
        TASK=Path(mod.TASK),
        URDF=Path(mod.URDF),
    )
    inputs = {
        str(p): digest(p)
        for p in [
            *files.values(),
            files["SCENE"].with_name("go2_x5.xml"),
            *root.glob("*.py"),
            root / "cal.json",
            d / "paths.json",
        ]
    }
    start = time.time_ns()
    for path, s in zip(paths, design, strict=True):
        assert not s["paced"] and s["method"] == "same" and s["brake"] == 360
        path.mkdir()
        save(path / "scenario.json", s)
        inputs[str(path / "scenario.json")] = digest(path / "scenario.json")
    save(d / "inputs.json", inputs)
    try:
        with mod.own(mod.WS, mod.legacy.native.r3.r2.OUT):
            mod.island(
                d,
                Path("scripts"),
                group,
                mod.PROGRAM,
                {k: str(v) for k, v in (files | dict(PACED=0, BRAKE=360, SAME=1)).items()},
            )
    except Exception:
        (d / "exception.log").write_text(traceback.format_exc())
        raise
    finally:
        post = mod.ownership()
        for p in paths:
            ok = (p / "rc").exists() and (p / "rc").read_text() == "0"
            stamp = dict(
                group=group, case=p.name, completed=ok, start=start, end=time.time_ns(), post=post
            )
            with (root / "islands.jsonl").open("a") as f:
                print(json.dumps(stamp), file=f)
            print(p.name, ok, post, flush=True)
        assert post == mod.FREE


if __name__ == "__main__":
    children()
