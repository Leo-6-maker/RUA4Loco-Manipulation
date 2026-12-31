"""Matched comparisons on actual branches. No counterfactual physics."""

from __future__ import annotations

from collections import defaultdict

import numpy as np

from .audit_io import check
from .measure import END, first, ms, states
from .mechanisms import OPS, packet_payload
from .summary import CONTRASTS


def divergence(left, right):
    """Return first unequal time-keyed event, preserving an empty side."""
    for t in sorted(set(left) | set(right)):
        if left.get(t) != right.get(t):
            return t, left.get(t), right.get(t)
    return None, None, None


def actions(cmds):
    series = {
        k: defaultdict(list) for k in ("write", "rx", "accepted", "drive", "opportunity", "veto")
    }
    for c in cmds:
        active = (c["op"], tuple(c["payload"]))
        if c["state"] == "withdrawn":
            series["veto"][c["check"] * 10].append((*active, c["reason"]))
            continue
        series["write"][c["sent_tick"] * 10].append(active)
        series["rx"][c["rx_tick"] * 10].append((c["rx"], c["payload"]))
        if c["accepted"]:
            series["accepted"][c["rx_tick"] * 10].append(active)
        if c["drive_ms"] is not None:
            series["drive"][c["drive_ms"]].append(active)
        if c["proxy_ms"] is not None:
            series["opportunity"][c["proxy_ms"]].append(active)
    return series


def decisions(record):
    indices = {}
    phases = {}
    proposed = {}
    opinions = {}
    for p in record["proposals"]:
        t = 10 * p["tick"]
        indices[t] = p["source_tick"]
        phases[t] = p["phase"]
        pkt = p["packet"]
        if pkt[0]:
            proposed[t] = [(OPS[int(pkt[0])], packet_payload(pkt))]
    for d in record["policy"]["decisions"]:
        if d["point"] in (
            "D1_station_a",
            "D1_station_b",
            "D3_recover_a",
            "D3_recover_b",
            "D2_pre_release",
            "D1_recover_b",
            "H2_selector",
            "verify",
        ):
            opinions.setdefault(10 * d["tick"], []).append((d["point"], d["choice"]))
    trace = {}
    for t, phase in record["policy"]["trace"]:
        trace.setdefault(10 * t, []).append(phase)
    return dict(selected=indices, phase=trace, logic=opinions, candidate=proposed)


def physical(post_l, post_r):
    n = min(len(post_l), len(post_r), END)
    a, b = post_l[:n], post_r[:n]

    def dist(i):
        return np.linalg.norm(a[:, i : i + 3] - b[:, i : i + 3], axis=1)

    base, tcp, obj = dist(8), dist(15), dist(49)
    # No wall times, solver timings, requested targets or mode IDs here.
    state = (
        (a[:, 8:39] != b[:, 8:39]).any(axis=1)
        | (a[:, 45:47] != b[:, 45:47]).any(axis=1)
        | (a[:, 49:60] != b[:, 49:60]).any(axis=1)
        | (a[:, 61] != b[:, 61])
    )
    d = np.maximum(np.maximum(base, tcp), obj)
    return dict(
        common_steps=n,
        first_state_ms=ms(first(state)),
        first_motion_1um_ms=ms(first(d >= 1e-6)),
        first_motion_1mm_ms=ms(first(d >= 0.001)),
        first_tcp_1mm_ms=ms(first(tcp >= 0.001)),
        first_base_1mm_ms=ms(first(base >= 0.001)),
        first_object_1mm_ms=ms(first(obj >= 0.001)),
        first_pad_ms=ms(first(a[:, 59] != b[:, 59])),
        first_support_ms=ms(first(a[:, 61] != b[:, 61])),
    )


def timeline(row, record, cmds):
    return dict(row=row, **actions(cmds), **decisions(record))


def compare(base, variants):
    rows = []
    for block, b in variants.items():
        for contrast, weights in CONTRASTS.items():
            if len(weights) != 2 or not all(a in b for a in weights):
                continue
            left_arm, right_arm = weights
            check(weights[left_arm] == 1 and weights[right_arm] == -1, "contrast orientation")
            left, right = b[left_arm], b[right_arm]
            x, y = left["row"], right["row"]
            physical_known = x["at42"] is not None and y["at42"] is not None
            acc_known = x["full_acceptance"] is not None and y["full_acceptance"] is not None
            out = dict(
                block_id=block,
                contrast=contrast,
                template=x["template"],
                xr_added_ms=x["xr_added_ms"],
                left_order=x["order"],
                right_order=y["order"],
                physical_delta=int(x["at42"]) - int(y["at42"]) if physical_known else None,
                acceptance_delta=int(x["full_acceptance"]) - int(y["full_acceptance"])
                if acc_known
                else None,
            )
            for which in (
                "selected",
                "phase",
                "logic",
                "candidate",
                "write",
                "rx",
                "accepted",
                "drive",
                "opportunity",
                "veto",
            ):
                t, v1, v2 = divergence(left[which], right[which])
                out[which + "_ms"] = t
                if t is not None:
                    out[which + "_left"] = v1
                    out[which + "_right"] = v2
            out.update(
                physical(
                    states(base / x["run_id"])[x["origin_step"] :],
                    states(base / y["run_id"])[y["origin_step"] :],
                )
            )
            out["physical_before_h2"] = None
            if contrast in ("11-01", "10-00"):
                t = x["first_change"]
                if t is not None and out["first_state_ms"] is not None:
                    out["physical_before_h2"] = out["first_state_ms"] < 10 * t
            for k in (
                "path_m",
                "first_window_ms",
                "last_open_ms",
                "claim_ms",
                "wall_ms",
                "busy",
                "policy_commands",
                "regrasp",
                "last_retract_exit_ms",
            ):
                out[k + "_delta"] = (
                    x[k] - y[k] if x.get(k) is not None and y.get(k) is not None else None
                )
            rows.append(out)
    return rows
