"""C7 offline scoring specification. No run, permit, or transport entry point.

Rows in this module are post-run records. The archive adapter for a future authorised
synchronous runner must be reviewed against that runner. These checks are necessary,
never sufficient evidence of a physical experiment.
"""

import math
import struct
from dataclasses import dataclass

from research.r46c.archives import require
from research.r46c.onset import next_inference, step

from .mechanism import local
from .witness import check_wire


def score(events, records, origin, accepted, sl):
    """Inputs are origin-indexed states through the 42 s deadline, or an observed prefix.
    No imputation of missing triggers. SL and receipt can be distinct."""
    out = {}
    for name, anchor in (("walk", accepted), ("sl", sl)):
        if anchor is None:
            out[name] = dict(status="missing")
            continue
        start = anchor - origin
        require(0 <= start < len(records) and records[start][0] == anchor, "anchor")
        out[name] = local(records[start : start + 1001], sl=name == "sl")
    if sl is not None and accepted is not None:
        require(sl >= accepted, "SL before carry")
    out["alignment"] = (
        "no_walk"
        if accepted is None
        else "no_sl"
        if sl is None
        else "offset"
        if sl != accepted
        else "aligned"
    )
    closes = [
        int(e["step"])
        for e in events
        if e["event"] == "grip"
        and float(e["grip"]) < 0.02
        and origin <= int(e["step"]) < origin + 21000
    ]

    def when(pred):
        return next((2 * i for i, r in enumerate(records[:21000]) if pred(r)), None)

    out.update(J=None, closes=len(closes), floor_ms=when(lambda r: int(r[61]) & 2))
    if accepted is not None:
        later = [s for s in closes if s > accepted]
        out.update(
            recloses=len(later),
            regrip_ms=2 * (later[0] - origin) if later else None,
            relift_ms=when(
                lambda r: (
                    later
                    and r[0] >= later[0]
                    and r[59] == 3
                    and r[61] == 0
                    and r[51] >= 0.58
                    and r[50] < 0.22
                )
            ),
            B_entry_ms=when(lambda r: r[0] >= accepted and r[50] >= 0.68),
            B_support_ms=when(lambda r: r[0] >= accepted and int(r[61]) & 4),
            path_m=sum(
                math.dist(a[8:10], b[8:10])
                for a, b in zip(records[:20999], records[1:21000], strict=False)
            ),
        )
    return out


def ledger(writes, observed, events, origin, *, exit_code, terminal, completed, stop):
    """All packets after credential removal, in occurrence order. Separate terminal witness."""
    require(
        exit_code == 0 and terminal == "simulation_end" and completed and not stop,
        "exit or protection",
    )
    for (p, send), (raw, ns) in zip(writes, observed, strict=True):
        require(
            len(p) == len(raw) == 12
            and tuple(p) == tuple(raw)
            and all(map(math.isfinite, p))
            and not p[8]
            and not any(p[10:])
            and send["send_ns"] <= ns <= send["end_ns"],
            "payload/clock",
        )
    check_wire(writes, events, origin)


@dataclass(frozen=True)
class Match:
    source: str
    # Hash of identical replayed inputs and physics through the pre-write cut.
    prefix: str
    proposal_tick: int
    gate_step: int
    write_step: int
    rx_step: int
    origin: int
    drive: int
    phase: int
    packet: tuple
    # Absolute historical endpoint, captured body offset, first single-knot pose.
    target: tuple
    bind_step: int
    # Actual samples from independent post-write traces, not calculated bounds.
    # Pulse index comes from ticks, not from a motor receipt.
    inference_index: int
    command_seen: tuple
    until_step: int


def commands(p):
    """Command space before policy normalisation, rounded like plant34::dog.cmd."""
    return struct.unpack("<3f", struct.pack("<3f", *p[3:6]))


def attribution(v, f, expected, first_physics):
    """Return earliest possible effect, not actual drive. Reject differences before it."""
    for a in (v, f):
        require(
            a.prefix
            and a.source
            and a.origin <= a.gate_step <= a.write_step <= a.rx_step
            and a.rx_step == step(a.drive)
            and a.bind_step == step(a.drive + 2)
            and a.origin + 5 * a.proposal_tick <= a.gate_step
            and next_inference(a.phase, a.drive) == a.inference_index
            and a.until_step > step(a.inference_index)
            and len(a.target) >= 9
            and all(map(math.isfinite, a.target)),
            "clock or target",
        )
        require(
            len(a.packet) == 12
            and a.packet[0] == 5
            and math.hypot(*a.packet[3:5]) > 0
            and a.packet[8] == 0
            and all(map(math.isfinite, a.packet))
            and a.command_seen == commands(a.packet),
            "not observed",
        )
    for key in (
        "source",
        "prefix",
        "proposal_tick",
        "gate_step",
        "write_step",
        "rx_step",
        "origin",
        "drive",
        "phase",
        "inference_index",
        "bind_step",
    ):
        require(getattr(v, key) == getattr(f, key) == expected[key], "source mismatch " + key)
    require(
        v.packet == expected["packet"] and v.target == expected["target"] == f.target,
        "reference or V drift",
    )
    require(
        f.packet == v.packet[:3] + tuple(0.75 * x for x in v.packet[3:5]) + v.packet[5:],
        "other intervention",
    )
    require(v.command_seen != f.command_seen, "indistinguishable input")
    apply = step(v.inference_index + 1)
    # Compare pre-step channels only. Their first possible change is k_apply+1.
    require(first_physics is None or first_physics > apply, "premature physical divergence")
    return apply


def compare(v, f, limits, *, aligned, changed):
    """Signed +X, not absolute speed. Keep measured endpoints even for exclusions."""
    out = dict(eligible=int(aligned and changed), J=None)
    for key in ("at42", "joint_exit", "floor", "hazard"):
        out[key] = None if v.get(key) is None or f.get(key) is None else int(f[key]) - int(v[key])
    for key, metric in (("off_vx", "vx"), ("tap_mx", "mx")):
        a, b = v.get(key), f.get(key)
        out["delta_" + key] = out["resolved_" + key] = None
        if a is None or b is None:
            continue
        require(
            math.isfinite(a)
            and math.isfinite(b)
            and math.isfinite(limits[metric])
            and limits[metric] > 0,
            "metric",
        )
        effect = b - a
        out["delta_" + key] = effect
        if not out["eligible"]:
            continue
        fields = ("vx_step", "vx_mid", "vx_fd_err") if metric == "vx" else ("mx_step", "mx_mid")
        if any(row.get(name) is None for row in (v, f) for name in fields):
            continue
        radius = sum(max(float(row[name]) for name in fields) for row in (v, f))
        require(math.isfinite(radius) and radius >= 0, "sensitivity")
        bound = max(limits[metric], radius)
        out["bound_" + key] = bound
        out["resolved_" + key] = int(effect > bound) - int(effect < -bound)
    return out
