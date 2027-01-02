"""Match the first carry proposal and the first qualifying SL receipt independently."""

import math

from .archives import require
from .onset import STATE, TICK, next_inference, read_at, step


def first_carry(proposals):
    tag = None
    for saved in proposals:
        p = saved["proposal"]
        if not p:
            continue
        if "walk:carry_a_to_b=" in (p["reason"] or ""):
            tag = p["tick"]
        elif "walk:" in (p["reason"] or ""):
            tag = None
        if tag is not None and p["packet"][0] == 5:
            require(saved["tick"] == p["tick"] and saved["packet"] == p["packet"], "proposal")
            return tag, saved
    return tag, None


def first_event(events, states):
    for i, e in enumerate(events):
        if e["event"] == "walk":
            s = read_at(states, STATE, int(e["step"]))
            if s[59] == 3 and s[51] > 0.54:
                return i
    return None


def interval(events, i, first):
    e = events[i]
    rx = int(e["step"])
    until = rx + round(float(e["dur"]) * 500)
    replace = next(
        (int(a["step"]) for a in events[i + 1 :] if a["event"] in ("walk", "cancel", "release")),
        None,
    )
    # New order at exactly infer: previous command was already copied.
    end = min(until, replace) if replace is not None else until
    return {
        "live_ms": 2 * (end - rx),
        "same_step": int(replace == rx),
        "same_infer": int(replace == step(first)),
        "cut_before": int(replace is not None and replace < step(first) or until <= step(first)),
    }


def bind(events, i, proposals, cell, ticks, tag):
    e = events[i]
    cid, epoch, t, k = map(int, [e["id"], e["epoch"], e["tick"], e["step"]])
    matches = [p for p in proposals if p["packet"][1] == cid]
    require(len(matches) == 1 and matches[0]["state"] == "sent", "sent binding")
    packet = matches[0]["packet"]
    require(
        packet[0] == 5
        and packet[2] == epoch
        and matches[0]["tick"] <= t
        and all(
            math.isclose(float(e[n]), x, abs_tol=1e-9)
            for n, x in zip(("dx", "dy", "dz", "dur"), packet[3:7], strict=True)
        ),
        "event binding",
    )
    d = 2300 + cell["shift"] + 2 * t
    require(step(d) == k and t >= 0, "receipt clock")
    phase = cell["phase"]
    first = next_inference(phase, d)
    prev = read_at(ticks, TICK, d - 1)[4]
    for drive in range(d, first + 1):
        value = read_at(ticks, TICK, drive)[4]
        require(value - prev == int(drive % 4 == phase), "RL counter")
        prev = value
    a = dict(
        cid=cid,
        epoch=epoch,
        tick=t,
        k=k,
        drive=d,
        infer_k=step(first),
        delay_ms=2 * (step(first) - k),
        zero=int(math.hypot(*packet[3:5]) == 0),
        **interval(events, i, first),
    )
    return {tag + "_" + name: value for name, value in a.items()}


def anchors(cell, record, events, states, ticks):
    require(record["binding"]["task_id"] == cell["run_id"], "task mismatch")
    proposals = record["proposals"]
    tag, first = first_carry(proposals)
    sl = first_event(events, states)
    out = dict(tag=tag, leg_drive_step=None)
    if first is not None:
        p = first["proposal"]
        cid = p["cid"]
        require(p["packet"][1] == cid and p["packet"][2] == p["epoch"], "proposal epoch")
        out.update(
            proposal=p["tick"],
            p_id=cid,
            p_epoch=p["epoch"],
            p_state=first["state"],
            p_zero=int(math.hypot(*p["packet"][3:5]) == 0),
        )
        require((str(cid) in record["withdrawn"]) == (first["state"] == "withdrawn"), "withdrawal")
        indices = [i for i, e in enumerate(events) if e["event"] == "walk" and int(e["id"]) == cid]
        require(len(indices) <= 1, "duplicate receipt")
        if indices:
            i = indices[0]
            out.update(bind(events, i, proposals, cell, ticks, "walk"))
            out["before_sl"] = (
                sum(1 for e in events[i:sl] if e["event"] == "walk") if sl is not None else None
            )
    if sl is not None:
        out.update(bind(events, sl, proposals, cell, ticks, "sl"))
    if "walk_k" in out and sl is not None:
        out["lag_ms"] = 2 * (out["sl_k"] - out["walk_k"])
    return out
