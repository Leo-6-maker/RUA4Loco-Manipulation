"""Post-hoc read-only probe, never imported by the R36 runner.

Check a kinematic upper envelope before closing, opening or deepening a
descent. An observed active ID is a proxy, not a solver target or an ACK.
The guard under study is deliberately not fitted to an alarm.
"""

from __future__ import annotations

import argparse
import math
import struct
from pathlib import Path

from .audit_io import ROOT, check, digest, encode, parse, read, read_csv, sha, table, verify_design

FAMILIES = {
    "DESCEND_GRASP": ("CLOSE_GRIP", "LIFT"),
    "REGRASP_B_DESCEND": ("REGRASP_B_CLOSE", "REGRASP_B_LIFT"),
    "DESCEND_PLACE": ("RELEASE", "RETRACT"),
}
CAP_MM = 140.0


def project(cmd, feedback):
    """Latest visible TCP at the two decision points; no physical labels."""
    return dict(
        order=cmd["order"],
        block_id=cmd["block_id"],
        arm=cmd["arm"],
        phase=cmd["phase"],
        cid=cmd["cid"],
        propose=cmd["propose"],
        check=cmd["check"],
        epoch=cmd["epoch"],
        prior_id=cmd["prior_id"],
        prior_seen_tick=cmd["prior_seen_tick"],
        propose_tcp_mm=1000 * feedback[int(cmd["propose"])][10],
        check_tcp_mm=1000 * feedback[int(cmd["check"])][10],
        dz_mm=1000 * parse(cmd["payload"])[2] if cmd["op"] == "submit" else None,
    )


def observe(history, q):
    """Use only the real writer's accumulated evidence of active selections."""
    seen = [(x, active) for x, active in history if x["epoch"] == q["epoch"] and active]
    dz = float(q["dz_mm"]) if q["phase"] in FAMILIES else 0.0
    z = float(seen[0][0]["propose_tcp_mm"] if seen else q["propose_tcp_mm"])
    proxy = z + math.fsum(float(x["dz_mm"]) for x, _ in seen)
    tcp = float(q["check_tcp_mm"])
    return dict(
        prior_visible=[int(x["cid"]) for x, _ in seen],
        base_mm=z,
        estimated_anchor_mm=proxy,
        headroom_before_cap_mm=proxy + CAP_MM - tcp if seen else None,
        headroom_if_accepted_then_cap_mm=proxy + dz + CAP_MM - tcp
        if q["phase"] in FAMILIES
        else None,
        headroom_actual_packet_mm=proxy + float(q["dz_mm"]) - tcp
        if seen and q["phase"] in {v[1] for v in FAMILIES.values()}
        else None,
    )


def probe(entries):
    group = None
    prior = []
    raised = []
    out = []
    for q in entries:
        phase = q["phase"]
        if group is not None and phase not in (group, *FAMILIES[group]):
            group = None
        if group is None:
            if phase not in FAMILIES:
                continue
            prior = []
            raised = []
            group = phase
        hand, up = FAMILIES[group]
        valid = q["prior_seen_tick"] != "NA"
        if valid:
            for row in prior + raised:
                earlier = row[0]
                if earlier["cid"] == q["prior_id"]:
                    check(
                        earlier["epoch"] == q["epoch"]
                        and int(earlier["check"]) < int(q["prior_seen_tick"]) <= int(q["check"]),
                        "invalid timing",
                    )
                    row[1] = True
        if phase == up and any(b for _, b in raised):
            continue
        pred = observe(prior, q)
        out.append(
            {
                **q,
                "family": group,
                "stage": ("down" if phase == group else "hand" if phase == hand else "up"),
                **pred,
            }
        )
        if phase == group:
            prior.append([q, False])
        if phase == up:
            raised.append([q, False])
    return out


def extract(root, folder):
    from .measure import states
    from .review.geometry import Geometry

    cmds = read_csv(folder / "commands.csv")
    refs = {(x["order"], x["cid"]): x for x in read_csv(folder / "reference.csv")}
    index = {x["path"]: x["sha256"] for x in read_csv(folder / "raw_index.csv")}
    geometry = Geometry(ROOT / "research/r34/scenes/scene_two_station.xml")
    visible = []
    outputs = []
    for item in verify_design(ROOT, root)[:22]:
        n = str(item["order"])
        run = item["run_id"]
        path = root / run
        for name in ("feed.bin", "states.bin"):
            check(digest(path / name) == index[run + "/" + name], "raw mismatch")
        frames = list(struct.iter_unpack("<52dQ", (path / "feed.bin").read_bytes()))
        factual = [c for c in cmds if c["order"] == n]
        signals = probe([project(c, frames) for c in factual])
        visible.extend(signals)
        x = states(path)[item["origin_step"] :][:21000]
        for h in signals:
            if h["stage"] != "up" or (n, h["cid"]) not in refs:
                continue
            r = refs[n, h["cid"]]
            k = int(r["task_ms"]) // 2
            e = next(
                (
                    5 * int(c["rx_tick"])
                    for c in factual
                    if c["accepted"] == "1" and int(c["cid"]) > int(h["cid"])
                ),
                len(x),
            )
            check(
                k + 77 < e <= len(x) and 0 < float(r["dz_mm"]) <= CAP_MM + 0.00001,
                "incomplete inspection interval",
            )
            stop = e == len(x)
            reference = float(r["z_headroom_mm"])
            near = (
                [geometry.wrist(z[15:18], z[18:27].reshape(3, 3))[0] for z in x[k : k + 78]]
                if h["phase"] != "LIFT"
                else None
            )
            outputs.append(
                dict(
                    order=n,
                    block_id=h["block_id"],
                    arm=h["arm"],
                    phase=h["phase"],
                    cid=h["cid"],
                    bind_ms=k * 2,
                    start_z_mm=float(r["start_z_mm"]),
                    from_mm=float(r["anchor_z_mm"]),
                    dz_mm=float(r["dz_mm"]),
                    end_mm=float(r["end_z_mm"]),
                    target_margin_mm=reference,
                    proxy_mm=h["headroom_actual_packet_mm"],
                    pads=int(x[k, 59]),
                    support=int(x[k, 61]),
                    pad_force_N=float(x[k, 60]),
                    delta_154ms_mm=float(x[k + 77, 17] - x[k, 17]) * 1000,
                    wrist_delta_154ms_mm=near[-1] - near[0] if near else None,
                    wrist_min_154ms_mm=min(near) if near else None,
                    before_next_ms=2 * (e - 1 - k),
                    observations_end=stop,
                    dz_before_next_mm=float(x[e - 1, 17] - x[k, 17]) * 1000,
                    object_dz_before_next_mm=float(x[e - 1, 51] - x[k, 51]) * 1000,
                )
            )
    return visible, outputs


def earlier(evidence, rootmap):
    from .mechanisms import FEEDBACK, PACKET

    all_results = []

    for x in read_csv(evidence / "history_sources.csv"):
        if x["gate_archive"] != "1":
            continue
        name = x["trial"]
        folder = rootmap[x["suite"]] / name
        for f in ("feed.bin", "policy.bin", "decisions.csv", "gate_evidence.json", "events.csv"):
            check(digest(folder / f) == x[f.split(".")[0] + "_sha256"], "input changed")
        checks = read(folder / "gate_evidence.json")["checks"]
        frames = list(FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()))
        stream = PACKET.iter_unpack((folder / "policy.bin").read_bytes())
        events = {e["id"]: e["event"] for e in read_csv(folder / "events.csv")}
        values = []
        for pkt, z in zip(stream, read_csv(folder / "decisions.csv"), strict=True):
            if pkt[0] == 0:
                continue
            cid = str(int(pkt[1]))
            g = checks[cid]
            check(
                g["packet_sha256"] == sha(PACKET.pack(*pkt))
                and int(z["tick"]) == g["proposal_tick"],
                "foreign packet",
            )
            packet = dict(
                order=name,
                block_id=x["suite"],
                arm="NA",
                phase=z["phase"],
                cid=cid,
                propose=g["proposal_tick"],
                check=g["latest_tick"],
                epoch=g["epoch"],
                prior_id=str(g["prior_id"]) if g["prior_id"] is not None else "NA",
                prior_seen_tick=g["seen_tick"] if g["seen_tick"] is not None else "NA",
                payload=encode(pkt[3:7]),
                op="submit" if pkt[0] == 1 else "other",
            )
            values.append(project(packet, frames))
        for j in probe(values):
            g = checks[j["cid"]]
            all_results.append(
                dict(**j, gate=g["r1"], disposition=g["state"], receiver=events.get(j["cid"]))
            )
    check(len({(r["block_id"], r["order"]) for r in all_results}) == 44, "missing controls")
    return all_results


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("raw", "evidence", "out", "b3", "g3", "b43"):
        ap.add_argument("--" + arg, type=Path, required=True)
    a = ap.parse_args()
    signals, results = extract(a.raw, a.evidence)
    history = earlier(a.evidence, {"G3": a.g3, "B3": a.b3, "B43": a.b43})
    a.out.mkdir(exist_ok=False)
    table(a.out / "history_checks.csv", history)
    table(a.out / "descent_checks.csv", signals)
    table(a.out / "rise_checks.csv", results)
    print(f"{len(signals)} prefixes and {len(results)} observed transitions")
