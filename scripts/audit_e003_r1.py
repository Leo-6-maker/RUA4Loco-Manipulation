"""Verify historical files before and after a full-rate, read-only R0 reduction."""

import argparse
import copy
import json
import sys
from pathlib import Path

from rua.evaluation.r1 import ROOT, code, read_trial, restarts
from rua.evaluation.r1_request import preview, request
from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, NativeModel, digest


def verify():
    runs = json.loads((ROOT / "reports/E003_evidence.json").read_text())["runs"]
    assert len(runs) == 5
    checks = {}
    for r in runs:
        for f, h in r["sha256"].items():
            p = Path("outputs/E003") / r["run"] / f
            actual = digest(ROOT / p) if (ROOT / p).exists() else None
            checks[str(p)] = dict(expected=h, actual=actual, ok=actual == h)
    assert len(checks) == 40
    return checks


def rehearsal(folder, record):
    events = [json.loads(x) for x in (folder / "ros.jsonl").read_text().splitlines()]
    doc = next(v for _, k, v in events if k == "send")
    m = record["motion"][0]
    start = m["windows"][0]["first"]
    cases = {"original": doc}
    if "base" not in doc:
        old = copy.deepcopy(doc)
        for pt in old["ee"]["waypoints"]:
            pt["position"] = list(m["prior_endpoint"][:3])
        cases["C0"] = old
        # Keep the old absolute end point. A time-matched lead-in can still exceed the budget.
        for key, src in (("C1", old), ("C1_plus", doc)):
            path = copy.deepcopy(src)
            final = path["ee"]["waypoints"][-1]
            path["ee"]["waypoints"] = [dict(final, time=0.0)]
            path["ee"]["lead_in"] = 2.5
            cases[key] = path
        for key in ("M0", "C2", "E2"):
            cases[key] = request(key)
    else:
        for key in ("G0", "G+", "G-"):
            cases[key] = request(key)
    base = next(v[1] for t, k, v in reversed(events) if k == "obs" and t <= m["rx"])
    return {k: preview(d, start[:7], base, m["epoch"]) for k, d in cases.items()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("workspace", type=Path)
    args = p.parse_args()
    ws = args.workspace.resolve()
    site = next(ws.glob("install/lib/python*/site-packages"))
    sys.path.insert(0, str(site))
    model = NativeModel(ws / SCENE)
    out = run_dir(ROOT / "outputs/E003-R1", "offline")
    print(out, flush=True)
    before = verify()
    write_json(out / "before.json", before)
    failed = [k for k, v in before.items() if not v["ok"]]
    print("Source mismatches or missing", failed, flush=True)
    data = []
    meta = {
        **revision(),
        "analysis": code(),
        "planner": digest(site / "go2_x5_planning/ee_trajectory.py"),
    }
    try:
        for name in sorted({Path(k).parent for k in before}):
            if any(Path(f).parent == name for f in failed):
                continue
            folder = ROOT / name
            r, _ = read_trial(folder, model)
            r["same_v1"] = r["v1"] == json.loads((folder / "metrics.json").read_text())
            if r["motion"]:
                r["preview"] = rehearsal(folder, r)
            write_json(out / (folder.name + ".json"), r)
            print(
                folder.name,
                r["same_v1"],
                [(m["matches"], m.get("coverage_valid")) for m in r["motion"]],
                flush=True,
            )
            data.append(r)
        home = [r for r in data if "3" in r["startup"]]
        pairs = restarts(home)
        write_json(
            out / "cold.json",
            dict(pairs=pairs, anchor=pairs[: max(0, len(home) - 1)], live_id="d434a3b3"),
        )
    finally:
        after = verify()
        write_json(out / "after.json", after)
        write_json(out / "audit.json", dict(**meta, unchanged=before == after, failed=failed))
    if failed or before != after:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
