"""Offline keyframe and chart generator for the stopped J1 campaign.

Read sealed logs plus public MJCF geometry; never load a dynamics engine.
Quantize selected derived samples for inspection. Analysis always uses original
full-resolution records. Browser playback holds the previous measured pose.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .audit import BATCH
from .audit_io import ROOT, check, digest, read, read_csv
from .contact_map import chart
from .measure import END, intervals, states
from .review.geometry import Geometry, rot

KEYS = [22, 21, 19]
HERE = Path(__file__).resolve().parent / "templates"


def mm(x):
    return np.rint(np.asarray(x).ravel() * 10000).astype(int).tolist()


def frame(raw, k, geo):
    # site k and joint observations k correspond to qpos at the previous
    # step. Row k-2 stores post-step finger positions. Never infer leg pose.
    z = raw[k]
    base = raw[k - 1, 8:15]
    joints = geo.fk(base, z[27:33])
    p, r = joints[-1]
    wrist = z[15:18]
    check(
        np.linalg.norm(p + r @ geo.site - wrist) < 1e-11
        and np.linalg.norm(r - z[18:27].reshape(3, 3)) < 1e-11,
        "site misalignment",
    )
    cube = raw[k - 1, 49:56]
    pads = [
        wrist + r @ (offset + axis * q)
        for (offset, axis, _), q in zip(geo.pads, raw[k - 2, 45:47], strict=True)
    ]
    a, b, _ = geo.capsules[6]
    return [
        mm(base[:3]),
        mm(rot(base[3:])),
        mm([v for v, _ in joints]),
        mm(wrist),
        mm(r),
        mm(pads),
        mm(cube[:3]),
        mm(rot(cube[3:])),
        mm([p + r @ a, p + r @ b]),
        round(float(geo.wrist(wrist, r)[0]), 3),
        int(z[59]),
        int(z[61]),
        round(float(z[60]), 2),
    ]


def compact(rows, keys):
    return [{k: x.get(k) for k in keys.split()} for x in rows]


def trace(root, ledger, geo, folder, headroom):
    order = ledger["order"]
    target = root / ledger["run_id"]
    seal = read(root / f"checked-{order:03d}.json")
    check(digest(root / f"checked-{order:03d}.json") == ledger["checked_sha256"], "changed seal")
    for name in ["states.bin", "targets.csv"]:
        check(digest(target / name) == seal["files"][name], "changed raw source")
    raw = states(target)
    origin = ledger["origin_step"]
    x = raw[origin : origin + END]
    check(len(x) == ledger["observed"], "incorrect playback length")

    def all_of(table):
        return [r for r in read_csv(folder / (table + ".csv")) if int(r["order"]) == order]

    steps = len(x)
    att = all_of("attempts")
    place = all_of("placements")[-1]
    depart = ledger["last_retract_ms"] // 2
    opened = int(place["open_ms"]) // 2
    on = ledger["wrench_ms"] // 2
    warnings = [
        q
        for q in read_csv(headroom / "descent_checks.csv")
        if int(q["order"]) == order
        and q["phase"] == "DESCEND_PLACE"
        and int(place["first_down"]) <= int(q["cid"]) <= int(place["last_down"])
    ]
    probes = [
        [
            int(q["cid"]),
            int(q["check"]) * 10,
            len(json.loads(q["prior_visible"])),
            round(float(q["dz_mm"]), 3),
            round(float(q["headroom_if_accepted_then_cap_mm"]), 3),
            round(float(q["headroom_before_cap_mm"]), 3)
            if q["headroom_before_cap_mm"] != "NA"
            else None,
        ]
        for q in warnings
    ]
    check(len(probes) == int(place["descents"]), "incomplete gate series")
    negative = next((p for p in probes if p[4] < 0), None)
    peaks = {
        "双垫抓持": ledger["grasp_ms"],
        "到达 B 桌": ledger["carry_ms"],
        "首放": int(att[0]["open_ms"]),
        "外力开始": 2 * on,
        "回触": int(att[0]["retouch_ms"]),
        "重抓": int(att[1]["close_ms"]),
        "再抬升": int(att[1]["lift_ms"]),
        "二次放置": int(place["first_descent_ms"]),
        **({"余量首负": negative[1]} if negative else {}),
        "末次开爪": 2 * opened,
        "脱垫": ledger["last_detach_ms"],
        "撤臂": 2 * depart,
        "撤臂后 154 ms": 2 * depart + 154,
        "末帧": 2 * (steps - 1),
    }
    # Show the measured peak orientation/force transients at higher resolution.
    sample = set(range(0, steps, 50)) | {steps - 1} | {v // 2 for v in peaks.values()}
    sample.update(p[1] // 2 for p in probes)
    if steps == END:
        sample.update(range(END - 100, END, 10))
        sample.add(ledger["claim_ms"] // 2)
    sample.update(range(on - 30, on + 260, 4))
    sample.update(range(opened - 10, depart, 4))
    sample.update(range(depart, min(steps, depart + 96)))
    sample.update(range(depart + 96, min(steps, depart + 740), 8))
    sample.update(int(t["task_ms"]) // 2 for t in all_of("reference"))
    check(min(sample) >= 0 and max(sample) < steps, "overrun")
    keyframes = [[2 * i, *frame(raw, i + origin, geo)] for i in sorted(sample)]
    # Target line only after the final descent start. Carry tracking is not
    # exported by the solver. Keep actual target knots, not a hypothetical path.
    start = int(place["first_descent_ms"])
    target_points = np.loadtxt(target / "targets.csv", delimiter=",", skiprows=1)
    timed = [
        [round(float(v[0]) * 1000 - origin * 2, 3), round(float(v[3]) * 1000, 2)]
        for v in target_points
        if (start - 0.001) <= v[0] * 1000 - origin * 2 <= 2 * (steps - 1)
    ]
    z_index = set(range(start // 2, steps, 10)) | {i for i in sample if 2 * i >= start}
    record = []
    for i in sorted(z_index):
        y = x[i]
        record.append(
            [
                2 * i,
                round(float(y[17]) * 1000, 2),
                round(float(y[51]) * 1000, 2),
                round(float(geo.wrist(y[15:18], y[18:27].reshape(3, 3))[0]), 3),
            ]
        )
    lanes = []
    for mask in (
        x[:, 59] == 3,
        x[:, 59] != 0,
        x[:, 61].astype(int) & 4 != 0,
        x[:, 7].astype(int) & 1 != 0,
    ):
        lanes.append([[2 * a, 2 * b] for a, b in intervals(mask)])
    force = [[2 * i, round(float(x[i, 60]), 3)] for i in range(on - 10, on + 110)]
    return dict(
        order=order,
        block=ledger["block_id"],
        arm=ledger["arm"],
        max_t=2 * (steps - 1),
        origin=origin,
        milestones=peaks,
        checks=probes,
        keyframes=keyframes,
        reference=timed,
        profile=record,
        bands=lanes,
        force=force,
        ret=2 * depart,
        alarm=ledger["violation_step"] is not None,
    )


def page(base, raw, folder, history, headroom, support, out):
    check(digest(raw / "batch-seal.json") == BATCH, "wrong campaign")
    check(not out.exists() and not out.is_relative_to(raw), "new output only")
    rows = read(folder / "ledger.json")
    obj = Geometry(base / "research/r34/scenes/scene_two_station.xml")
    data = {}
    data["examples"] = [trace(raw, rows[n - 1], obj, folder, headroom) for n in KEYS]
    up = read_csv(headroom / "rise_checks.csv")
    data["reversals"] = compact(
        [v for v in up if float(v["target_margin_mm"]) < 0],
        "order cid bind_ms target_margin_mm pads support delta_154ms_mm before_next_ms dz_before_next_mm observations_end",
    )
    data["body"] = dict(
        pads=[mm(pad[2]) for pad in obj.pads], wrist_radius=round(obj.capsules[6][2] * 1000, 2)
    )
    data["ledger"] = compact(
        rows,
        "order block_id arm policy scheduler template xr_added_ms status started at42 credible_claim full_acceptance caller_received published_success safety_stop path_m recoveries sent busy withdrawn d2_waits claim_ms first_window_ms stable_through_42_from_end_ms last_retract_ms grasp_ms lift_ms carry_ms",
    )
    data["places"] = compact(
        read_csv(folder / "placements.csv"),
        "order arm block_id attempt descents up_target_margin_mm proxy_margin_mm sent_margin_mm proposed_margin_mm tcp_rx_z_mm retract_to_mm change_at_154ms_mm wrist_154ms_mm wrist_min_before_next_mm retract_ms close_error_mm first_anchor_z_mm retract_from_mm retract_delta_mm",
    )
    data["prior"] = [
        [
            round(float(q["margin_mm"]), 3),
            round(float(q["wrist_min_before_next_mm"]), 3),
            q["table_alarm_before_next"] == "1",
            q["trial"],
        ]
        for q in read_csv(history / "history_retraction.csv")
    ]
    data["r1"] = compact(
        [v for v in read_csv(folder / "commands.csv") if v["r1"] != v["r0"]],
        "order arm state phase propose check rx_tick rx r1 wait_next_ticks",
    )
    stats = read(folder / "summary.json")["statistics"]
    data["compare"] = {
        k: [
            v["complete"]["n"],
            v["complete"]["wins"],
            v["complete"]["ties"],
            v["complete"]["losses"],
            v["complete"]["delta"],
            v["bounds"],
            v["complete"]["mcnemar_exact"],
        ]
        for k, v in stats["at42"].items()
    }
    raw_text = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    template = (
        (HERE / "report.html").read_text(encoding="utf-8").replace("{{SUPPORT}}", chart(support))
    )
    for tag, name in (
        ("{{STYLE}}", "design.css"),
        ("{{SCRIPT}}", "review.js"),
        ("{{PAYLOAD}}", None),
    ):
        check(template.count(tag) == 1, "template binding")
        template = template.replace(tag, (HERE / name).read_text() if name else raw_text)
    with out.open("x", encoding="utf-8", newline="") as f:
        f.write(template)
    print("playback", [(x["order"], len(x["keyframes"])) for x in data["examples"]], digest(out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=ROOT)
    for key in ("raw", "folder", "history", "headroom", "support", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    page(**{k: p.resolve() for k, p in vars(parser.parse_args()).items()})
