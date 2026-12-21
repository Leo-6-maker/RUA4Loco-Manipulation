"""Catalogue of complete recordings. IDs are resolved only through this index."""

import json
from math import dist
from pathlib import Path

from rua.studio.session import load_frames


def catalogue(root=Path("outputs")):
    episodes = []
    for category in ("E002", "skills", "playground"):
        for file in (root / category).glob("*/metrics.json"):
            episodes.append(file.parent)
    index = {}
    for folder in sorted(episodes, key=lambda p: p.name, reverse=True):
        try:
            m = json.loads((folder / "manifest.json").read_text())
            result = json.loads((folder / "metrics.json").read_text())
            ok = result["reported"] and result["task_success"] is not False
            index[str(folder)] = [
                folder.name[:15],
                folder.parent.name,
                m["task"],
                m["fault"],
                m["seed"],
                ok,
            ]
        except (ValueError, KeyError, OSError):
            continue
    for file in (root / "E003").glob("*/metrics.json"):
        try:
            summary = json.loads(file.read_text())
            if (file.parent / "frames.jsonl").exists():
                index[str(file.parent)] = [
                    file.parent.name[:15],
                    "E003",
                    summary["trial"],
                    "none",
                    None,
                    summary["reported"],
                ]
        except (ValueError, KeyError, OSError):
            continue
    for folder in sorted((root / "E001").glob("*"), reverse=True):
        for file in sorted(folder.glob("*/*/*/metrics.json")):
            try:
                mode, fault, seed = file.parent.relative_to(folder).parts
                ok = json.loads(file.read_text())["task_success"]
                index[str(file.parent)] = [folder.name[:15], "mock", mode, fault, int(seed), ok]
            except (ValueError, KeyError, OSError):
                continue
    return index


def replay(folder, category):
    if category == "E003":
        root = Path(folder)
        model = json.loads((root / "manifest.json").read_text())["model"]
        frames = [json.loads(line) for line in (root / "frames.jsonl").read_text().splitlines()]
        if not frames or any(
            f["source"] != "native"
            or f["model"] != model
            or f["run"] != root.name
            or len(f["q"]) != 25
            for f in frames
        ):
            raise ValueError("Invalid E003 recording")
        return frames
    if category != "mock":
        return load_frames(Path(folder))
    # E001 has no joint state. Show only the discrete observed samples.
    events = [json.loads(line) for line in (Path(folder) / "events.jsonl").read_text().splitlines()]
    skill = "-"
    history = []
    frames = []

    def xyz(p):
        return [p[k] for k in ("x", "y", "z")]

    for e in events:
        data = e["data"]
        if e["kind"] == "request":
            skill = data["skill_name"]
        elif e["kind"] in ("reset", "result"):
            if e["kind"] == "reset":
                o = data["initial"]
            else:
                o = data["evidence"]["after"]
                history.append([o["timestamp"], skill, data["failure_code"] or data["status"]])
            robot = o["robot"]
            obj = o["objects"]["red_cube"]
            cube = xyz(obj["pose"])
            ee = xyz(robot["ee"])
            frames.append(
                dict(
                    source="mock",
                    skill=skill,
                    events=history[-10:],
                    t=o["timestamp"],
                    ee=ee,
                    err=1000 * dist(cube, ee),
                    width=robot["gripper_width"],
                    held=obj["held"],
                    base=xyz(robot["base"]),
                    cube=cube,
                    state="sample",
                    name="E001",
                )
            )
    return frames
