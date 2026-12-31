"""Exact observed schedules. Do not continue an alternative beyond its first departure."""

from __future__ import annotations

import argparse
import hashlib
import os
import struct
from dataclasses import asdict
from pathlib import Path

from research.r36b.runtime import effective, request_for
from research.r36b.vision import VisionStream

from .provider import Placement
from .records import REPORT, canonical, check, csvfile, data, digest, save


def stream(p, c, r):
    tape = VisionStream(c["vision_seed"])
    frames = []
    for raw, obs in zip(
        struct.iter_unpack("<52dQ", (p / "feed.bin").read_bytes()), r["vision"], strict=True
    ):
        frame = tape.push(raw[:-1], raw[-1], obs["visible_ns"])
        check(frame.audit() == obs, "observation hash")
        if not frame.protected:
            frames.append(frame)
    return frames


def follow(c, r, frames, rule, request):
    model = Placement(request, rule)
    left = 0
    n = matches = rollbacks = sent = 0
    h = hashlib.sha256()
    last_wire = None
    diff = None
    last_tick = None
    for a in r["proposals"]:
        t = a["tick"]
        while left < len(frames) and frames[left].tick <= t:
            f = frames[left]
            model.ingest(f, effective(c, f.tick)[1])
            h.update(bytes.fromhex(r["vision"][left]["row_sha256"]))
            left += 1
        if a["proposal"] is None:
            check(a["packet"][0] in (0, 2, 4), "uncontrolled action")
            continue
        check(f.tick == t, "bad prefix clock")
        xy, ver = effective(c, t)
        q = model.propose(
            f.row,
            goal_xy=xy,
            goal_version=ver,
            vision_tick=f.source_tick,
            vision_age_ms=f.vision_age_ms,
        )
        last_tick = t
        n += 1
        if (
            a["phase"] != q.phase
            or tuple(a["packet"]) != q.packet
            or a["proposal"]["reason"] != q.reason
        ):
            # Only a D2 decision is comparable. No replay of the old event on changed input.
            check(
                model.choices[-1]["tick"] == t
                and model.choices[-1]["action"] != "KEEP"
                and q.packet[0] == 0
                and a["packet"][0] == 1,
                "outside intervention",
            )
            diff = dict(
                tick=t,
                original_cid=int(a["packet"][1]),
                original_phase=a["phase"],
                choice=model.choices[-1]["action"],
                new_phase=q.phase,
                new_op=int(q.packet[0]),
                original_dz_mm=1000 * a["packet"][5],
                original_disposition=a["state"],
                alternative_outcome=None,
                observed_only_through=t,
            )
            check(q.packet != tuple(a["packet"]), "no packet change")
            break
        check(canonical(asdict(q)) == canonical(a["proposal"]), "state or proposal mismatch")
        h.update(canonical(a))
        matches += 1
        if a["state"] == "withdrawn":
            old = model._model
            count = old.sub_iters
            model.withdraw(q, a["reason"])
            check(model._model.sub_iters == count, "withdrawal advanced count")
            rollbacks += 1
        else:
            check(a["state"] in ("idle", "sent"), "unresolved")
            model.commit(q)
            if q.cid:
                evidence = r["sent"][str(q.cid)]
                model.sent(q, evidence)
                sent += 1
                h.update(canonical(evidence))
                last_wire = q.cid
    if diff is None:
        check(canonical(model.summary()) == canonical(r["policy"]), "terminal summary")
    return dict(
        order=c["order"],
        block=c["block_id"],
        arm=c["arm"],
        rule=rule,
        source=c["run_id"],
        matched=matches,
        examined=n,
        sent=sent,
        withdrawals=rollbacks,
        through=last_tick,
        last_common_packet=last_wire,
        visible_sha256=h.hexdigest(),
        difference=diff,
        witnesses=model.choices,
    )


def historic(raw, orders, rules):
    out = []
    for c in data(raw / "assigned.json")[:22]:
        if c["policy"] != "H1" or c["order"] not in orders:
            continue
        d = raw / c["run_id"]
        r = data(d / "record.json")
        request = request_for(c)
        frames = stream(d, c, r)
        for rule in rules:
            item = follow(c, r, frames, rule, request)
            check(rule != "original" or item["difference"] is None, "C0 not H1")
            print(c["order"], rule, item["through"], item["difference"], flush=True)
            out.append(item)
    return out


def reduce(items):
    first = []
    for d in items:
        diff = d["difference"] or {}
        q = d["witnesses"][-1] if diff else {}
        first.append(
            dict(
                order=d["order"],
                block=d["block"],
                arm=d["arm"],
                rule=d["rule"],
                matched=d["matched"],
                sent=d["sent"],
                withdrawals=d["withdrawals"],
                last_id=d["last_common_packet"],
                through=d["through"],
                first=diff.get("tick"),
                orig=diff.get("original_cid"),
                new=diff.get("choice"),
                progress_mm=q.get("now", {}).get("progress"),
                xy_mm=q.get("now", {}).get("xy"),
                stable=q.get("now", {}).get("consecutive"),
                low_mm=(q.get("estimate") or {}).get("lower"),
                wrist_mm=(q.get("estimate") or {}).get("wrist"),
                bottom_mm=(q.get("estimate") or {}).get("bottom"),
                score_alternative=None,
                hash=digest(d),
            )
        )
    return first


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dest", type=Path)
    ap.add_argument("--only", type=int, nargs="+", default=list(range(1, 23)))
    ap.add_argument(
        "--rules", nargs="+", default=["original", "limit", "stall", "budget", "attenuation"]
    )
    a = ap.parse_args()
    results = historic(Path(os.environ["RAW"]), a.only, a.rules)
    a.dest.mkdir(exist_ok=False)
    save(a.dest / "witnesses.json", results)
    csvfile(a.dest / "first.csv", reduce(results))
    check(REPORT.is_dir(), "project root")


if __name__ == "__main__":
    main()
