"""S3. Read kinematics and contact masks from existing 2 ms records only."""

import argparse
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from research.r37.records import J1, REPORT, ROOT, check, csvfile, rows, save, sha

from .sources import SCENE, cohort_digest, observed, output, stamp, state


def assumptions():
    scene = ET.parse(SCENE)
    cube = scene.find(".//body[@name='target_cube']")
    mass = cube.find("inertial")
    check(
        cube.find("freejoint").get("name") == "cube_free"
        and mass.get("pos") == "0 0 0"
        and float(mass.get("mass")) == 0.060,
        "unverified free body",
    )
    geom = {
        n: scene.find(f".//geom[@name='{n}']").get("friction")
        for n in [
            "cube_geom",
            "left_surface",
            "right_surface",
            "table_b_top",
            "table_a_top",
            "floor",
        ]
    }
    plant = ROOT / "research/r34/testbed/plant34.cpp"
    return dict(
        scene=sha(SCENE),
        plant=sha(plant),
        mass_kg=float(mass.get("mass")),
        explicit_geom_friction=geom,
        options=scene.find("option").attrib,
        dt_s=0.002,
        signed_pair_wrench_recorded=False,
        independent_contact_closure=False,
    )


def first(mask, start=0, end=None):
    idx = np.flatnonzero(mask[start:end])
    return int(idx[0]) + start if idx.size else None


def ms(k):
    return int(k) * 2 if k is not None else None


def anchors(raw, origin, events, markers, init):
    """Reconstruct only the first arming of each type from receiver and pose."""
    out = {}
    width = init
    closes = []
    for e in events:
        k = int(e["step"])
        if e["event"] == "grip":
            after = float(e["grip"])
            if width < 0.020 and after >= 0.035 and raw[k, 50] > 0.45:
                out.setdefault("release_b", k - origin)
            if after < 0.020:
                closes.append(k - origin)
            width = after
        if e["event"] == "walk" and raw[k, 59] == 3 and raw[k, 51] > 0.540:
            out.setdefault("carry_walk_start", k - origin)
    for m in markers:
        if m["event"] not in ("walk_end", "cancel_walk"):
            continue
        k = int(m["step"])
        old = raw[k - 1]
        w, x, y, z = old[11:15]
        imu = old[9] - 0.05114 * (x * y + w * z) + 0.08464 * (y * z - w * x)
        yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
        if imu > 0.45 or abs(yaw) > 1.05:
            out.setdefault("walk_stop_b", k - origin)
    return out, closes


def script(p, c, tag):
    f = p / "disturbances.txt"
    check(f.read_text().splitlines() == c["disturbances"], "script lines " + tag["name"])
    if tag["group"] != "R34":
        check(sha(f) == c["script_sha256"], "script hash")
    specs = []
    for line in c["disturbances"]:
        if line.startswith("CUBE_INIT"):
            continue
        head, trigger, offset, length, kind, *w = line.split()
        check(
            head == "ON_EVENT"
            and kind in ["WRENCH", "GRIP_SLIP"]
            and int(offset) >= 0
            and int(length) > 0,
            "unexpected intervention " + line,
        )
        if kind == "GRIP_SLIP":
            body, fy = "gripper", None
        else:
            body = w[0]
            check(len(w) == 7 and all(float(w[j]) == 0 for j in (1, 3, 4, 5, 6)), "other force")
            fy = float(w[2])
        specs.append((trigger, int(offset), int(length), kind, body, fy))
    return specs, sha(f)


def census(tag, p, c, raw, ori):
    specs, script_hash = script(p, c, tag)
    plan = [z for z in specs if z[0] == "release_b"]
    check(len(plan) <= 1, "ambiguous release")
    summary = dict(
        tag,
        script_sha256=script_hash,
        origin=ori,
        raw_rows=len(raw),
        n_scripts=len(specs),
        release_plan=len(plan),
        release_observed=0,
        force_rows=0,
    )
    if ori is None:
        check(not (raw[:, 7].astype(int) & 7).any(), "push before origin")
        return dict(summary, status="no_origin"), [], None
    actual, closes = anchors(
        raw, ori, rows(p / "events.csv"), rows(p / "markers.csv"), c["init_grip"]
    )
    s = raw[ori:]
    masks = np.zeros(len(s), dtype=int)
    release = None
    all_waves = []
    exposure = None
    for anchor, offset, length, kind, body, fy in specs:
        trigger = actual.get(anchor)
        a = min(len(s), trigger + max(offset, 1)) if trigger is not None else len(s)
        b = min(a + length - (offset == 0), len(s))
        bit = 1 if kind == "WRENCH" else 4
        check(not (masks[a:b] & bit).any(), "ambiguous flags")
        masks[a:b] |= bit
        d = dict(
            name=tag["name"],
            trigger=anchor,
            kind=kind,
            body=body,
            fy_N=fy,
            configured_offset=offset,
            configured_steps=length,
            anchor_ms=ms(trigger),
            on_ms=ms(a) if b > a else None,
            off_ms=ms(b) if b > a else None,
            actual_steps=b - a,
            within_42=max(0, min(21000, b) - a),
        )
        all_waves.append(d)
        if anchor == "release_b":
            check(body == "target_cube", "wrong target")
            release = d
            x = next((i for i in closes if trigger is not None and i > trigger), None)
            end = min(len(s), 21000, x if x is not None else len(s))
            summary.update(
                release_observed=int(trigger is not None),
                force_rows=b - a,
                fy_N=fy,
                release_ms=ms(trigger),
                on_ms=d["on_ms"],
                off_ms=d["off_ms"],
                next_close_ms=ms(x),
                passive_end_ms=ms(end),
                in_budget_rows=d["within_42"],
            )
            if b > a and b - a == length and b < len(s) and b <= end:
                exposure = (trigger, a, b, fy, end)
    check(
        not (raw[:ori, 7].astype(int) & 7).any() and np.array_equal(masks, s[:, 7].astype(int) & 7),
        "recorded flags " + tag["name"],
    )
    status = (
        "not_configured"
        if release is None
        else "not_triggered"
        if not summary["release_observed"]
        else "partial_or_late"
        if exposure is None
        else "complete"
    )
    return dict(summary, status=status), all_waves, exposure


def passive(tag, s, exposure):
    r, a, b, fy, end = exposure
    q = s[:, 59].astype(int)
    supp = s[:, 61].astype(int)
    y = s[:, 50] * 1000
    speed = np.linalg.norm(s[:, 56:59], axis=1) * 1000
    off = first(q == 0, r, end)
    touch = first(q != 0, off + 1, end) if off is not None else None
    starts = (q != 0) & np.r_[True, q[:-1] == 0]
    lost = first((supp & 4) == 0, a, end)
    back = first((supp & 4) != 0, lost + 1, end) if lost is not None else None
    still = ((supp & 4) != 0) & (q == 0) & (speed < 15)
    quiet = None
    if end - b >= 100:
        quiet = first(
            np.convolve(still[b:end].astype(int), np.ones(100, dtype=int), mode="valid") == 100
        )
        if quiet is not None:
            quiet += b + 99
    check(off is not None or not starts[a:b].any(), "missing disengagement")
    f = first(starts, a, b)
    return dict(
        name=tag["name"],
        detach_ms=ms(off),
        first_pad_again_ms=ms(touch),
        starts_with_pad=bool(q[a]),
        early_return=bool(touch is not None and touch < a),
        return_during_ms=ms(f),
        first_b_off_ms=ms(lost),
        first_b_back_ms=ms(back),
        b_off_after_on_ms=ms(np.count_nonzero((supp[a:end] & 4) == 0)),
        pad_after_ms=ms(np.count_nonzero(q[b:end])),
        q_end_ms=ms(quiet),
        quiet_y_mm=y[quiet] if quiet is not None else None,
        passive_last_ms=ms(end - 1),
        passive_last_y_mm=y[end - 1],
        passive_last_b=bool(supp[end - 1] & 4),
        passive_last_v_mm_s=speed[end - 1],
        y_release_mm=y[r],
        y_on_mm=y[a],
        base_y_on_mm=1000 * s[a, 9],
        tcp_y_on_mm=1000 * s[a, 16],
        tcp_z_on_mm=1000 * s[a, 17],
        cube_z_on_mm=1000 * s[a, 51],
        finger_gap_proxy_on_mm=1000 * s[a - 1, 45:47].mean(),
        y_120ms_after_mm=y[b + 60] if b + 60 < end else None,
        y_500ms_after_mm=y[b + 250] if b + 250 < end else None,
        y_1000ms_after_mm=y[b + 500] if b + 500 < end else None,
    )


def samples(tag, s, exposure):
    r, a, b, fy, end = exposure
    rec = []
    for k in range(a, b):
        x, z = s[k], s[k + 1]
        check((int(x[7]) & 7) == 1 and abs(z[1] - x[1] - 0.002) < 1e-10, "not a single wrench step")
        rec.append(
            dict(
                name=tag["name"],
                k=int(k),
                rel_ms=ms(k - a),
                fy_N=fy,
                y_mm=x[50] * 1000,
                y_next_mm=z[50] * 1000,
                vy_m_s=x[57],
                vy_next_m_s=z[57],
                vz_m_s=x[58],
                vz_next_m_s=z[58],
                z_mm=x[51] * 1000,
                pad0=int(x[59]),
                surface0=int(x[61]),
                normal0_N=x[60],
                pad1=int(z[59]),
                surface1=int(z[61]),
                normal1_N=z[60],
                tcp_y_mm=x[16] * 1000,
                tcp_z_mm=x[17] * 1000,
            )
        )
    return rec


def match_waves(all_waves, cohort):
    tags = {q["name"]: q for q in cohort}
    for stage in ["D", "V", "J1"]:
        prev = rows(J1 / "disturbances.csv" if stage == "J1" else REPORT / stage / "waves.csv")
        mine = [w for w in all_waves if tags[w["name"]]["group"] == stage]
        for q, ref in zip(mine, prev, strict=True):
            check(int(ref["order"]) == tags[q["name"]]["order"], "counterpart")
            for name in (
                "anchor_ms",
                "trigger",
                "kind",
                "body",
                "configured_offset",
                "configured_steps",
                "actual_steps",
                "within_42",
                "on_ms",
                "off_ms",
            ):
                check(
                    ("NA" if q[name] is None else str(q[name])) == ref[name],
                    f"prior {stage} {q['name']} {name}",
                )


def run(path):
    from research.r36_j1_results.review.geometry import Geometry

    from .fork import compare, verify, witnesses
    from .overlap import geometry

    geom = Geometry(SCENE)
    separation = []
    directory = output(path)
    pop = []
    all_waves = []
    frames = []
    endpoints = []
    commands = []
    detail = []
    forks = {}
    prior = {r["name"]: r for r in rows(REPORT / "supplement/sense/population.csv")}
    for tag, p, c, r, assets in observed():
        raw = state(p)
        ori = stamp(p)
        rec, waves, load = census(tag, p, c, raw, ori)
        rec.update(input_sha256=cohort_digest(assets))
        check(prior[tag["name"]]["input_sha256"] == rec["input_sha256"], "input drift")
        pop.append(rec)
        all_waves.extend(waves)
        if load is None:
            continue
        s = raw[ori:]
        chunk = samples(tag, s, load)
        static = geometry(geom, s, load)
        for i, q in enumerate(chunk):
            separation.append(
                dict(
                    name=q["name"],
                    k=q["k"],
                    rel_ms=q["rel_ms"],
                    **{key: v[i] for key, v in static.items()},
                )
            )
        frames.extend(chunk)
        endpoints.append(passive(tag, s, load))
        if tag["block"] == "V02":
            tx, line, feed = witnesses(tag, p, c, r)
            detail.append(verify(tag, r, s, feed, load, tx))
            commands.extend(tx)
            forks[tag["arm"]] = (line, raw, ori, load)
    match_waves(all_waves, pop)
    pairs, events = compare(forks)
    save(directory / "scene.json", assumptions())
    for label, table in dict(
        population=pop,
        waves=all_waves,
        force_steps=frames,
        passive=endpoints,
        separation=separation,
        v02_gates=detail,
        v02_tx=commands,
        v02_pairs=pairs,
        v02_first=events,
    ).items():
        csvfile(directory / (label + ".csv"), table)
        print(label, len(table))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    run(parser.parse_args().new_directory)
