"""Verify two sealed runs and emit only reduced, path-free comparison tables."""

import csv
import hashlib
import json
import math
import sys

import numpy as np
from r4_custody import IDS, OUT, ROOT, blob, need, read, sha

from rua.evaluation.record import encode, revision, run_dir, write_json
from rua.evaluation.rr import evaluate


def index(d):
    return {str(p.relative_to(d)): sha(p) for p in d.rglob("*") if p.is_file()}


def independent(x, y, s):
    # Independent extrema check via normalized quaternion chord lengths.
    if not y["windows"]:
        need(s["singleton"] and not s["geometry"], "singleton")
        return
    p = np.vstack([w["p"] for w in y["windows"]])
    r = np.array(x["r"])
    q = p[:, 3:] / np.linalg.norm(p[:, 3:], axis=1)[:, None]
    base = r[3:] / np.linalg.norm(r[3:])

    def norm(a):
        return np.linalg.norm(a, axis=1)

    angles = 4 * np.arcsin(np.minimum(norm(q - base), norm(q + base)) / 2)
    distances = norm(p[:, :3] - r[:3])
    g = s["geometry"]
    for k, values in [("m", distances), ("rad", angles)]:
        need(abs(g["peak"][k]["value"] - max(values)) < 1e-12, k)
    need(g["coverage"] == dict(fraction=1.0, largest_gap_s=0.0), "coverage")
    need(g["segments"] == len(p) - len(y["windows"]), "shape")
    need(s["deadline"] == x["t0"] + 2.5 and y["states"][1]["started"], "restart")
    need(all(z == [0.0] * 12 for w in y["windows"] for z in w["u"]), "control fields")


def flatten(s):
    g = s["geometry"] or {}
    first = g.get("first_segment", {})
    diag = s["diagnostics"]
    diff = s["evidence"]["first_difference"] or {}
    peak = g.get("peak", {})
    row = dict(
        id=s["id"],
        arm=s["arm"],
        **s["checks"],
        overall=s["overall"],
        scope="conditional_planner",
        change_budget=s["change_budget"],
        measured_origin=s["measured_budget"],
        angular_budget=s["angular_budget"],
        old_epoch_s=s["old_epoch"],
        t0_s=s["t0"],
        ts_s=s["ts"],
        valid_until_s=s["until"],
        deadline_s=s["deadline"],
        last_horizon_s=s["last_horizon"],
        expiry_probe_s=s["expiry_probe"],
        first_changed_field=diff.get("field"),
        event_virtual_wall_s=diff.get("virtual_wall"),
        first_pose_field=(g.get("first_geometry") or {}).get("field"),
        emissions=s["emitted"],
        coverage=g.get("coverage", {}).get("fraction", 1.0),
        max_hole_s=g.get("coverage", {}).get("largest_gap_s", 0.0),
        segments=g.get("segments"),
        control_stamps=len(diag["controls"]),
    )
    for prefix, d in [
        ("seam", s["wire_seam"]),
        ("adjacent", diag["adjacent"]),
        ("step", first),
        ("at_historical_eval", diag["shifted"]),
    ]:
        for k in ("m", "rad", "dz"):
            row[prefix + "_" + k] = d.get(k)
    for k in ("m", "rad"):
        row["peak_" + k] = peak.get(k, {}).get("value", 0.0)
        row["peak_" + k + "_at_s"] = peak.get(k, {}).get("t")
    row.update(
        first_dt_s=first.get("dt"),
        v_m_s=g.get("max_v"),
        omega_rad_s=g.get("max_omega"),
        fd_m_s2=g.get("speed_fd"),
        fd_rad_s2=g.get("omega_fd"),
        unbounded_corner=g.get("corner_unbounded"),
        measured_m=g.get("max_from_measured"),
        evidence=s["id"] + "/" + s["arm"] + ".score.json",
    )
    return row


def summary(d, repeat):
    files = index(d)
    need(files == index(repeat) and d != repeat, "repeat mismatch")
    meta = read(d / "meta.json")
    c = meta["config"]
    need(not meta["git_dirty"] and c == read(ROOT / "configs/experiments/E003-R4.json"), "freeze")
    for f, h in meta["code"].items():
        need(blob(meta["git_commit"], f) == h, f)
        if f != "scripts/r4_custody.py":
            need(sha(ROOT / f) == h, f)
    pos = read(d / "positive.json")
    need(pos["stock"] == pos["guard"] and pos["stock"]["binds"][0]["source"] == "M", "positive")
    rows = []
    calibration = {}
    for key in IDS:
        p = d / key
        x = read(p / "snapshot.json")
        p0 = read(p / "P0.json")
        need(sha(p / "P0.json") == c["calibration"][key], "P0 drift")
        m0 = read(p / "M0.json")
        need(x["historical"] == [[w["t"], w["p"]] for w in m0["windows"]], "archive mismatch")
        calibration[key] = dict(
            **p0,
            history=x["run"],
            hash=x["hash"],
            t0=x["t0"],
            pre_stamp=x["pre"]["controller"],
            previous_target_error=x["reference"]["prior_sent_error"],
            policy_epoch=x["reference"]["at"]["policy_epoch"],
            observed_to_s=x["control"][-1],
            initial_topic_skew_s=x["initial"]["ee"][0] - x["initial"]["obs"][0],
            clocks=x["history"],
            archived_fields="PASS",
            full="UNVERIFIED",
        )
        n = read(p / "N.json")
        for arm in c["arms"]:
            y = read(p / (arm + ".json"))
            s = read(p / (arm + ".score.json"))
            need(encode(s) == encode(evaluate(x, n, y, arm, c)), arm)
            independent(x, y, s)
            need(s["checks"] == read(d / "slots.json")[key][arm], "slot")
            rows.append(flatten(s))
    need(len(rows) == 9, "missing slots")
    return dict(
        protocol=c["schema"],
        baseline=c["baseline"],
        freeze=meta["git_commit"],
        cold_starts=0,
        release=False,
        planning_only=True,
        paired=d.name,
        repeat=repeat.name,
        identical_files=len(files),
        bundle_sha256=hashlib.sha256(encode(files).encode()).hexdigest(),
        file_sha256=files,
        calibration=calibration,
        guard=pos["run"],
        positive="PASS",
        slots=rows,
        code=meta["code"],
        unknowns=s["evidence"]["unknowns"],
        scope=s["evidence"]["level"],
        capabilities_sha256=sha(ROOT / "reports/E003_R3_capabilities.json"),
    )


def main(d, repeat):
    out = run_dir(OUT, "analysis")
    print(out, flush=True)
    write_json(
        out / "meta.json", dict(**revision(), script=sha(ROOT / "scripts/summarize_e003_r4.py"))
    )
    data = summary(d, repeat)
    for row in data["slots"]:
        if row["arm"] == "RR-stock":
            m = data["calibration"][row["id"]]
            h = m["clocks"]
            print(
                row["id"],
                [
                    round(v, 5)
                    for v in (
                        math.degrees(m["nominal"]["gap"]["rad"]),
                        1000 * h["receipt_skew"],
                        1000 * h["planner_rx_since_ee"],
                        1000 * (row["ts_s"] - m["pre_stamp"]),
                        1000 * (h["consumer_eval"] - m["t0"]),
                        1000 * row["at_historical_eval_m"],
                        math.degrees(row["at_historical_eval_rad"]),
                    )
                ],
            )
    print(data["identical_files"], data["bundle_sha256"])
    (out / "E003_R4.json").write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    with (out / "E003_R4.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=data["slots"][0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(data["slots"])


if __name__ == "__main__":
    main(*(OUT / "paired" / s for s in sys.argv[1:]))
