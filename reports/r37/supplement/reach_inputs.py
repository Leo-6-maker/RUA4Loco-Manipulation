"""S4. Reconstruct selected, published measurements without loading a policy."""

import argparse
import hashlib
import math
import struct
from pathlib import Path

from research.r36b.vision import VisionStream
from research.r37.records import canonical, check, csvfile, digest, rows

from .sensing import target
from .sources import observed, output


def packets(p, c, r):
    stream = VisionStream(c["vision_seed"])
    view = {}
    root = hashlib.sha256()
    for raw, obs in zip(
        struct.iter_unpack("<52dQ", (p / "feed.bin").read_bytes()), r["vision"], strict=True
    ):
        f = stream.push(raw[:-1], raw[-1], obs["visible_ns"])
        check(f.audit() == obs, "publication mismatch")
        root.update(canonical(obs))
        if f.protected:
            continue
        view[f.tick] = (f, root.hexdigest())
    selected = {}
    commits = {}
    boundary = hashlib.sha256()
    for choice, packet, dec in zip(
        r["proposals"],
        struct.iter_unpack("<12d", (p / "policy.bin").read_bytes()),
        rows(p / "decisions.csv"),
        strict=True,
    ):
        t = choice["tick"]
        f = view[t][0]
        check(
            t == int(dec["tick"])
            and choice["packet"] == list(packet)
            and f.visible_ns <= int(dec["decision_ns"])
            and f.source_tick == choice["source_tick"]
            and f.source_visible_ns <= f.visible_ns
            and f.source_tick <= t,
            "decision clock",
        )
        selected[t] = choice
        commits[t] = boundary.hexdigest()
        boundary.update(canonical(choice))
    return view, selected, commits


def extras(tag, p, c, r):
    if not r["choices"]:
        check(tag["name"] == "V-17", "unexpected complete absence of placement")
        return []
    view, selected, prior = packets(p, c, r)
    sent = {int(q["packet"][1]): q for q in selected.values() if q["state"] == "sent"}
    stream = []
    for entry in r["choices"]:
        t = entry["tick"]
        proposal = selected[t]
        f, hash_value = view[t]
        row = f.row
        since, goal = target(tag["template"], t)
        check(
            t < 4200
            and f.source_tick == entry["source"] >= since
            and row[5] == entry["epoch"]
            and proposal["proposal"]["goal_version"] == entry["goal"] == 1 + int(since > 0)
            and list(goal) == proposal["proposal"]["goal_xy"],
            "scope",
        )
        ready = bool(
            row[4] == 2
            and not (row[7] or row[29] or row[38])
            and row[28] == 15
            and row[45] >= 55
            and row[43] < 0.035
            and abs(row[41]) < 0.08
            and 0 <= row[1] - row[2] <= 0.025
        )
        check(ready and entry["ready"] and entry["candidate"][8] == 0, "H1 readiness")
        z = []
        for step in entry["activity"]:
            cid = step["cid"]
            previous = sent[cid]
            write = r["sent"][str(cid)]
            start = previous["tick"]
            check(
                start <= step["sent"] == write["latest_tick"] < t
                and previous["packet"][5] < 0
                and previous["packet"][2] == entry["epoch"]
                and previous["phase"] == "DESCEND_PLACE"
                and previous["proposal"]["goal_version"] == entry["goal"],
                "wrong history",
            )

            def active(h, j=cid, tx=write, epoch=row[5]):
                v = h.row
                return (
                    v is not None
                    and v[6] == j
                    and v[4] == 2
                    and v[5] == epoch
                    and 0 <= v[1] - v[2] <= 0.025
                    and min(v[3], h.arrival_ns) >= tx["send_ns"]
                )

            seen = next((u for u in range(step["sent"] + 1, t + 1) if active(view[u][0])), None)
            check(seen == step["active"], "first observed activity")
            z.append(
                [cid, start, step["sent"], seen, view[start][0].row[10], previous["packet"][5]]
            )
        complete = bool(
            z and len(z) == entry["iters"] and all(v[3] for v in z) and z[-1][0] == row[6]
        )
        fresh = (
            not (f.dropped or f.missing or f.gap)
            and f.source_tick != view[t - 1][0].source_tick
            and f.vision_age_ms <= 30.000001
        )
        check(entry["now"]["usable"] == bool(complete and fresh), "incomplete evidence")
        run = 0
        for u in range(t, t - 6, -1):
            h = view[u][0]
            if (
                h.source_tick != u - 3
                or h.missing
                or h.gap
                or h.dropped
                or h.row[37] != 4
                or math.hypot(*h.row[33:36]) >= 0.025
                or h.row[5] != entry["epoch"]
                or h.source_tick < since
            ):
                break
            run += 1
        check((run == 6) == (entry["now"]["consecutive"] >= 6), "visible streak")
        q = entry["candidate"]
        check(
            (entry["action"] == "KEEP" and q == proposal["packet"])
            or (
                entry["action"] != "KEEP"
                and not any(proposal["packet"])
                and proposal["proposal"]["reason"] == "R37_" + entry["action"]
            ),
            "idle vs send",
        )
        stream.append(
            dict(
                name=tag["name"],
                tick=t,
                placement=entry["placement"],
                epoch=entry["epoch"],
                version=entry["goal"],
                source=f.source_tick,
                age_ms=f.vision_age_ms,
                source_ok=fresh,
                history_ok=complete,
                confirmed_steps=z,
                active=int(row[6]),
                ready=ready,
                tcp=row[8:11],
                xyzw=row[11:15],
                yaw=row[42],
                goal=goal,
                xyz=row[30:33],
                wxyz=row[48:52],
                pad_proxy=int(row[36]),
                surface_proxy=int(row[37]),
                stable6=run == 6,
                native_dz=q[5],
                native_op=int(q[0]),
                native_digest=digest(q),
                stream_sha=hash_value,
                decisions_before_sha=prior[t],
                step_sha=entry["step_hash"],
                choice_sha=digest(entry),
            )
        )
    return stream


def run(dest):
    path = output(dest)
    stream = []
    for tag, p, c, r, _ in observed(("D", "V")):
        stream.extend(extras(tag, p, c, r))
    csvfile(path / "visible.csv", stream)
    print("Placement snapshots", len(stream))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    run(parser.parse_args().new_directory)
