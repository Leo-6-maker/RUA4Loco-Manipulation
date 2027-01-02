"""One serial reader. Produce only derived, non-credentialed fields. Never open live roots."""

import argparse
import csv
import hashlib
import io
import json
import math
import struct
import time
from pathlib import Path

from research.r46c.anchors import anchors
from research.r46c.archives import cases, digest, load, pause_if_busy, require
from research.r46c.ledger import SOURCES
from research.r46c.onset import STATE, TICK, read_at, step
from research.r46c.targets import mapped

from .lift import view, visible
from .mechanism import local
from .recount import migration, rows
from .sources import PUB, M, check_base

FEED = struct.Struct("<52dQ")
WIRE = struct.Struct("<12d")
FILES = (
    "events.csv",
    "feed.bin",
    "ticks.bin",
    "states.bin",
    "policy.bin",
    "gate_evidence.json",
    "decisions.csv",
    "record.json",
)


def read(d, h, mib_s):
    require(digest(d / "hashes.json") == h, "local seal")
    hashes = load(d / "hashes.json")
    out = {}
    for name in FILES:
        buf = bytearray()
        with (d / name).open("rb") as stream:
            while True:
                t = time.monotonic()
                chunk = stream.read(512 * 1024)
                if not chunk:
                    break
                buf.extend(chunk)
                if mib_s:
                    time.sleep(max(0, len(chunk) / (1024**2 * mib_s) - (time.monotonic() - t)))
        require(hashlib.sha256(buf).hexdigest() == hashes[name], "sealed " + name)
        out[name] = buf
    return out


def selection(root):
    check_base()
    base = rows(PUB / "onsets.csv") + rows(PUB / "others.csv")
    db = {(r["cohort"], r["order"]): r for r in base}
    for r in migration():
        yield (
            dict(
                cohort="r45M",
                source_sha=M,
                stage="M",
                block=r["block"],
                arm="V",
                order=r["order"],
                run_id=r["run_id"],
                attempt=1,
                seal=r["seal"],
                relative=r["relative"],
                phase=r["phase"],
                shift=r["shift"],
                delay=r["xr"],
            ),
            root / "r45-agy-v1-M" / r["run_id"],
            r,
        )
    seq = []
    for k, d, r, _ in cases(root, "all"):
        u = db.pop((k["cohort"], k["order"]))
        require(all(u[n] == v for n, v in k.items()), "identity")
        seq.append(
            (
                k
                | dict(
                    source_sha=SOURCES[k["cohort"]][0],
                    stage=r["stage"],
                    run_id=d.name,
                    attempt=1,
                    seal=u["seal"],
                ),
                d,
                u,
            )
        )
    require(not db, "incomplete")
    yield from sorted(
        seq,
        key=lambda item: (
            item[0]["cohort"] != "r44G2" or item[0]["arm"] != "V",
            item[0]["arm"] != "V",
        ),
    )


def timeline(k, stream):
    stream.seek(STATE.size * k)
    return list(STATE.iter_unpack(stream.read(1001 * STATE.size)))


def estimate(raw, feed, rec, decision, sent, origin):
    meta = json.loads(raw["gate_evidence.json"])
    when = decision["tick"]
    times = list(csv.DictReader(io.StringIO(raw["decisions.csv"].decode())))
    decision_ns = int(next(v for v in times if int(v["tick"]) == when)["decision_ns"])
    require(
        all(
            row[-1] <= v <= decision_ns
            for row, v in zip(feed, meta["visibility_ns"][: when + 1], strict=True)
        ),
        "visibility",
    )
    require(
        all(rec["sent"][str(int(p[2][1]))]["end_ns"] < decision_ns for p in sent), "predecision"
    )
    out = visible([view(f) for f in feed], sent)
    if out["progress"] == "confirmed":
        t = out["last_t"]
        out.update(visible_z_margin=1000 * (feed[t][10] - 0.611), last_age_ms=10 * (when - t))
    return out


def observation(k, raw, r):
    rec = json.loads(raw["record.json"])
    events = list(csv.DictReader(io.StringIO(raw["events.csv"].decode())))
    states = io.BytesIO(raw["states.bin"])
    ticks = io.BytesIO(raw["ticks.bin"])
    d0 = 2300 + int(k["shift"])
    c = dict(run_id=k["run_id"], phase=int(k["phase"]), shift=int(k["shift"]))
    onset = anchors(c, rec, events, states, ticks)
    out = dict(
        status=r.get("status") if k["stage"] != "M" or k["cohort"] != "r45M" else r["anchor"]
    )
    for name in ("walk_k", "sl_k", "lag_ms", "walk_epoch", "walk_pad"):
        if name == "walk_pad":
            continue
        require(str(onset.get(name, "")) == r[name], "old join " + name)
    if "walk_k" not in onset:
        return out
    ix = onset["walk_k"]
    cid = onset["walk_cid"]
    packets = [
        (v, p)
        for v, p in zip(rec["proposals"], WIRE.iter_unpack(raw["policy.bin"]), strict=True)
        if p[0]
    ]
    require(all(tuple(v["packet"]) == p for v, p in packets), "packet history")
    at = next(i for i, (q, p) in enumerate(packets) if p[1] == cid)
    decision = packets[at][0]
    sent = [(v["tick"], v["phase"], p) for v, p in packets[:at] if v["state"] == "sent"]
    past = [e for e in events if int(e["step"]) < ix]
    require([p[2][1] for p in sent] == [int(e["id"]) for e in past], "history mismatch")
    limit = decision["tick"]
    feed = list(FEED.iter_unpack(raw["feed.bin"][: FEED.size * (limit + 1)]))
    out.update(estimate(raw, feed, rec, decision, sent, step(d0)))
    out.update(
        epoch=onset["walk_epoch"],
        walk_k=ix,
        sl_k=onset.get("sl_k"),
        inference=onset["walk_delay_ms"],
        delay_sl=onset.get("lag_ms"),
        active_ms=onset["walk_live_ms"],
        rx_age_ms=10 * (onset["walk_tick"] - limit),
    )
    w = timeline(ix, states)
    walk = local(w, sl=False)
    out.update(
        walk_pad=walk["initial_pad"], walk_t100_arm=walk.get("t100_arm"), walk_off_ms=walk["off_ms"]
    )
    drive = onset["walk_drive"]
    prior = read_at(ticks, TICK, drive - 1)
    bind = read_at(ticks, TICK, drive + 2)
    true, dx, dy = mapped(
        read_at(states, STATE, ix - 1), read_at(states, STATE, step(drive + 2) - 1), prior[9:12]
    )
    out.update(
        old_x=1000 * prior[9],
        clip_x=dx * 1000,
        clip_y=dy * 1000,
        old_y=1000 * prior[10],
        old_z=1000 * prior[11],
        knots=int(prior[6]),
        new_knots=int(bind[6]),
        bind_error_nm=1e9 * math.dist(true, bind[9:12]),
        goal_dx=(bind[9] - prior[9]) * 1000,
    )
    if out["progress"] == "confirmed":
        t = out["last_t"]
        prev = read_at(ticks, TICK, d0 + 2 * t)
        pk = step(d0 + 2 * t)
        last = read_at(states, STATE, pk)
        _, x0, _ = mapped(
            read_at(states, STATE, ix - 1), read_at(states, STATE, ix - 1), prev[9:12]
        )
        out.update(
            before_clip_same_body=1000 * x0,
            delta_clip_same_body=1000 * (dx - x0),
            prior_object_z=1000 * last[51],
            prior_object_mx=1000 * last[49] - 390,
            prior_pad=int(last[59]),
            prior_support=int(last[61]),
            last_move_residual_um=1e6
            * math.dist(
                prior[9:12],
                [
                    prev[9 + j] + 0.001 * out[key]
                    for j, key in enumerate(("last_dx", "last_dy", "last_dz"))
                ],
            ),
        )
    if "sl_k" in onset:
        data = local(w if onset["sl_k"] == ix else timeline(onset["sl_k"], states))
        out.update(data)
        for name, key in (
            ("off_ms", "edge_off_ms"),
            ("off_vx", "edge_off_vx"),
            ("tap_ms", "edge_impact_ms"),
            ("tap_mx", "edge_impact_mx"),
            ("floor_2s_ms", "edge_floor_ms"),
        ):
            if r.get(key):
                require(abs(data[name] - float(r[key])) < 0.000051, "trajectory " + key)
            else:
                require(data.get(name) is None, "event " + key)
    return {k: round(v, 8) if isinstance(v, float) else v for k, v in out.items()}


def audit(root, path, mib_s=0, prior=None):
    # Offline archive reads only. A restart writes a new file. Each complete
    # row in the saved prefix must rejoin its pinned identity and source seal.
    data = [] if prior is None else [json.loads(x) for x in prior.read_text().splitlines()]
    if data:
        require(len(data) < 848 and len({r["run_id"] for r in data}) == len(data), "partial file")
    with path.open("x") as dst:
        for i, (k, d, r) in enumerate(selection(root)):
            if i < len(data):
                saved = data[i]
                require(
                    all(saved[name] == value for name, value in k.items())
                    and (not k["seal"] or digest(d / "hashes.json") == k["seal"]),
                    "archive prefix",
                )
                print(json.dumps(saved, sort_keys=True, allow_nan=False), file=dst, flush=True)
                continue
            pause_if_busy()
            proof = (
                dict(status="preplant_unknown")
                if not k["seal"]
                else observation(k, read(d, k["seal"], mib_s), r)
            )
            print(json.dumps(k | proof, sort_keys=True, allow_nan=False), file=dst, flush=True)
            print(k["cohort"], k["order"], proof.get("progress", "outside"), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("derived", type=Path)
    p.add_argument("--mib-s", type=float, default=0)
    p.add_argument("--prior", type=Path)
    a = p.parse_args()
    audit(a.root, a.derived, a.mib_s, a.prior)
