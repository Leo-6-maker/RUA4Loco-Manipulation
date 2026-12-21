"""Read-only native/UI custody checks. No simulator or desktop launch."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from statistics import median

import numpy as np

from rua.evaluation.r1 import ROOT
from rua.evaluation.r2 import table
from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.archive import catalogue, inspect_run, replay
from rua.studio.feed import own
from rua.studio.native import SCENE, NativeModel, digest


def git_hash(commit, path):
    return hashlib.sha256(subprocess.check_output(["git", "show", commit + ":" + path])).hexdigest()


def check(ws, root):
    build = Path.home() / ".cache/rua-e003-r3/pair1"
    base = Path.home() / ".cache/rua-e003-r2"
    model = NativeModel(ws / SCENE)
    counts = {}
    with own(ws, ROOT / "outputs"):
        for d in sorted((root / "runs").iterdir()):
            spec = json.loads((d / "manifest.json").read_text())
            keys = {}
            for f, h in json.loads((d / "hashes.json").read_text()).items():
                assert digest(d / f) == h
            for k, h in spec["code"].items():
                key = (spec["git_commit"], k)
                if key not in cache:
                    cache[key] = git_hash(*key)
                assert cache[key] == h
            assert (
                not spec["git_dirty"]
                and model.digest == spec["model"]
                and spec["runner_mode"] == "batch"
            )
            for prefix, files in [
                (ws, spec["inputs"]),
                (ws, spec["pair"]["inputs"]),
                (build, spec["pair"]["products"]),
                (base, spec["trace_build"]["products"]),
                (ws, spec["trace_build"]["inputs"]),
            ]:
                for f, h in files.items():
                    assert digest(prefix / f) == h
            assert digest(build / "build.json") == spec["r3"]["build_sha256"]
            assert digest(ws / "build/mujoco/bin/rl_sim_mujoco") == spec["native_build"]["baseline"]
            assert digest(build.parent / "build_local.py") == spec["pair"]["probe"]
            raw = np.fromfile(d / "sim.bin", dtype="<f8").reshape(-1, 32)
            state = np.memmap(d / "samples.map", dtype="<f8", mode="r").reshape(-1, 32)
            assert np.array_equal(state[1 : len(raw) + 1], raw) and not state[0, 1]
            for name in ["sim2", "bridge", "rx", "update"]:
                v = table(d, name)
                keys[name] = len(v)
                if name == "sim2":
                    clocks = v[v[:, 3] == 10]
                    assert np.array_equal(clocks[:, 86], np.arange(1, len(raw) + 1))
                    assert np.array_equal(raw[:, 4:6], clocks[:, 5:7])
            metrics = json.loads((d / "metrics.json").read_text())
            assert metrics["exits"] == [0, 0]
            keys.update(
                raw=len(raw),
                gate=digest(root / "gates" / (d.name + ".json")),
                hashes=digest(d / "hashes.json"),
                exit=metrics["exits"],
            )
            counts[d.name] = keys
    return counts


def windows(root):
    results = []
    for f in sorted((root / "s2").glob("*/session.json")):
        r = json.loads(f.read_text())
        if r["stage"] == "check":
            continue
        assert (
            r["unchanged"] and r["worker_stopped"] and r["status"] == "PASS" and r["frames"] == 900
        )
        commit = {"before": "7529afa", "after": "8334f06"}[r["stage"]]
        for k, h in r["code"].items():
            assert git_hash(commit, k) == h
        assert r["resolution"] == [960, 600] and r["wsl"][0].endswith("9a020f01")
        summary = dict(
            stage=r["stage"],
            run=f.parent.name,
            sha=digest(f),
            commit=commit,
            camera=r["camera"],
            source=r["source"],
            slot=r["slot"],
            load=r["wsl"][1],
            encode=r["wsl"][2],
            decode=r["decode_ms"],
            seconds=r["elapsed"],
            paint=len(r["paint"]),
            hz=len(r["paint"]) / r["elapsed"],
            qt_ms=median(x[1] for x in r["paint"]),
            rendered=len(r["render"]),
            unique=len(set(x[0] for x in r["paint"])),
            index=r["final_index"],
        )
        summary.update(
            dict(
                zip(
                    ["fk", "scene", "render", "convert"],
                    [median(x[i] for x in r["render"]) for i in range(1, 5)],
                    strict=True,
                )
            )
        )
        results.append(summary)
    assert len(results) == 6 and all(
        x["camera"] == results[0]["camera"] and x["source"] == results[0]["source"] for x in results
    )
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("workspace", type=Path)
    ws = p.parse_args().workspace.resolve()
    root = ROOT / "outputs/E003-R3"
    out = run_dir(root, "verify")
    cache = {}
    print(out.name, flush=True)
    records = check(ws, root)
    write_json(out / "native.json", records)
    print("native", len(records), len(cache), flush=True)
    write_json(out / "s2.json", windows(root))
    counts = {}
    for k, (_, category, *_) in catalogue().items():
        if not category.startswith("E003"):
            continue
        frames = replay(k, category)
        assert frames and len(frames[-1]["q"]) == 25
        counts[category] = counts.get(category, 0) + 1
        if k.endswith(
            ("b7256cda", "c48e1730", "a352e684", "fa8d7a2a", "7c72fb80", "e984aecb", "df2b2b44")
        ):
            detail = inspect_run(Path(k))
            if k.endswith(("b7256cda", "fa8d7a2a")):
                assert detail["issue"] and "HOLD ack" not in detail["events"]
            write_json(
                out / (k[-8:] + ".json"),
                dict(issue=detail["issue"], events=detail["events"], track=detail["track"]),
            )
    write_json(out / "replay.json", dict(**revision(), counts=counts, verifier=digest(__file__)))
    print(counts)
