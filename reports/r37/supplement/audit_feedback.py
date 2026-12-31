"""Portable S1 comparison with and without knowledge of the future close phase."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from .audit_contact import ROOT, csvbytes, read, require


def witness(r):
    # Distances and rates, smaller means less clearance and faster loss.
    return tuple(float(r[k]) for k in ("wrist_mm", "wrist_rate_mm_s", "tcp_rate_mm_s"))


def reduce_rows(x, obs):
    h, v, t = witness(x)
    names = [set() for _ in range(5)]
    for key, (a, b, c) in obs:
        for s, ok in zip(
            names, (a <= h, b <= v, c <= t, a <= h and b <= v, a <= h and c <= t), strict=True
        ):
            if ok:
                s.add(key)
    return dict(
        clearance=len(names[0]),
        loss_rate=len(names[1]),
        descent=len(names[2]),
        gap_and_loss=len(names[3]),
        gap_and_descent=len(names[4]),
        gap_and_loss_names="|".join(sorted(names[3])) or "none",
    )


def recount():
    raw = read(ROOT / "grip/window.csv")
    packets = read(ROOT / "feedback/published.csv")
    p = {(r["name"], int(r["dt_ms"])): r for r in raw}
    controls = defaultdict(list)
    for r in raw:
        if r["name"] != "V-17":
            controls["any_2ms"].append((r["name"], witness(r)))
    by = defaultdict(list)
    for r in packets:
        by[r["name"]].append(r)
    require(len(p) == len(raw) == 12425 and len(by) == 71, "population")
    for key, rs in by.items():
        require([int(r["dt_ms"]) for r in rs] == list(range(-300, 50, 10)), "window")
        last = None
        for r in rs:
            dt = int(r["dt_ms"])
            tx, vis = int(r["packet_ns"]), int(r["visible_ns"])
            require(tx <= vis and int(r["source"]) <= int(r["tick"]), "feed")
            if r["decision_ns"] != "NA":
                require(r["selected"] == "1" and int(r["decision_ns"]) >= vis, "selection")
            else:
                require(r["selected"] == "0" and r["action"] == r["phase"] == "NA", "gap")
            w = p[key, dt]
            for k in ("wrist_mm", "wrist_rate_mm_s", "tcp_rate_mm_s", "tcp_mm"):
                require(abs(float(r[k]) - float(w[k])) < 1e-6, "pose or clock")
            if last is not None:
                require(
                    int(last["tick"]) + 1 == int(r["tick"])
                    and int(last["packet_ns"]) < tx
                    and r["previous_selected"] == last["selected"],
                    "interval",
                )
                for pose, rate in (("wrist_mm", "wrist_rate_mm_s"), ("tcp_mm", "tcp_rate_mm_s")):
                    residual = (float(r[pose]) - float(last[pose])) * 100 - float(r[rate])
                    require(abs(residual) < 1.1e-6, "backward rate")
            last = r
            if key != "V-17":
                controls["any_10ms"].append((key, witness(r)))
                controls[dt].append((key, witness(r)))
                if r["selected"] == r["previous_selected"] == "1":
                    controls["selected_pair"].append((key, witness(r)))
    commands = read(ROOT / "grip/V17_commands.csv")
    cmd = commands[-1]
    f = {int(r["tick"]): r for r in by["V-17"]}
    a, b, c = (f[int(cmd[k])] for k in ("propose_tick", "write_tick", "rx_tick"))
    require(
        a["action"] == "sent"
        and cmd["cid"] == "1010"
        and cmd["decision_w_ns"] == a["decision_ns"]
        and a["tick"] == "606"
        and b["tick"] == "607"
        and c["tick"] == "608"
        and b["selected"] == "0",
        "last choice",
    )
    timeline = [
        int(a["decision_ns"]),
        int(b["visible_ns"]),
        int(cmd["gate_w_ns"]),
        int(cmd["send_w_ns"]),
        int(cmd["end_w_ns"]),
        int(c["packet_ns"]),
        int(cmd["receive_w_ns"]),
        int(c["visible_ns"]),
        int(c["decision_ns"]),
    ]
    require(timeline == sorted(timeline) and len(set(timeline)) == len(timeline), "send order")
    result = []
    for t, x in f.items():
        h, v, s = witness(x)
        dt = int(x["dt_ms"])
        alarm = int(x["native_alarm_ns"])
        info = dict(
            tick=t,
            dt_ms=dt,
            wrist_mm=h,
            loss_mm_s=v,
            tcp_mm_s=s,
            chosen=x["selected"],
            consecutive_chosen=int(x["selected"] == x["previous_selected"] == "1"),
            from_visible_ms=(alarm - int(x["visible_ns"])) / 1e6,
            from_choice_ms=(alarm - int(x["decision_ns"])) / 1e6
            if x["decision_ns"] != "NA"
            else None,
        )
        for mode, control in (
            ("same", controls[dt]),
            ("all_publications", controls["any_10ms"]),
            ("all_adjacent_choices", controls["selected_pair"]),
            ("all_regular_frames", controls["any_2ms"]),
        ):
            n = len(set(k for k, _ in control))
            require(n == 70, "missing comparator")
            result.append(
                dict(info, mode=mode, tasks=n, frames=len(control), **reduce_rows(x, control))
            )
    print(
        "S1 feedback",
        len(packets),
        "selected",
        Counter(r["selected"] for r in packets),
        "comparisons",
        len(result),
    )
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", type=Path)
    args = ap.parse_args()
    content = csvbytes(recount())
    if args.write:
        with args.write.open("xb") as stream:
            stream.write(content)
    else:
        require((ROOT / "feedback/matches.csv").read_bytes() == content, "feedback differences")
