"""Catalogue of complete recordings. IDs are resolved only through this index."""

import hashlib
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
    # Index only sealed paired batches. Rendering uses the existing read-only mobile path.
    for ledger in (root / "E005").glob("*/seal.json"):
        folder = ledger.parent
        try:
            schedule = json.loads((folder / "schedule.json").read_text())
            group = schedule["group"]
            kind = {"development": "E002B", "pilot": "E005-pilot", "confirmation": "E005"}[group]
            seal = json.loads(ledger.read_text())
            results = (folder / "results.jsonl").read_bytes()
            if hashlib.sha256(results).hexdigest() != seal["files"]["results.jsonl"]:
                continue
            for line in results.splitlines():
                row = json.loads(line)
                name = row["run"]
                if (
                    row["status"] != "complete"
                    or name not in seal["runs"]
                    or not name.startswith(folder.name + "_")
                    or Path(name).name != name
                ):
                    continue
                index[str(folder / "runs" / name)] = [
                    folder.name[:15],
                    kind,
                    row["arm"],
                    row["case"],
                    row["seed"],
                    row["reported"] and row["task_success"],
                ]
        except (OSError, ValueError, KeyError, TypeError):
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
    for kind in ("E003-R1", "E003-R2", "E003-S1", "E003-R3"):
        for file in (root / kind / "runs").glob("*/metrics.json"):
            try:
                folder = file.parent
                m = json.loads((folder / "manifest.json").read_text())
                r = json.loads(file.read_text())
                if (folder / "frames.jsonl").exists() or (folder / "sim.bin").exists():
                    name = " ".join([m["block"], m.get("group") or m["condition"], r["status"]])
                    index[str(folder)] = [
                        folder.name[:15],
                        kind,
                        name,
                        "none",
                        None,
                        r["status"] == "PASS",
                    ]
            except (ValueError, KeyError, OSError):
                continue
    return index


def replay(folder, category):
    if category.startswith("E003"):
        root = Path(folder)
        model = json.loads((root / "manifest.json").read_text())["model"]
        if (root / "frames.jsonl").exists():
            frames = [json.loads(line) for line in (root / "frames.jsonl").read_text().splitlines()]
        else:
            frames = list(raw_frames(root, 0.02))
            if frames:
                frames[-1]["state"] = "failed"
        if not frames or any(
            f["source"] != "native"
            or f["model"] != model
            or f["run"] != root.name
            or len(f["q"]) != 25
            for f in frames
        ):
            raise ValueError("Invalid E003 recording")
        return frames
    if category in ("E002B", "E005", "E005-pilot"):
        root = Path(folder)
        seal = json.loads((root.parents[1] / "seal.json").read_text())
        digest = (root / "sha256.json").read_bytes()
        if hashlib.sha256(digest).hexdigest() != seal["runs"][root.name]:
            raise ValueError("Unknown episode digest")
        for name in ("manifest.json", "frames.jsonl", "metrics.json"):
            if hashlib.sha256((root / name).read_bytes()).hexdigest() != json.loads(digest)[name]:
                raise ValueError("Changed episode")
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


def raw_frames(folder, period):
    import os

    from rua.studio.native import SCENE, NativeModel
    from rua.studio.native_stream import Reader

    model = NativeModel(Path(os.getenv("RUA_SIM_ROOT", "../wbc_mujoco_minimal")) / SCENE)
    if model.digest != json.loads((folder / "manifest.json").read_text())["model"]:
        raise ValueError("Native scene mismatch")
    yield from Reader(folder, model).read(period)


def inspect_run(folder):
    """The chart uses all native samples. Alignment uses WSL monotonic time."""
    metrics = json.loads((folder / "metrics.json").read_text())
    marks = {}
    prior = None
    request = None
    windows = []
    for line in (folder / "ros.jsonl").read_text().splitlines():
        t, k, v = json.loads(line)
        if k == "ee" and request is None:
            prior = v[0]
        elif (
            k in ("target_window", "policy_window")
            and request is not None
            and "E_cancel" not in marks
        ):
            windows.append((t, k, v))
        if k == "phase":
            marks.setdefault(v, t)
            if v == "R1_drift":
                marks["start"] = t
        elif k == "send":
            request = v
            marks["start"] = marks["requested"] = t
        elif k == "key" and v == "2":
            marks["HOLD request"] = t
        elif k == "mode" and v == "HOLD" and "HOLD request" in marks:
            marks.setdefault("HOLD ack", t)
        elif k == "abort_cause":
            marks["abort"] = t
    for m in metrics.get("motion", []):
        if m.get("rx"):
            marks["planner"] = m["rx"]
        if m.get("solver"):
            marks["solver"] = m["solver"]
    if (
        request
        and prior is not None
        and "solver" not in marks
        and folder.parents[1].name == "E003-R1"
    ):
        # Preserve interrupted R1 prefixes even if their metrics omit motion.
        from rua.evaluation.r1_request import match

        targets, matched, _ = match(windows, request, prior)
        if targets:
            marks["planner"] = min(t for t, _ in targets.values())
        if matched:
            marks["solver"] = min(matched.values())
    chain = metrics.get("chain", {})
    for k in ("callback", "read", "change", "last_apply"):
        if chain.get(k):
            marks[k] = chain[k]
    curves = []
    file = folder / "layers.jsonl"
    if file.exists():
        # Marker only if the selected policy carries the actual requested window.
        motions = metrics.get("motion", [])
        selected = set()
        if motions:
            from rua.evaluation.r2 import table

            spans = {
                (round(w["epoch"], 7), round(w["end"], 7)) for w in motions[0].get("windows", [])
            }
            for b in table(folder, "bridge"):
                if (round(b[74], 7), round(b[75], 7)) in spans and b[1] >= marks.get(
                    "requested", float("inf")
                ):
                    selected.add(b[6])
                    marks.setdefault("selected", float(b[1]))
        for line in file.open():
            r = json.loads(line)
            if r["payload"] and r["selected"] in selected:
                marks.setdefault("applied", r["apply_s"])
            curves.append([r["t"], r["selected"], r["applied"][2], r["opt"][2]])
    from rua.studio.diagnostic import diagnostics

    frames = list(raw_frames(folder, 0))
    return dict(
        events=marks,
        trace=[[f["wall"], f["ee"][2]] for f in frames],
        layers=curves,
        **diagnostics(folder, metrics, marks, frames),
    )


def native_demo(index, model):
    """Play a verified, completed WBC recording. Never execute a skill for Demo."""
    from rua.studio.native import digest

    candidates = []
    for key, (_, kind, _, _, _, passed) in index.items():
        if not passed or kind not in ("E003-R2", "E003-R1"):
            continue
        folder = Path(key)
        try:
            spec = json.loads((folder / "manifest.json").read_text())
            if (
                spec.get("model") != model
                or not spec.get("block", "").startswith("confirm")
                or spec.get("condition") not in ("E2", "H0")
            ):
                continue
            candidates.append(
                ((spec["condition"] != "E2", kind != "E003-R2", spec["started"]), key, kind)
            )
        except (KeyError, ValueError, OSError):
            continue
    for _, key, kind in sorted(candidates):
        folder = Path(key)
        try:
            hashes = json.loads((folder / "hashes.json").read_text())
            if any(
                digest(folder / p) != hashes[p]
                for p in ("manifest.json", "metrics.json", "frames.jsonl")
            ):
                continue
            frames = replay(key, kind)
            if (
                frames[-1]["mode"] == "HOLD"
                and any(f["mode"] == "WBC" and f.get("applied", 0) > 0 for f in frames)
                and all(a["t"] <= b["t"] for a, b in zip(frames, frames[1:], strict=False))
            ):
                return key, frames
        except (KeyError, ValueError, OSError):
            continue
    raise ValueError("没有匹配当前 Go2-X5 模型的完整 WBC 演示记录。可在回放页检查本地记录。")
