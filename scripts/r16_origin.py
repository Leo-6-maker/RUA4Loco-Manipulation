"""Disambiguate the WBC reset from the last changed target topic and join exact command values."""

import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from r7_common import WS, lines, read, require, rows, sha, write
from r14_score import runpath
from r16_baseline import C03, OLD, ROOT, records

from rua.evaluation.r2 import table


def inspect(folder):
    p = runpath(folder)
    ev = lines(p / "ros.jsonl")
    ts, data = next((t, v) for t, k, v in ev if k == "precheck")
    ee_at, first = next((t, v) for t, k, v in ev if k == "ee" and v[2])
    mode = next(t for t, k, v in ev if k == "mode" and v == "WBC")
    target_at, target = next((t, v) for t, k, v in reversed(ev) if k == "target_window" and t < ts)
    pol_at, policy = next((t, v) for t, k, v in ev if k == "policy_window" and t >= mode)
    b = table(p, "bridge")
    act = b[b[:, 1] <= ts][-1]
    stamp, pose = data["reference_window"]
    br = b[(b[:, 1] >= pol_at) & (b[:, 1] <= ts)]
    matches = (
        (br[:, 74] == stamp[0])
        & (br[:, 75] == stamp[0])
        & (br[:, 83] == 1)
        & np.all(br[:, 76:83] == pose[0], axis=1)
    )
    loaded = read(p / "loaded.json")["go2_x5_ocs2_node"]
    exe = Path(read(folder / "libraries.json")["go2_x5_ocs2_node"]["exe"])
    require(sha(exe) == loaded["sha"], "loaded overlay")
    return dict(
        slot=folder.name,
        run=p.name,
        mode=mode,
        enabled=ee_at,
        reset_logged="MPC node has been reset" in (p / "wbc.log").read_text(errors="replace"),
        stamp=first[0],
        topic_stamp=target[0][0],
        topic_at=target_at,
        first_enabled_exact=first[0] == stamp[0] and first[1] == pose[0],
        first_policy_at=pol_at,
        first_policy_exact=policy == [stamp, pose],
        preflight=ts,
        last_bridge=act[1],
        bridge_exact=bool(act[74] == act[75] == stamp[0] and np.array_equal(act[76:83], pose[0])),
        bridge_same=int(sum(matches)),
        bridge_total=len(br),
        topic_gap_mm=1000 * math.dist(target[1][-1][:3], pose[0][:3]),
        overlay=loaded["sha"],
        selected_policy_id="UNKNOWN",
    )


def join(folder):
    p = runpath(folder)
    ev = lines(p / "ros.jsonl")
    b = table(p, "bridge")
    a = table(p, "sim2")
    earlier = records(ROOT / "feedback_coverage.csv")
    for ch in ("ac", "bc"):
        row = next(r for r in earlier if r["slot"] == folder.name and r["key"] == ch)
        begin, end = map(float, (row["last_log"], row["next_log"]))
        by = defaultdict(list)
        seen = defaultdict(list)
        for t, k, v in ev:
            if k == ch:
                seen[tuple(v if k == "ac" else v[4:6])].append(t)
        for r in b:
            value = r[56:62] if ch == "ac" else r[72:74].astype("float32")
            by[tuple(value)].append(r)
        for key, hits in by.items():
            if len(hits) != 1:
                continue
            r = hits[0]
            if not begin < r[1] < end:
                continue
            probes = seen[key]
            rx = a[(a[:, 3] == 8) & np.all(a[:, 8:14] == key, axis=1)] if ch == "ac" else []
            wall = probes[0] if len(probes) == 1 else None
            yield dict(
                slot=folder.name,
                key=ch,
                scope="arm-6 exact" if ch == "ac" else "pitch-roll float32 signature only",
                bridge_index=int(r[0]),
                bridge_s=r[1],
                observation_mpc_s=r[4],
                sim_arm_rx_s=rx[0, 1] if len(rx) == 1 else None,
                log_matches=len(probes),
                probe_s=wall,
                lag_ms=(wall - r[1]) * 1000 if wall else None,
                original_publish_time="UNKNOWN",
                take_time="UNKNOWN",
            )


if __name__ == "__main__":
    samples = [inspect(C03 / k) for k in ("D0", "X1", "X2", "Q-D", "Q-A")]
    samples.extend(
        inspect(OLD / a["group"] / a["slot"]) for a in read(ROOT / "baseline.json")["groups"]
    )
    rows(ROOT / "reset.csv", samples)
    both = list(join(OLD / "g01/P2-B")) + list(join(OLD / "g02/P3-B"))
    rows(ROOT / "command_links.csv", both)
    build = read(Path.home() / ".cache/rua-e003-r2/build.json")
    bridge = "src/ctrl/go2_x5_ocs2/src/WbcBridgeCore.cpp"
    node = "src/ctrl/go2_x5_ocs2/src/go2_x5_ocs2_node.cpp"
    require(
        sha(WS / bridge) == build["inputs"][bridge]
        and all(
            r["overlay"] == build["products"]["lib/go2_x5_ocs2/go2_x5_ocs2_node"] for r in samples
        ),
        "runtime identities",
    )
    write(
        ROOT / "origin.json",
        dict(
            bridge=sha(WS / bridge),
            node_source=sha(WS / node),
            node_build_pin=node in build["inputs"],
            installed=sha(WS / "install/lib/go2_x5_ocs2/go2_x5_ocs2_node"),
            actual=samples[0]["overlay"],
        ),
    )
    for field in ["first_enabled_exact", "first_policy_exact", "bridge_exact", "reset_logged"]:
        print(field, sum(x[field] for x in samples), len(samples))
    for slot in ["P2-B", "P3-B"]:
        for k in ["ac", "bc"]:
            rs = [r for r in both if r["slot"] == slot and r["key"] == k]
            print(slot, k, len(rs), [round(x["lag_ms"], 3) for x in rs if x["lag_ms"]])
