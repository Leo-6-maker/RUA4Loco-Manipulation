"""Read-only inspection, incident reproduction and integrity checks for R7 g01."""

import argparse
import csv
from pathlib import Path

import numpy as np
from r7_common import (
    BENCH,
    CFG,
    R6,
    ROOT,
    SCOPE,
    digest,
    git,
    ledger,
    lines,
    read,
    require,
    sha,
    verify,
)


def state():
    timetable = verify()
    records = ledger()
    snapshot = read(ROOT / "state.json")
    require(
        snapshot["ledger"] == digest(records)
        and snapshot["pending"] == []
        and snapshot["starts"] == 0
        and snapshot["remaining"] == CFG["max_starts"],
        "state mismatch",
    )
    require(all(not r["git_dirty"] for r in records), "dirty registration")
    require(len(records) == len({r["stage"] for r in records}), "repeated stage")
    require(len(timetable) == 20 and not (ROOT / "runs").exists(), "native slots")
    return {r["stage"]: ROOT / r["folder"] for r in records}


def incident(directory):
    from r7_exit import examine

    from rua.harness.evidence import canonical

    archived = {r["slot"]: r for r in read(directory / "timeline.json")}
    incidents = []
    for event in lines(R6 / "events.jsonl"):
        if event["kind"] != "finish" or event["slot"] not in ("R0-06", "R0-08"):
            continue
        data = examine(event)
        require(canonical(data) == canonical(archived[data["slot"]]), "shutdown evidence")
        incidents.append(data["classification"])
        print(data["slot"], data["run"], data["classification"], data["status"])
        for k in (
            "last_apply_s",
            "key2_s",
            "ack_s",
            "last_record_s",
            "end_s",
            "receipt_signals",
            "manager_failure_s",
            "processes",
            "exception_site",
            "wrapper_exits",
            "aggregate",
            "clean_marker",
        ):
            print(k, data[k])
    require(incidents == ["CLEAN", "NODE_EXCEPTION_ON_EXIT"], "incident comparison")
    print("Native admissions remain closed.")


def rescore(folder):
    import mujoco as mj
    from r7_history import SCENE
    from r7_physics import score

    require(
        sha(BENCH / "scene.xml") == SCENE
        and read(folder / "summary.json")["scorer"] == sha(Path("scripts/r7_physics.py")),
        "unregistered scorer",
    )
    scene = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    with (folder / "projection.csv").open() as file:
        manifest = list(csv.DictReader(file))
    for row in manifest:
        path = folder / row["folder"]
        with np.load(path / "in.npz", allow_pickle=False) as src:
            require(set(src.files) == {"states", "goal_mm"}, "unexpected label")
            result = score(scene, src["states"], src["goal_mm"].item())
        with np.load(path / "out.npz", allow_pickle=False) as dst:
            require(
                set(dst.files) == set(result)
                and all(np.array_equal(dst[k], v) for k, v in result.items()),
                "measurement mismatch",
            )
    require(len(manifest) == 9, "projections")
    print("All 9 blind physical timelines match. No new samples.")


def check_files():
    manifest = ROOT / "SHA256SUMS.txt"
    if not manifest.exists():
        require("Z0" not in read(ROOT / "state.json")["gates"], "missing seal")
        return
    names = set()
    for line in manifest.read_text().splitlines():
        expected, key = line.split("  ", 1)
        path = ROOT / key
        require(
            path.resolve().is_relative_to(ROOT.resolve())
            and not path.is_symlink()
            and key not in names
            and sha(path) == expected,
            key,
        )
        names.add(key)
    require(
        names
        == {str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file() and p != manifest},
        "unlisted files in g01",
    )
    print("R7 files", len(names), sha(manifest))


def check_archive(folder):
    from replay_sys0 import respond

    catalogue = folder / "catalogue"
    proof = read(catalogue / "proof.json")
    require(sha(catalogue / "index.json") == proof["index"], "index")
    index = read(catalogue / "index.json")
    with (folder / "markers.csv").open() as file:
        events = list(csv.DictReader(file))
    total = 0
    for key in index:
        _, (_, frames) = respond(catalogue, index, dict(op="load", key=key))
        _, (_, meta) = respond(catalogue, index, dict(op="review", key=key))
        mapping = {f["hand_row"]: f["wall"] for f in frames}
        total += len(frames)
        for e in events:
            if key == e["episode"]:
                require(mapping[int(e["hand_row"])] == meta["events"][e["label"]], "event row")
    require(
        total == proof["frames"]
        and len(index) == proof["runs"]
        and len(events) == proof["new_events"],
        "archive coverage",
    )
    print("Studio", len(index), total, len(events), proof["index"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation",
        choices=("inspect", "verify", "incident", "rescore", "replay"),
        default="inspect",
        nargs="?",
    )
    args = parser.parse_args()
    folders = state()
    print("R7", SCOPE["campaign"], "baseline", SCOPE["base"], "current", git("rev-parse", "HEAD"))
    if args.operation == "inspect":
        print((ROOT / "NEXT.md").read_text())
        for k, v in folders.items():
            print(k, v)
        return
    if args.operation == "verify":
        from r7_audit import sealed

        sums, _ = sealed()
        print("R6 files", len(sums))
        check_files()
        if "Z0" in folders:
            paths = read(folders["Z0"] / "summary.json")["files"]
            require(all(sha(Path(k)) == v for k, v in paths.items()), "summary digest")
            print("Report and protocol files", len(paths))
        with (folders["Limits"] / "trials.csv").open() as f:
            trials = list(csv.DictReader(f))
        require(
            len(trials) == 20 and all(t["native_starts"] == t["claimed"] == "0" for t in trials),
            "slots",
        )
    if args.operation in ("incident", "verify"):
        incident(folders["X0audit"])
    if args.operation in ("rescore", "verify"):
        rescore(folders["H01"])
    if args.operation in ("replay", "verify"):
        check_archive(folders["Studio"])


if __name__ == "__main__":
    main()
