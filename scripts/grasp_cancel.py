"""Historical E qualification and counterexamples, without issuing any request."""

import math
from pathlib import Path

import numpy as np
from check_e005 import lines, need, read, sha
from grasp_screen import envelope, fresh
from handoff_data import csvout
from home_summary import rows
from reach_backend import installed

from rua.evaluation.r1_request import preview, request
from rua.evaluation.record import write_json


def historical(out):
    ee = installed()
    data = []
    for row in rows(Path("reports/E003_R2.csv")):
        guard = row["id"] == "c48e1730"
        if not guard and (row["condition"] != "E2" or row["phase"] != "confirm"):
            continue
        p = Path("../rua-loco-mani/outputs/E003-R2/runs") / row["run"]
        need(
            sha(p / "hashes.json") == row["hashes"] and sha(p / "manifest.json") == row["manifest"],
            "ledger",
        )
        for file, h in read(p / "hashes.json").items():
            need(sha(p / file) == h, file)
        events = lines(p / "ros.jsonl")
        sends = [v for _, k, v in events if k == "send"]
        metric = read(p / "metrics.json")
        chain = metric["chain"]
        if guard:
            t0, t1 = [t for t, k, v in events if k == "phase" and v in ["B_hold", "abort"]]
            origin = [v[1][:3] for t, k, v in events if t < t0 and k == "ee"][-1]
            dr = [
                (t, 1000 * math.dist(origin, v[1][:3]))
                for t, k, v in events
                if t0 <= t < t1 and k == "ee"
            ]
            i = next(i for i, (_, v) in enumerate(dr) if v > 30)
            need(not sends and "Hold envelope" in (p / "probe.log").read_text(), "B")
            write_json(
                out / "abort.json",
                dict(
                    id=row["id"],
                    phase="B",
                    start=t0,
                    last_ok=dr[i - 1],
                    first=dr[i],
                    peak=max(dr, key=lambda r: r[1]),
                    final=dr[-1],
                    ack_ms=chain["ms"]["ack"],
                    sent=0,
                ),
            )
            continue
        stamp, pre = [(t, v) for t, k, v in events if k == "precheck"][-1]
        obs = [v for t, k, v in events if k == "obs" and t <= stamp][-1]
        tool = [v for t, k, v in events if k == "ee" and t <= stamp][-1]
        need(
            len(sends) == 1
            and sends[0] == request("E2")
            and tool[0] == pre["controller"]
            and tool[1] == pre["actual"]
            and "base" not in sends[0],
            "original",
        )
        m = np.array(pre["actual"])
        r = np.array(pre["reference_window"][1][0])
        original = preview(sends[0], m, obs[1], obs[0])
        need(original["shape"] and original["windows"] == 26, "windows")
        linked = envelope(ee, m, r, -1, continuous=True)
        e = metric["v1"]["E_hold"]
        c = metric["cancel_phase"]
        data.append(
            dict(
                run=row["id"],
                start=stamp,
                controller=tool[0],
                observation=obs[0],
                active=c["active"],
                cancel_s=c["controller"] - c["epoch"],
                callbacks=chain["callbacks"],
                class_hold=chain["class"],
                late=chain["late_apply"],
                ack_ms=chain["ms"]["ack"],
                arm_rad=e["arm_drift_rad"],
                tcp_mm=e["tcp_change_mm"],
                original_mm=1000 * original["ee_m"],
                old_start_mm=linked["start_mm"],
                continuous_mm=linked["continuous_mm"],
                angle=linked["angle_deg"],
                r4="BLOCKED",
            )
        )
    need(len(data) == 3, "E")
    csvout(out / "cancel.csv", data)


def counterexamples():
    for name, initial, path in [
        ("same_plus", -4, [0, 10]),
        ("same_minus", -4, [0, -10]),
        ("ideal", 0, list(range(0, 31, 5))),
        ("jump", 0, [0, 20]),
        ("beyond", 0, list(range(0, 36, 5))),
        ("gap", -19, [0, 5]),
    ]:
        lengths = [abs(b - a) for a, b in zip(path[:-1], path[1:], strict=True)]
        bounds = [abs(initial + p) for p in path]
        windows = max(abs(initial), abs(initial + path[1]), *lengths) <= 10
        old = windows and sum(lengths) <= 10 and max(bounds) <= 10
        draft = (
            old
            if name.startswith("same")
            else windows
            and path == sorted(path)
            and sum(lengths) <= 30
            and max(lengths) <= 5
            and len(lengths) <= 6
        )
        yield dict(
            case=name,
            start_mm=initial,
            path_mm=str(path),
            travel_mm=sum(lengths),
            old=old,
            draft_geometry=draft,
            online=False,
        )


if __name__ == "__main__":
    out = fresh("cancel")
    historical(out)
    csvout(out / "draft.csv", list(counterexamples()))
