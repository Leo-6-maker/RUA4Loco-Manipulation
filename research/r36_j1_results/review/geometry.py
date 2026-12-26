"""Read-only R36 P05 geometry audit. No dynamic model, engine, or controller.

Run with python -B geometry.py BATCH R34_DIR, where R34_DIR is research/r34.
All coordinates are world SI, except explicitly mm. A signed tip gap means
segment distance to the table box minus the capsule radius. Negative pad
gap is geometric overlap, not a measured force or the cause of a stop.
"""

import argparse
import csv
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

norm = np.linalg.norm


def check(x, what):
    if not x:
        raise ValueError(what)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def rows(p):
    with p.open(newline="") as f:
        return list(csv.DictReader(f))


def vec(e, attr="pos"):
    return np.fromstring(e.get(attr, "0 0 0"), sep=" ")


def skew(v):
    x, y, z = v
    return np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])


def rot(q):
    w, *v = q / norm(q)
    k = skew(v)
    return np.eye(3) + 2 * (w * k + k @ k)


def axis_angle(axis, angle):
    k = skew(axis / norm(axis))
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def dr(p, box):
    return p - np.clip(p, *box)


def seg(a, b, box):
    # Squared distance to an axis-aligned box is piecewise quadratic on a segment.
    v = b - a
    cuts = [0.0, 1.0]
    for edge in box:
        cuts += [
            (x - y) / z for x, y, z in zip(edge, a, v, strict=True) if z and 0 < (x - y) / z < 1
        ]
    cuts.sort()
    points = list(cuts)
    for lo, r in zip(cuts, cuts[1:], strict=False):
        mid = (lo + r) / 2
        res = dr(a + v * mid, box)
        if norm(res) == 0:
            return 0.0, mid
        u = v * (res != 0)
        if u @ u:
            points.append(np.clip(mid - u @ res / (u @ u), lo, r))
    return min((norm(dr(a + v * t, box)), t) for t in points)


class Geometry:
    def __init__(self, xml):
        scene = ET.parse(xml)
        self.bodies = {b.get("name"): b for b in scene.findall(".//worldbody//body")}
        self.tables = {}
        for name in "ab":
            b = self.bodies["table_" + name]
            top = b.find(f"geom[@name='table_{name}_top']")
            check(
                top.get("type") == "box" and "quat" not in b.attrib and "quat" not in top.attrib,
                "table",
            )
            mid = vec(b) + vec(top)
            h = vec(top, "size")
            self.tables[name] = (mid - h, mid + h)
        self.links = [
            self.bodies[j] for j in ["x5_base_link"] + [f"x5_link{i}" for i in range(1, 7)]
        ]
        check(all("quat" not in b.attrib for b in self.links), "joint rotation")
        self.site = vec(self.links[-1].find("site[@name='x5_ee']"))
        self.capsules = {}
        for i, b in enumerate(self.links):
            g = b.find("geom[@type='capsule']")
            if g is not None:
                a, b = vec(g, "fromto").reshape(2, 3)
                self.capsules[i] = (a, b, float(g.get("size")))
        check(set(self.capsules) == {2, 3, 5, 6}, "unexpected collision links")
        self.pads = []
        for i in [7, 8]:
            link = self.bodies[f"x5_link{i}"]
            pad = link.find("geom[@type='box']")
            check("quat" not in pad.attrib and "quat" not in link.attrib, "pad orientation")
            self.pads.append(
                (
                    vec(link) + vec(pad) - self.site,
                    vec(link.find("joint"), "axis"),
                    vec(pad, "size"),
                )
            )
        # Conservative reach bounds even without the 12 missing leg coordinates.
        # Triangle inequality through each joint, enclosing balls on each shape.
        defaults = scene.find(".//default[@class='foot']/geom")
        self.hips = []
        for leg in ["FL", "FR", "RL", "RR"]:
            length = reach = 0
            for name in ["hip", "thigh", "calf"]:
                body = self.bodies[leg + "_" + name]
                if name == "hip":
                    hip = vec(body)
                else:
                    length += norm(vec(body))
                for g in body.findall("geom"):
                    if g.get("class") == "visual":
                        continue
                    if g.get("class") == "foot":
                        g = defaults
                    reach = max(reach, length + norm(vec(g)) + norm(vec(g, "size")))
            self.hips.append((hip, reach + 0.001))
        self.hulls = []
        for name, mount in [("base_link", np.zeros(3)), ("x5_base_link", vec(self.links[0]))]:
            for g in self.bodies[name].findall("geom"):
                if "visual" in g.get("class", ""):
                    continue
                self.hulls.append((mount + vec(g), norm(vec(g, "size")) + 0.001))

    def envelope(self, base):
        """All possible arm angles, measured trunk pose. Excludes pads (kind=2).

        With Rz at joints 1 and 5 the Z offsets there are invariant.
        Joint 6 rotates about X along its own capsule, preserving each endpoint.
        A ball about the joint-1 axis at the joint-2 height bounds each link
        by triangle inequality. Extra 1 mm allowance on every bound.
        """
        pos = [vec(b) for b in self.links]
        for i, axis in [(1, [0, 0, 1]), (5, [0, 0, -1]), (6, [1, 0, 0])]:
            check(np.array_equal(vec(self.links[i].find("joint"), "axis"), axis), "bound axis")
        r = rot(base[3:])
        centre = base[:3] + r @ (pos[0] + pos[1] + [0, 0, pos[2][2]])
        radial = norm(pos[2][:2])
        upper = {}
        for i in [2, 3]:
            a, b, rad = self.capsules[i]
            upper[i] = radial + max(norm(a), norm(b)) + rad
            radial += norm(pos[i + 1])
        for i in [5, 6]:
            a, b, rad = self.capsules[i]

            def delta(x, i=i):
                if i == 6:
                    check(norm(x[1:]) == 0, "wrist axis")
                    x = x + pos[6]
                return np.hypot(norm(pos[5][:2]) + norm(x[:2]), pos[5][2] + x[2])

            upper[i] = radial + max(delta(a), delta(b)) + rad
        result = {}
        for name, box in self.tables.items():
            result[name] = dict(
                arm_nonpad_mm=1000 * (norm(dr(centre, box)) - max(upper.values()) - 0.001),
                trunk_mm=1000 * min(norm(dr(base[:3] + r @ x, box)) - rad for x, rad in self.hulls),
                legs_mm=1000 * min(norm(dr(base[:3] + r @ x, box)) - rad for x, rad in self.hips),
            )
        return result

    def fk(self, base, q):
        o = base[:3].copy()
        r = rot(base[3:7])
        poses = []
        for i, body in enumerate(self.links):
            o = o + r @ vec(body)
            if i:
                r = r @ axis_angle(vec(body.find("joint"), "axis"), q[i - 1])
            poses.append((o, r))
        return poses

    def wrist(self, p, r):
        a, b, radius = self.capsules[6]
        d, t = seg(p + r @ (a - self.site), p + r @ (b - self.site), self.tables["b"])
        return (d - radius) * 1000, t

    def audit(self, s, k):
        # The site and joint sensors in row k describe FK with the base
        # qpos from k-1 and the fingers *post* row k-2, not row k.
        p = s[k, 15:18]
        r = s[k, 18:27].reshape(3, 3)
        base = s[k - 1, 8:15]
        poses = self.fk(base, s[k, 27:33])
        o, R = poses[-1]
        err = norm(o + R @ self.site - p)
        check(err < 1e-11 and norm(R - r) < 1e-11, "FK alignment")
        stale = self.fk(s[k, 8:15], s[k, 27:33])[-1]
        wrong = norm(stale[0] + stale[1] @ self.site - p)
        data = {}
        for name, box in self.tables.items():
            c = {}
            for i, (a, b, rad) in self.capsules.items():
                o, ori = poses[i]
                d, t = seg(o + ori @ a, o + ori @ b, box)
                c[str(i)] = (d - rad) * 1000
                if i == 6:
                    x = o + ori @ (a + t * (b - a))
                    c.update(fraction=t, nearest_table_mm=1000 * np.clip(x, *box))
            for tag, items in (("leg_lb_mm", self.hips), ("trunk_lb_mm", self.hulls)):
                c[tag] = min(
                    (norm(dr(base[:3] + rot(base[3:]) @ x, box)) - rad) * 1000 for x, rad in items
                )
            data[name] = c
        pads = []
        for j, (off, axis, h) in enumerate(self.pads):
            c = p + r @ (off + axis * s[k - 2, 45 + j])
            vertex = c - r @ (np.sign(r[2]) * h)
            low, high = self.tables["b"]
            check(np.all(low[:2] < vertex[:2]) and np.all(high[:2] > vertex[:2]), "pad outside B")
            pads.append((vertex[2] - high[2]) * 1000)
        return (
            dict(k=k, tcp_z_mm=1000 * p[2], wrist_mm=data["b"]["6"], pads_mm=pads),
            data,
            err,
            wrong,
        )


def inspect(batch, r34, geo, idx):
    checkname = f"checked-{idx:03d}.json"
    batch_seal = read(batch / "batch-seal.json")
    for n in [checkname, "assigned.json"]:
        check(sha(batch / n) == batch_seal[n], "batch seal")
    seal = read(batch / checkname)
    cell = read(batch / "assigned.json")[idx - 1]
    check(
        cell["order"] == idx and cell["block_id"] == "P05" and seal["run_id"] == cell["run_id"],
        "assignment",
    )
    folder = batch / cell["run_id"]
    for name, h in seal["files"].items():
        check(Path(name).name == name and sha(folder / name) == h, "cell seal")
    inputs = read(folder / "inputs.json")
    check(inputs["cell"] == cell, "inputs")
    for rel in ["testbed/plant34.cpp", "testbed/solver34.cpp", "scenes/scene_two_station.xml"]:
        check(inputs["assets"][Path(rel).name] == sha(r34 / rel), "frozen source")
    s = np.fromfile(folder / "states.bin", "<f8").reshape(-1, 64)
    f = np.fromfile(folder / "feed.bin", dtype=[("f", "<f8", 52), ("ns", "<u8")])["f"]
    t = np.fromfile(folder / "ticks.bin", "<f8").reshape(-1, 24)
    a = np.genfromtxt(folder / "targets.csv", delimiter=",", skip_header=1)
    events = rows(folder / "events.csv")
    markers = rows(folder / "markers.csv")
    record = read(folder / "record.json")
    policy = record["policy"]
    gate = read(folder / "gate_evidence.json")["checks"]
    check(
        np.array_equal(s[:, 0], np.arange(len(s)))
        and np.all(abs(s[:, 1] - 0.002 * s[:, 0]) < 1e-8),
        "physical clock",
    )
    check(not s[:, 6].any(), "unexpected archived positive table contact")
    check(np.array_equal(t[:, 0], np.arange(len(t)) * 5 // 2), "drive clock")
    origin = cell["origin_step"]
    check([int(m["step"]) for m in markers if m["event"] == "origin"] == [origin], "origin")
    check(
        all(abs(float(e["sim_time"]) - 0.002 * int(e["step"])) < 1e-8 for e in events),
        "event clock",
    )
    stop = events[-1] if events[-1]["event"].startswith("safety_stop") else None
    if stop:
        check(
            stop["event"] == "safety_stop:table_collision"
            and int(stop["step"]) == len(s) == int(markers[-2]["step"])
            and markers[-2]["event"] == "SAFETY_STOP:table_collision",
            "safety",
        )
        check(
            f[-1, 29] == 1
            and f[-1, 0] == (len(s) - origin) // 5
            and abs(f[-1, 1] - 0.002 * len(s)) < 1e-8,
            "stop packet",
        )
    trace = dict((phase, int(tick)) for tick, phase in policy["trace"])
    stage = trace["DESCEND_PLACE"]
    cmd = [e for e in events if int(e["tick"]) >= stage and e["event"] == "submit"]
    opened = [int(e["step"]) for e in events if e["event"] == "grip" and float(e["grip"]) >= 0.035][
        -1
    ]
    retract = next(e for e in cmd if int(e["step"]) > opened)
    k = int(retract["step"])
    j = int(retract["id"])
    if stop:
        check(
            retract == events[-2] and j == f[-1, 6] == f[-2, 6] and f[-2, 7] == 1,
            "last active command",
        )
    check(
        (k - origin) // 5 == int(retract["tick"])
        and (k, "intent") in {(int(m["step"]), m["event"]) for m in markers if m["step"] != "END"},
        "retract intent",
    )
    c = gate[str(j)]
    p = next(o for o in record["proposals"] if o["packet"][1] == j)
    check(
        p["phase"] == "RETRACT"
        and p["state"] == "sent"
        and c["state"] == "sent"
        and c["authorized"]
        and c["proposal_tick"] == p["tick"],
        "retract",
    )
    check(
        all(
            abs(x - float(retract[y])) < 1e-10
            for x, y in zip(p["packet"][3:7], ["dx", "dy", "dz", "dur"], strict=True)
        ),
        "wire",
    )
    z = []
    for e in cmd:
        m = int(e["step"])
        if m > k:
            break
        row = t[m * 2 // 5]
        start = np.flatnonzero(abs(a[:, 0] - s[m, 1]) < 1e-8)
        check(len(start) == 1, "target clock")
        curve = a[start[0] : start[0] + 51]
        delta = np.array([float(e[axis]) for axis in ("dx", "dy", "dz")])
        u = np.arange(51) / 50
        check(
            row[0] == m
            and row[6] == 51
            and norm(row[9:12] - curve[-1, 1:4]) < 1e-10
            and np.max(
                abs(
                    curve[:, 1:4]
                    - curve[0, 1:4]
                    - (u**3 * (10 - 15 * u + 6 * u**2))[:, None] * delta
                )
            )
            < 1e-9,
            "target spline",
        )
        check(norm(t[m * 2 // 5 - 1, 9:12] - curve[0, 1:4]) < 1e-10, "previous anchor")
        z.append([int(e["id"]), m, curve[0, 3] * 1000, curve[-1, 3] * 1000, s[m, 17] * 1000])
    # Equal horizon ends at +77 samples in both cases. Never invent the missing row.
    end = k + 77
    check(end < len(s) and (not stop or end == len(s) - 1), "comparison horizon")
    summary = []
    errors = []
    wrong = []
    for i in range(opened, end + 1):
        frame, data, err, bad = geo.audit(s, i)
        summary.append(frame)
        errors.append(err)
        wrong.append(bad)
    pad_start = next((v["k"] for v in summary if v["pads_mm"][1] < 0), None)
    pre = summary[k - opened :]
    check(
        all(
            abs(geo.wrist(s[v["k"], 15:18], s[v["k"], 18:27].reshape(3, 3))[0] - v["wrist_mm"])
            < 1e-8
            for v in pre
        ),
        "tip direct cross-check",
    )
    released = next(i for i in range(opened, end + 1) if not s[i, 59])
    speed = norm(s[end, 56:59])
    a_last = np.diff([v["wrist_mm"] for v in pre])
    return dict(
        order=idx,
        arm=cell["arm"],
        execution_sha=inputs["execution_sha"],
        checked_sha256=batch_seal[checkname],
        files_verified=len(seal["files"]),
        origin=origin,
        final_state_index=len(s) - 1,
        terminal_event=stop and stop["event"],
        safety_step=stop and len(s),
        safety_time_from_origin_ms=stop and 2 * (len(s) - origin),
        last_two_feed=[
            dict(
                tick=int(x[0]),
                sim_ms=round(1000 * x[1]),
                active=int(x[6]),
                busy=int(x[7]),
                feet=int(x[28]),
                protection=int(x[29]),
            )
            for x in f[-2:]
        ],
        descent_tick=stage,
        release_decision=next(
            d["choice"] for d in reversed(policy["decisions"]) if d["point"] == "D2_pre_release"
        ),
        opened=opened,
        first_pad_loss=released,
        object_touch_after_loss=bool(s[released : end + 1, 59].any()),
        object_support_b_at_end=bool(int(s[end, 61]) & 4),
        object_speed_mm_s_at_end=speed * 1000,
        object_xy_error_mm_at_end=1000 * norm(s[end, 49:51] - policy["goal_xy"]),
        second_descent_and_retract_id_step_startZ_endZ_tcpZ_mm=z,
        retract=dict(
            id=j,
            proposal_tick=p["tick"],
            write_tick=c["latest_tick"],
            rx_tick=int(retract["tick"]),
            rx_step=k,
            dx_dy_dz_mm=1000 * np.array(p["packet"][3:6]),
            duration_s=p["packet"][6],
            r0=c["r0"],
            r1=c["r1"],
            reference_z_after_154ms_mm=1000 * np.interp(s[end, 1], curve[:, 0], curve[:, 3]),
            actual_z_change_154ms_mm=1000 * (s[end, 17] - s[k, 17]),
        ),
        next_contact_base_only_lower_bounds_mm=geo.envelope(s[end, 8:15]),
        end_geometry=data,
        FK_alignment=dict(
            samples=len(errors), max_correct_m=max(errors), max_wrong_same_row_m=max(wrong)
        ),
        right_pad_first_under_top=pad_start,
        opening=summary[0],
        retract_start=pre[0],
        tail=pre[-9:],
        retract_min_gap_mm=min(v["wrist_mm"] for v in pre),
        gap_last_observed_delta_mm=a_last[-1],
        remaining_if_same_increment_mm=pre[-1]["wrist_mm"] + a_last[-1],
        remaining_if_same_second_difference_mm=pre[-1]["wrist_mm"] + 2 * a_last[-1] - a_last[-2],
    )


def enc(v):
    if isinstance(v, np.ndarray):
        return v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    raise TypeError(type(v))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("batch", type=Path)
    ap.add_argument("r34", type=Path)
    args = ap.parse_args()
    geo = Geometry(args.r34 / "scenes/scene_two_station.xml")
    out = dict(
        scope="static XML and logged poses only; no simulation, model instantiation, or dynamic integration",
        geometry="A and B. Numeric link keys are X5 capsule gaps in mm. Leg/trunk values are conservative lower bounds, not actual distances. pads_mm=[left,right] lowest vertex minus table B top. The final two same-increment diagnostics are hypothetical arithmetic, not a measured alarm frame.",
        samples=[inspect(args.batch, args.r34, geo, idx) for idx in [21, 22]],
    )
    print(json.dumps(out, allow_nan=False, indent=2, default=enc))


if __name__ == "__main__":
    main()
