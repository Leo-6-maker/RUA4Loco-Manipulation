"""Materialize the experiment ledger and uncertainty-preserving paired comparisons."""

import csv
import math
import os
from pathlib import Path

import numpy as np
from paired import encode, lines, load, norm, obj


def scan(o):
    scores = {}
    failures = {}
    for group in ["lab", "transfer", "loop", "line"]:
        for d in sorted((o / group).glob("*")):
            if not (d / "scenario.json").exists():
                continue
            name = d.name
            assert name not in scores
            if group in ("loop", "line"):
                assert obj(d / "after.json") == dict(processes=[], released_after_check=3)
                if obj(d / "events.json")[-3][1] != "complete":
                    failures[name] = dict(
                        group=group,
                        events=obj(d / "events.json")[1:],
                        error=(d / "plant.log").read_text().splitlines()[-1],
                        calls=sum(1 for v in obj(d / "events.json") if v[1] == "submit"),
                        commands=len(obj(d / "commands.json")),
                    )
                    continue
            z = obj(o / "verified" / f"{group}-{name}.json")
            if group in ("line", "loop"):
                a, b = load(d)
                anchor = z["epochs"][0]["entry"]
                end = z["epochs"][-1]["hold"] - 1
                delta = a[end, 94:103].reshape(3, 3) @ a[anchor, 94:103].reshape(3, 3).T
                z["angle_deg"] = math.degrees(
                    math.acos(np.clip((np.trace(delta) - 1) * 0.5, -1.0, 1.0))
                )
                z["base_shift"] = (a[end, 103:106] - a[anchor, 103:106]) * 1000
                z["end_axis"] = a[end, 91:94] * 1000 - z["epochs"][0]["origin"]
                z["post_gap"] = norm(a[-1, 91:94] * 1000 - z["epochs"][0]["origin"])
                commands = np.array(obj(d / "commands.json"))
                z["cmds"] = len(commands)
                z["policies"] = len(obj(d / "policies.json"))
                z["static"] = sum(1 for v in obj(d / "events.json") if v[1] == "submit")
            scores[name] = z
    return scores, failures


def compare(scores):
    results = []
    for name, z in scores.items():
        if z["group"] == "transfer" and name.startswith("C"):
            ctl = "H" + name[1:]
        elif z["group"] == "line" and name.split("_")[5] == "C":
            ctl = name.replace("_C", "_H")
        else:
            continue
        h = scores[ctl]

        def point(z):
            if not z["moves"]:
                return None
            m = z["moves"][0]
            return dict(
                dz=m["delta"][2],
                tail=m["tail"][2],
                rms=m["absolute"]["rms"],
                peak=m["absolute"]["max"],
                pass_track=m["track"],
                policy=m["solver_aligned"]["delta"][2] if "solver_aligned" in m else None,
            )

        x = point(z)
        y = point(h)
        a = z["epochs"][1]
        b = h["epochs"][1]
        row = dict(
            active=name,
            control=ctl,
            C=x,
            H=y,
            initial_tcp_difference=norm(
                (np.array(a["target"]) + a["installed"]["vector"])
                - (np.array(b["target"]) + b["installed"]["vector"])
            ),
            target_difference=norm(np.array(a["target"]) - b["target"]),
        )
        if x and y:
            row.update(
                net=x["dz"] - y["dz"],
                tail_net=x["tail"] - y["tail"],
                both_track=x["pass_track"] and y["pass_track"],
                progress=x["dz"] >= 4 and x["dz"] - y["dz"] >= 4,
            )
        results.append(row)
    return results


def export(o):
    scores, failures = scan(o)
    pairs = compare(scores)
    s = obj(o / "A1/score.json")
    (o / "scores.json").write_text(encode(scores))
    (o / "pairs.json").write_text(encode(pairs))
    (o / "failures.json").write_text(encode(failures))
    rows = [
        [
            "native",
            "A1",
            1,
            0,
            *s["B_gap_mm"],
            s["B_under10"],
            s["B_frames"],
            obj(o / "factors.json")["A1"]["rms"],
            0,
            "GUARDED_HOLD / MOTION_REJECTED",
        ]
    ]
    for name, z in scores.items():
        for i, e in enumerate(z["epochs"]):
            err = e["installed"]
            rows.append(
                [
                    z["group"],
                    name,
                    i + 1,
                    e.get("width", 0),
                    err["min"],
                    err["max"],
                    err["under"],
                    err["n"],
                    e["original"]["rms"],
                    len(z["moves"]) if i else 0,
                    "B_ALL" if err["max"] <= 10 else "B_OUTSIDE",
                ]
            )
    for name, v in failures.items():
        rows.append(
            [
                v["group"],
                name,
                0,
                "",
                "",
                "",
                "",
                "",
                "",
                0,
                "NO_MODEL" if "ParseXML" in v["error"] else "PREWRITE_ABORT",
            ]
        )
    with (o / "Ledger.csv").open("w", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "backend",
                "run",
                "epoch",
                "static_dim",
                "B_min_mm",
                "B_max_mm",
                "B_good",
                "B_n",
                "first_reset_rms_mm",
                "paths",
                "status",
            ]
        )
        writer.writerows(rows)
    starts = lines(o / "starts.jsonl")
    assert {x["name"] for x in starts} == {
        k for k, v in scores.items() if v["group"] in ("lab", "transfer")
    }
    result = dict(
        counts={
            g: sum(v["group"] == g for v in scores.values())
            for g in ["lab", "transfer", "loop", "line"]
        },
        failure_count=len(failures),
        verified=len(scores),
        physical_frames=sum(z["frames"] for z in scores.values()),
        static=sum(z.get("static", 0) for z in scores.values()),
        paths=sum(len(z["moves"]) for z in scores.values() if z["group"] == "line"),
        active=sum(
            norm(m["vector"]) > 0.0001
            for z in scores.values()
            if z["group"] == "line"
            for m in z["moves"]
        ),
        total_rows=len(rows),
        paired=len(pairs),
    )
    print(encode(result))
    (o / "results.json").write_text(encode(result))
    for k, z in scores.items():
        if z["group"] == "line":
            print(
                k,
                len(z["moves"]),
                *(
                    round(q, 3)
                    for q in (
                        z["first_gap"],
                        z["closest"],
                        z["end_gap"]["max"],
                        z["end_gap"]["last"],
                        z["angle_deg"],
                        z["post_gap"],
                    )
                ),
                z["clear_65ms"],
            )
    for row in pairs:
        print(
            row["active"],
            round(row.get("net", 0), 3),
            row.get("both_track"),
            round(row["initial_tcp_difference"], 2),
        )


if __name__ == "__main__":
    export(Path(os.environ["O"]))
