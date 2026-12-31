"""Immutable, local evidence adapters. No transport, engine or launcher imports."""

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from research.r37.records import J1, REPORT, ROOT, check, data, rows, sha

BASE = REPORT / "supplement"
SCENE = ROOT / "research/r34/scenes/scene_two_station.xml"
PINS = {
    "D": "f8b7b86b2b2d18dba8c1f74cfbca3df2665cf8a23ebb239e7dfce3b5999548c2",
    "V": "a9bfdf603d2a677f06d9f2c1daea7e0b52bc41907a94346feb9c4537dad9278a",
    "J1": "50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182",
}
STOP = "6eddd15fa7536783f66349e84b2c0fb523294225756f1a531a2bb1c7ee6e3a0b"
ASSETS = ["states.bin", "events.csv", "targets.csv", "ticks.bin", "markers.csv"]
STREAMS = [
    "record.json",
    "feed.bin",
    "decisions.csv",
    "policy.bin",
    "gate_evidence.json",
    "causal.json",
]
OLD = ["agent_report.json", "scenario.json"]
BOUNDARY = [
    "settlement.json",
    "published.json",
    "caller.json",
    "recovered.json",
    "physical.json",
    "termination.json",
]


def pin():
    st = Path.home() / ".local/state/rua/r37-progress-20261229-v1"
    check(sha(st / "STOP") == STOP and data(st / "STOP")["order"] == 17, "missing STOP")
    for q in "DV":
        info = data(REPORT / q / "stage.json")
        check(
            info["spent"] == sha(st / (q + ".spent"))
            and info["session"] == sha(st / "session.json"),
            "receipt",
        )
    check(sha(SCENE) == "a24203efa44762cf10bb0c60d44de2ef8650e2fc95fb7837a167a2ae5f98275a", "scene")
    check(
        sha(REPORT / "manifest.json")
        == "03d1f4225f23ab8289009cf266221e05bbf6789eb2ba6ca7e63ffea8b067c64e",
        "base",
    )
    for f, h in data(REPORT / "manifest.json")["files"].items():
        check(sha(ROOT / f) == h, "G4 source changed: " + f)


def observed(groups=("D", "V", "J1", "R34")):
    """Yield the entire audited population including incomplete histories."""
    pin()
    for stage in groups:
        if stage == "R34":
            root = Path(os.environ["R34"]) / "confirm34_deployable"
            index = data(REPORT / "historical/inputs.json")
            ledger = rows(root / "ledger.csv")
            check(
                len(ledger) == 96 and sha(root / "ledger.csv") == index["ledger.csv"],
                "historical ledger",
            )
            for i, r in enumerate(ledger, 1):
                check(r["skill"] == "G1" and r["obs_mode"] == "deployable", "wrong historical arm")
                name = r["id"]
                path = root / name
                assets = {f: index[name + "/" + f] for f in [*ASSETS, *OLD]}
                check(all(sha(path / f) == v for f, v in assets.items()), name)
                scene = data(path / "scenario.json")
                tag = dict(
                    group=stage,
                    order=i,
                    name=name,
                    block=r["scenario_key"],
                    arm=r["arm"],
                    template=r["family"].split("_")[0],
                    shift=scene["shift"],
                    delay_ms=None,
                )
                yield tag, path, scene, data(path / "agent_report.json"), assets
            continue
        root = (
            Path(os.environ["RAW"])
            if stage == "J1"
            else Path.home() / "rua-experiments" / ("r37-progress-20261229-v1-" + stage)
        )
        check(sha(root / "batch-seal.json") == PINS[stage], "batch")
        index = (
            {r["path"]: r["sha256"] for r in rows(J1 / "raw_index.csv")}
            if stage == "J1"
            else {r["key"]: r["file_sha256"] for r in rows(REPORT / stage / "raw_index.csv")}
        )
        check(sha(root / "assigned.json") == index["assigned.json"], "assignment")
        cells = data(root / "assigned.json")
        n = {"D": 32, "V": 17, "J1": 22}[stage]
        check(
            {p.name for p in root.iterdir() if p.is_dir()} == {c["run_id"] for c in cells[:n]},
            "folder membership",
        )
        for i, c in enumerate(cells[:n], 1):
            check(c["order"] == i, "order")
            path = root / c["run_id"]
            files = ASSETS + STREAMS + (BOUNDARY if stage == "V" and i == 17 else [])
            if stage == "J1" and i == 22:
                check(
                    not (path / "causal.json").exists() and path.name + "/causal.json" not in index,
                    "J1 changed",
                )
                files.remove("causal.json")  # original incomplete termination, no backfill
            assets = {f: index[path.name + "/" + f] for f in files}
            check(all(sha(path / f) == v for f, v in assets.items()), "raw input " + stage + str(i))
            r = data(path / "record.json")
            check(c["run_id"] == r["binding"]["task_id"], "task link")
            tag = dict(
                group=stage,
                order=i,
                name=f"{stage}-{i:02d}",
                block=c["block_id"],
                arm=c["arm"],
                template=c["template"],
                shift=c["shift"],
                delay_ms=c["delay_ms"],
            )
            yield tag, path, c, r, assets


def state(p):
    x = np.memmap(p / "states.bin", dtype="<f8", mode="r").reshape(-1, 64)
    check(np.isfinite(x).all() and np.array_equal(np.arange(len(x)), x[:, 0]), "state clock")
    return x


def stamp(p):
    o = [int(m["step"]) for m in rows(p / "markers.csv") if m["event"] == "origin"]
    check(len(o) <= 1, "multiple origins")
    return o[0] if o else None


def cohort_digest(assets):
    return hashlib.sha256(
        json.dumps(assets, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def output(base):
    d = Path(base)
    d.mkdir(mode=0o700, parents=True, exist_ok=False)
    return d
