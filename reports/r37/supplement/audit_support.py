"""Portable S4 support audit. Gate labels and V02 perturbations are read, never changed."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .audit_contact import ROOT, csvbytes, read, require
from .opportunities import unique

SOURCE = ROOT / "support"


def proxy(y, z):
    return int(y >= 0.45 and 0.25 <= z <= 0.545)


def stages():
    for stage in ("D", "V"):
        root = ROOT.parent / stage
        for place in read(root / "placements.csv"):
            yield (stage + "-" + place["order"].zfill(2), place["placement"]), place


def analyze():
    visual = unique(read(ROOT / "visible.csv"), "name", "tick")
    now = unique(
        [r for r in read(ROOT / "alignment/points.csv") if r["context"] == "placement"],
        "name",
        "tick",
    )
    coords = unique(read(SOURCE / "gates.csv"), "name", "tick")
    packets = defaultdict(list)
    for x in read(ROOT / "reach/steps.csv"):
        packets[x["name"], x["placement"]].append(x)
    spans = defaultdict(list)
    for x in read(SOURCE / "mask_runs.csv"):
        spans[x["name"], x["place"]].append(x)
    observed = dict(stages())
    outcomes = {r["name"]: r["original_at42"] for r in read(ROOT / "alignment/terminal.csv")}
    windows = unique(
        [
            r
            for r in read(ROOT / "sense/verification.csv")
            if r["group"] in ("D", "V") and r["mode"] == "published"
        ],
        "name",
        "ordinal",
    )
    episodes = read(SOURCE / "releases.csv")
    last = {r["name"]: r["place"] for r in episodes}
    endpoints = {
        (s + "-" + r["order"].zfill(2), r["open_ms"]): r
        for s in ("D", "V")
        for r in read(ROOT.parent / s / "attempts.csv")
        if r["valid_release"] == "1"
    }
    first_diff = {
        (r["name"], r["tick"]) for r in read(ROOT / "r38/points.csv") if "C3_vs_C2" in r["labels"]
    }
    allpoints = []
    record = []
    for e in episodes:
        name, pl = e["name"], e["place"]
        key = name, pl
        old = observed.pop(key)
        original = endpoints.pop((name, e["open_ms"]))
        seq = packets.pop(key)
        trial = windows.pop(key)
        msg = e["open_ms"] == old["open_ms"] and e["detach_ms"] == original["detach_ms"]
        require(msg and e["start_ms"] == old["segment_start_ms"], "episode join")
        start, op, detach, end = (
            int(e[k]) for k in ("start_ms", "open_ms", "detach_ms", "until_ms")
        )
        require(
            start < op < detach < end
            and end - detach == 200
            and end < 10 * int(trial["tick"]) < 42000,
            "observed ordering",
        )
        m = {}
        k = int(e["first_capture_ms"])
        for r in spans.pop(key):
            stop = int(r["until_ms"])
            require(
                int(r["start_ms"]) == k and k % 2 == stop % 2 == 0 and k < stop,
                "discontinuous mask",
            )
            pair = int(r["pad"]), int(r["surface"])
            require(pair[0] in range(4) and pair[1] in (0, 4), "mask")
            m.update({j: pair for j in range(k, stop, 2)})
            k = stop
        require(
            k == end + 2
            and m[op][0] == int(old["open_pads"])
            and m[op][1] == 4 * int(old["open_supported"])
            and m[detach][0] == 0
            and all(m[i][0] for i in range(op, detach, 2)),
            "contact clock",
        )
        first = int(old["first_bind_ms"])
        before = [i for i in range(first, op, 2) if m[i][1]]
        require(
            2 * len(before) == int(old["support_ms"])
            and (str(before[0]) if before else "NA") == old["first_support_ms"],
            "earlier support",
        )
        cur_rows = []
        for x in seq:
            j = name, x["tick"]
            v = visual.pop(j)
            p = coords.pop(j)
            z = now.pop(j)
            i = 10 * int(x["tick"])
            s = 10 * int(v["source"])
            require(
                s <= i and v["source"] == p["source"] == x["source"] and p["place"] == pl,
                "source identity",
            )
            require(
                m[i] == (int(z["row_pad"]), int(z["row_surface"]))
                and m[i + 2] == (int(z["step_pad"]), int(z["step_surface"])),
                "gate records",
            )
            visible = proxy(*json.loads(v["xyz"])[1:])
            require(visible == int(v["surface_proxy"] == "4"), "proxy reconstruction")
            d = dict(
                name=name,
                place=pl,
                stage=e["stage"],
                arm=e["arm"],
                tick=x["tick"],
                source=v["source"],
                down=x["down"],
                action=x["action"],
                stable=v["stable6"],
                risk=x["risk"],
                C3_local=x["eligible"],
                C3_vs_C2=int(j in first_diff),
                acted=x["acted"],
                visible=visible,
                clean_capture=proxy(float(p["capture_y_m"]), float(p["capture_z_m"])),
                clean_now=proxy(float(p["now_y_m"]), float(p["now_z_m"])),
                B_capture=int(m[s][1] == 4),
                B_now=int(m[i][1] == 4),
                B_step=int(m[i + 2][1] == 4),
            )
            cur_rows.append(d)
        allpoints.extend(cur_rows)
        gate = cur_rows[-1]
        require(gate["action"] == "RELEASE" or gate["down"] == "0", "no release decision")
        choice = 10 * int(gate["tick"])
        require(choice < op, "opening cannot precede decision")
        # Keep every interval even if a pad returns before first B support.
        landing = next((i for i in range(detach, end, 2) if m[i][1]), None)
        retouch = next((i for i in range(detach, end, 2) if m[i][0]), None)
        stop = landing if landing is not None else end
        bare = sum(2 for i in range(detach, stop, 2) if m[i] == (0, 0))
        supported = int(m[op][1] == 4)
        landed = int(m[detach][1] == 4)
        require(
            (landing is None or m[landing - 2][1] == 0 or landing == detach)
            and int(m[detach - 2][0] > 0)
            and m[op - 2][0] > 0,
            "edges",
        )
        record.append(
            dict(
                name=name,
                place=pl,
                stage=e["stage"],
                arm=e["arm"],
                release="early" if gate["action"] == "RELEASE" else "native",
                had_wait=int(any(q["action"] == "WAIT" for q in seq)),
                decision_ms=choice,
                open_ms=op,
                detach_ms=detach,
                visible=gate["visible"],
                B_choice=gate["B_now"],
                B_open=supported,
                B_open_step=int(m[op + 2][1] == 4),
                B_detach=landed,
                detach_step_ms=detach - 2,
                # First incoming-free contact row i pairs with step i-1.
                B_detach_step=int(m[detach][1] == 4),
                wait_B_ms=landing - detach if landing is not None else None,
                neither_pad_nor_B_ms=bare,
                retouch_before_B=int(retouch is not None and retouch < stop),
                dwell_B_200ms=sum(2 for i in range(detach, end, 2) if m[i][1] == 4),
                detach_z_mm=e["detach_z_mm"],
                detach_vz_mm_s=e["detach_vz_mm_s"],
                first_verify_tick=trial["tick"],
                window_ok=trial["truth"],
                last_observed=int(last[name] == pl),
                task_at42=outcomes[name],
            )
        )
    require(
        not any((visual, coords, now, spans, observed, windows, endpoints, packets))
        and len(allpoints) == 329
        and len(record) == 75,
        "population changed",
    )
    for r, f in zip(record, record[1:], strict=False):
        if r["name"] == f["name"]:
            require(
                int(r["place"]) + 1 == int(f["place"])
                and 10 * int(r["first_verify_tick"]) < f["decision_ms"],
                "order",
            )
    require(
        len(last) == 48 and len(first_diff) == sum(r["C3_vs_C2"] for r in allpoints) == 6, "subset"
    )
    return allpoints, record


def summarize(points):
    for stage in ("D", "V"):
        for name, op in [
            ("all", lambda x: True),
            ("descent", lambda x: x["down"] == "1"),
            ("native_release", lambda x: x["down"] == "0"),
            ("stable_descent", lambda x: x["down"] == x["stable"] == "1"),
            ("C3", lambda x: x["C3_local"] == "1"),
            ("extra", lambda x: x["acted"] == "1"),
            ("C3_vs_C2", lambda x: x["C3_vs_C2"]),
        ]:
            part = [x for x in points if x["stage"] == stage and op(x)]
            for label in ("B_capture", "B_now", "B_step"):
                for estimator in ("visible", "clean_capture", "clean_now"):
                    bins = Counter((x[estimator], x[label]) for x in part)
                    yield dict(
                        stage=stage,
                        scope=name,
                        reference=label,
                        estimate=estimator,
                        n=len(part),
                        positive=sum(x[estimator] for x in part),
                        contact=sum(x[label] for x in part),
                        TP=bins[1, 1],
                        FP=bins[1, 0],
                        FN=bins[0, 1],
                        TN=bins[0, 0],
                    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", type=Path)
    dest = ap.parse_args().write
    pt, rel = analyze()
    if dest:
        dest.mkdir(exist_ok=False)
    for name, content in (("signals", pt), ("transfer", rel), ("confusion", list(summarize(pt)))):
        doc = csvbytes(content)
        if dest:
            with (dest / (name + ".csv")).open("xb") as f:
                f.write(doc)
        else:
            require((SOURCE / (name + ".csv")).read_bytes() == doc, "changed " + name)
    print("S4 support", len(pt), "observed decisions", len(rel), "releases")
    print(Counter((r["stage"], r["release"], r["B_open"], r["B_detach"]) for r in rel))
