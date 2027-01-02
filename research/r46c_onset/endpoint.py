"""Rescore archived SL outcomes from raw streams. No access to actor or transport.

This reader produces a physical record, including explicit missing local endpoints.
It cannot grant execution credit, prove an intervention, or certify an XR receipt.
"""

import argparse
import csv
from pathlib import Path

from research.r46c.anchors import first_event
from research.r46c.archives import digest, load, require, save
from research.r46c.finish import measure_sl
from research.r46c.onset import STATE

from .pair import score
from .recount import OUT, rows
from .sources import g2_rows


def physical(d, origin, receipt, exit_code):
    """receipt = externally verified physical step of first proposal, None if no receipt."""
    from research.r37.retreat import independent

    with (d / "events.csv").open() as f:
        events = list(csv.DictReader(f))
    with (d / "states.bin").open("rb") as f:
        a = first_event(events, f)
        sl = None if a is None else int(events[a]["step"])
        f.seek(STATE.size * origin)
        data = list(STATE.iter_unpack(f.read()))
    if receipt is not None:
        require(
            any(e["event"] == "walk" and int(e["step"]) == receipt for e in events),
            "missing receipt",
        )
    result = score(events, data, origin, receipt, sl)
    result["sl_relative_ms"] = (sl - origin) * 2 if sl is not None else None
    result["walk_relative_ms"] = (receipt - origin) * 2 if receipt is not None else None
    # Preserve any available onset even when the terminal stream is interrupted.
    result.update(at42=None, exit42=None, joint_exit=None, exit_ms=None, state="incomplete")
    if len(data) < 21000 or exit_code != 0:
        return result
    grips = {int(e["step"]) - origin: float(e["grip"]) for e in events if e["event"] == "grip"}
    first = measure_sl(data, grips)
    other = independent(d, "SL", origin, exit_code, load(d / "physical.json"))
    facts = other["facts"]
    if not facts["clean_end"] or facts["safety_stop"]:
        result.update(state="protection_or_end")
        return result
    for a, b in (
        ("at42", "at42"),
        ("floor_ms", "floor_ms"),
        ("first_ms", "first_window_ms"),
        ("last_chain", "last_chain"),
        ("detach_ms", "last_detach_ms"),
    ):
        require(first[a] == facts[b], "independent grade " + a)
    measured = int(other["exit"]["measured_exit42"])
    result["floor_to42_ms"] = result.pop("floor_ms")
    result.update(
        first,
        state="complete",
        exit42=measured,
        joint_exit=first["at42"] * measured,
        exit_ms=other["exit"]["exit_confirmed_ms"],
    )
    return result


def run(root, dest):
    out = []
    for (k, d, c, h, ledger), clock in zip(g2_rows(root), rows(OUT / "v_clock.csv"), strict=True):
        require(h == clock["seal"] and k["run_id"] == clock["run_id"], "source")
        for name in ("termination.json", "markers.csv"):
            require(load(d / "hashes.json")[name] == digest(d / name), "seal")
        r = physical(
            d, c["origin_step"], int(clock["receipt_k"]), load(d / "termination.json")["exit_code"]
        )
        require(
            r["alignment"] == "aligned"
            and r["walk"] == r["sl"]
            and str(r["at42"]) == ledger["at42"]
            and str(r["exit42"]) == ledger["measured_exit42"],
            "historical join",
        )
        a = r.pop("sl")
        r.pop("walk")
        r.pop("J")
        out.append(
            dict(
                block=k["block"],
                **r,
                off_vx=a.get("off_vx"),
                tap_mx=a.get("tap_mx"),
                historical_at42=ledger["at42"],
                historical_J=ledger["J"],
            )
        )
    save(dest / "panel_tail.csv", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    run(a.root, a.out)
