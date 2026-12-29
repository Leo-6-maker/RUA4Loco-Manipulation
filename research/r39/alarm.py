"""Resolve the R39 first-pick native stop without loading a dynamics model.

Separate the last completely recorded state, the typed alarm, its contact list,
and the controller references. No extrapolation into the missing state row.
"""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from research.r36_j1_results.review.geometry import rot, seg
from research.r37 import incident, pickup
from research.r37.records import check, csvfile, data, rows, save, sha
from research.r37.trace import splines

from . import design
from .evidence import G, check_archive


def geometry_map():
    check(sha(pickup.SCENE) == pickup.SCENE_DIGEST, "changed geometry")
    tree = ET.parse(pickup.SCENE)

    def geoms(node):
        for g in node.findall("geom"):
            yield node.get("name"), g
        for b in node.findall("body"):
            yield from geoms(b)

    ids = list(geoms(tree.find("worldbody")))
    check(
        len(ids) == 77
        and [ids[i][1].get("name") for i in (0, 20, 32, 44, 56, 70, 72, 73, 74, 76)]
        == [
            "floor",
            "FL",
            "FR",
            "RL",
            "RR",
            "left_surface",
            "right_surface",
            "table_a_top",
            "table_b_top",
            "cube_geom",
        ],
        "geometry id anchors",
    )
    check(
        ids[68][0] == "x5_link6"
        and ids[68][1].get("type") == "capsule"
        and float(ids[68][1].get("size")) == 0.03,
        "link mapping",
    )
    return {
        str(i): dict(
            body=ids[i][0],
            name=ids[i][1].get("name"),
            kind=ids[i][1].get("type", ids[i][1].get("class")),
        )
        for i in (0, 20, 32, 44, 56, 68, 70, 72, 73, 74, 76)
    }


def control(f, ori, s, stamp):
    q = np.fromfile(f / "ticks.bin", dtype="<f8").reshape(-1, 24)
    a = q[q[:, 0] >= stamp]
    k = a[:, 0].astype(int)
    # Frozen float32 command bridge and actual 2 ms force columns.
    e = a[:, 12:24].astype("<f4").astype(float) - s[k, 27:39]
    u = e[:, :6] * [40, 70, 70, 25, 25, 25] + e[:, 6:] * [3, 15, 15, 2, 2, 2]
    bounds = [27, 27, 27, 7, 7, 7]
    residual = np.abs(np.clip(u, -np.array(bounds), bounds) - s[k, 39:45])
    check(
        np.all(s[k, 2] == 2)
        and k[0] == stamp
        and np.all(a[:, 3] > 0)
        and np.all(a[:, 6:12] == a[0, 6:12])
        and a[0, 6] == 51
        and float(residual.max()) < 1e-8,
        "reference or force mismatch",
    )
    return dict(
        first_step=int(k[0]),
        last_step=int(k[-1]),
        calls=len(k),
        reference_knots=51,
        reference_end_mm=1000 * a[0, 11],
        intent_end_ms=round((a[0, 8] - s[ori, 1]) * 1000),
        active_policy_start_times=len(np.unique(a[:, 5])),
        rl_counter_increment=int(a[-1, 4] - a[0, 4]),
        saturated_samples=int((abs(u) > bounds).sum()),
        peak_joint_Nm=abs(u).max(axis=0).tolist(),
        max_pd_residual_Nm=float(residual.max()),
    )


def audit(dest):
    check_archive()
    dest = Path(dest)
    c = design.matrix(G)[4]
    f = design.target(G) / c["run_id"]
    ori = c["origin_step"]
    g = pickup.Geometry(pickup.SCENE)
    s, bindings = splines(f)
    r = data(f / "record.json")
    q = data(f / "physical.json")
    events = rows(f / "events.csv")
    contact = rows(f / "alarm-contacts.csv")
    alarm = int(events[-1]["step"])
    code = data(f / "termination.json")["exit_code"]
    check(
        q["at42"] is False
        and q["collision"]
        and q["safety_stop"]
        and q["table_collision_steps"] == 0
        and alarm == len(s) == q["collision_step"] == q["violation_step"]
        and code == 2
        and events[-1]["event"] == "safety_stop:table_collision"
        and rows(f / "markers.csv")[-2]["event"] == "SAFETY_STOP:table_collision"
        and all(int(x["step"]) == alarm for x in contact),
        "terminal step",
    )
    table = [
        x
        for x in contact
        if sorted([int(x["kind1"]), int(x["kind2"])]) in ([1, 4], [1, 6], [3, 4], [3, 6])
    ]
    check(
        len(table) == 1
        and table[0]["geom1"] == "68"
        and table[0]["geom2"] == "73"
        and float(table[0]["distance_m"]) < 0,
        "typed contact",
    )
    summary, moves, samples, end = pickup.dissect(g, {}, f, (c, r), r["policy"]["trace"])
    check(
        summary["close_rx_ms"] is None
        and summary["stop"]
        and not np.any(s[ori:, 59])
        and np.all(s[ori:, 61] == 1)
        and not np.any(s[ori:, 7])
        and r["policy"]["final_phase"] == "DESCEND_GRASP"
        and not any(x.get("kind") == "stance" for x in r["shadow"]),
        "different event",
    )
    # R37's recorder did not identify contact pairs. This one did, in a separate file.
    end = {
        k: v
        for k, v in end.items()
        if k not in ("nearest_ID_unknown", "body_id", "adhoc_prediction")
    }
    final = bindings[moves[-1]["cid"]][0]
    ctl = control(f, ori, s, final)
    check(ctl["intent_end_ms"] == summary["last_end_ms"], "command time")
    parts = [
        incident.parts(g, s, ori, t, summary["last_ms"])
        for t in (summary["last_bind_ms"], summary["last_ms"] - 100, summary["last_ms"] - 20)
    ]
    views = pickup.through(f, (c, r), 610)
    alarms = r["vision"][-2:]
    check(
        [z["tick"] for z in alarms] == [610, 610]
        and [z["protected"] for z in alarms] == [False, True]
        and r["proposals"][-1]["tick"] == 610
        and r["proposals"][-1]["state"] == "idle",
        "same-tick alarm",
    )
    raw = rows(f / "decisions.csv")
    ack = {int(x["tick"]): int(x["decision_ns"]) for x in raw}
    typed = int(events[-1]["mono_ns"])
    frames = []
    left, right, radius = g.capsules[6]
    for t in range(moves[-1]["proposed_tick"], 611):
        y = views[t]
        k = ori + 5 * t
        R = rot(np.array([y[14], *y[11:14]]))
        a, b = (np.array(y[8:11]) + R @ (v - g.site) for v in (left, right))
        gap = 1000 * (seg(a, b, g.tables["a"])[0] - radius)
        check(abs(gap - pickup.gap(g, s[k : k + 1])[0]) < 1e-7, "feedback gap")
        pulse = next(x for x in r["vision"] if x["tick"] == t and not x["protected"])
        frames.append(
            dict(
                tick=t,
                ms=t * 10,
                selected=t in ack,
                active=int(y[6]),
                busy=bool(y[7]),
                wrist_mm=gap,
                tcp_z_mm=1000 * y[10],
                tcp_drop_10_mm=1000 * (views[t - 1][10] - y[10]),
                wrist_drop_10_mm=frames[-1]["wrist_mm"] - gap if frames else None,
                to_alarm_phys_ms=2 * (alarm - k),
                wall_after_publication_ms=(typed - pulse["visible_ns"]) / 1e6,
                wall_after_decision_ms=None if t not in ack else (typed - ack[t]) / 1e6,
            )
        )
    knots = np.loadtxt(f / "targets.csv", delimiter=",", skiprows=1)[-51:]
    gap = pickup.gap(g, s[final:])
    close = []
    for i, z in enumerate(s[final:]):
        k = final + i
        if i % 5 and k < alarm - 51:
            continue
        close.append(
            dict(
                ms=2 * (k - ori),
                tcp_z_mm=1000 * z[17],
                wrist_mm=gap[i],
                base_z_mm=1000 * s[k - 1, 10],
                reference_z_mm=float(np.interp(z[1], knots[:, 0], 1000 * knots[:, 3])),
                tcp_x_mm=1000 * z[15],
                tcp_y_mm=1000 * z[16],
                cube_z_mm=1000 * z[51],
                support=int(z[61]),
                pad_mask=int(z[59]),
            )
        )
    check(int(ctl["last_step"]) < alarm and frames[-1]["busy"] and len(views) >= 610, "timing")
    info = dict(
        run_id=c["run_id"],
        origin=ori,
        exit_code=code,
        scene_sha256=sha(pickup.SCENE),
        geom=geometry_map(),
        alarm_csv_sha256=sha(f / "alarm-contacts.csv"),
        alarm=alarm,
        table_contacts=table,
        alarm_signed_distance_mm=float(table[0]["distance_m"]) * 1000,
        contacts=len(contact),
        terminal_public=data(f / "caller.json")["result"],
        triggered_stance=False,
        post_stop_new_proposals=0,
        post_stop_sends=0,
        terminal_ids=[x["tick"] for x in alarms],
        wrist_last_state=end,
        alarm_pose=None,
        alarm_force=None,
        command=ctl,
        approach=summary,
        components=parts,
    )
    check(
        all(j["send_ns"] < typed for j in r["sent"].values()) and max(ack.values()) < typed,
        "unexpected writes",
    )
    dest.mkdir(parents=True, exist_ok=False)
    save(dest / "incident.json", info)
    csvfile(dest / "reach.csv", moves)
    csvfile(dest / "feedback.csv", frames)
    csvfile(dest / "approach.csv", close)
    csvfile(dest / "contacts.csv", contact)
    print(alarm, ctl["calls"], info["alarm_signed_distance_mm"], frames[-1])


if __name__ == "__main__":
    audit(sys.argv[1])
