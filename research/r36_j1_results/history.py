"""Falsification check on entire earlier archives, separate from the J1 pilot.

No sampling, simulator, SDK, scores or task labels. Input hashes are published.
Count a release when the actual aperture command moves from <20 to >=35 mm
with the object's y>450 mm. Observe the first accepted arm spline following
that release, censored on a new close, cancel, walk or HOLD.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from .audit_io import ROOT, check, digest, encode, read, read_csv, sha, table, write
from .measure import states
from .mechanisms import FEEDBACK, PACKET, packet_payload
from .placement_trace import signal
from .review.geometry import Geometry

SUITES = {
    "confirm34_oracle": 256,
    "confirm34_deployable": 96,
    "confirm34_lstation": 40,
    "xr_paired34": 12,
    "B3": 24,
    "G3": 12,
    "B43": 12,
}


def public_prefix(f):
    frames = list(FEEDBACK.iter_unpack((f / "feed.bin").read_bytes()))
    packets = PACKET.iter_unpack((f / "policy.bin").read_bytes())
    dec = read_csv(f / "decisions.csv")
    guard = read(f / "gate_evidence.json")["checks"]
    active = {}
    for pkt, step in zip(packets, dec, strict=True):
        if pkt[0] != 1:
            continue
        cid = int(pkt[1])
        row = guard[str(cid)]
        t = row["proposal_tick"]
        check(
            t == int(step["tick"])
            and pkt[2] == row["epoch"]
            and pkt[1] == row["cid"]
            and row["packet_sha256"] == sha(PACKET.pack(*pkt)),
            "prior packet",
        )
        active[cid] = dict(
            cid=cid,
            epoch=int(pkt[2]),
            phase=step["phase"],
            state=row["state"],
            check=row["latest_tick"],
            propose=t,
            payload=packet_payload(pkt),
        )
    return active, frames


def recount(f, group, geo):
    prior35 = group in ("B3", "G3", "B43")
    names = ["states.bin", "ticks.bin", "targets.csv", "events.csv"]
    reference = group == "G3" and read(f / "inputs.json")["transport"] == "reference"
    tracked = prior35 and not reference
    if prior35:
        names += ["inputs.json"]
    if tracked:
        names += ["policy.bin", "feed.bin", "decisions.csv", "gate_evidence.json"]
    identity = {n: digest(f / n) for n in names}
    if prior35:
        saved = read(f / "hashes.json")
        check(all(saved[n] == h for n, h in identity.items()), "R35 original hash mismatch")
    if tracked:
        active, frames = public_prefix(f)
    raw = states(f)
    ticks = np.fromfile(f / "ticks.bin", dtype="<f8").reshape(-1, 24)
    curve = np.loadtxt(f / "targets.csv", delimiter=",", skiprows=1, ndmin=2)
    ev = read_csv(f / "events.csv")
    stops = [e for e in ev if e["event"].startswith("safety_stop")]
    check(len(stops) <= 1, "multiple terminations")
    alert = stops[0]["event"] if stops else None
    stop = int(stops[0]["step"]) if stops else None
    summary = dict(
        suite=group,
        trial=f.name,
        input_sha256=sha(encode(identity)),
        gate_archive=tracked,
        safety=alert,
        alarm_step=stop,
        opens_b=0,
        first_splines=0,
        up=0,
        up_ends_lower=0,
        **{k.split(".")[0] + "_sha256": h for k, h in identity.items()},
    )
    offset = 1
    opening = closing = None
    aperture = 0.044
    details = []
    for j, e in enumerate(ev):
        k = int(e["step"])
        op = e["event"]
        if op == "grip":
            after = float(e["grip"])
            if after < 0.020:
                closing = int(e["tick"])
                opening = None
            elif after >= 0.035 and aperture < 0.020 and raw[k, 50] > 0.45:
                opening = k
                summary["opens_b"] += 1
            aperture = after
        elif op in ("walk", "cancel", "release"):
            opening = None
            offset += op == "cancel"
        elif op == "submit":
            trajectory = curve[offset : offset + 51]
            offset += 51
            if opening is None:
                continue
            start = raw[k, 17]
            ix = int(np.searchsorted(ticks[:, 0], k))
            check(
                len(trajectory) == 51
                and ticks[ix, 0] == k
                and ticks[ix, 6] == 51
                and ticks[ix, 5] == trajectory[0, 0] == raw[k, 1]
                and ticks[ix, 11] == trajectory[-1, 3],
                "cross-era target",
            )
            anchor = trajectory[0, 3]
            end = trajectory[-1, 3]
            dz = end - anchor
            check(abs(dz - float(e["dz"])) < 1e-10, "payload vs knot")
            up = bool(dz > 0)
            reversed_z = bool(up and end < start)
            n = min(77, len(raw) - 1 - k)
            next_k = next(
                (
                    int(y["step"])
                    for y in ev[j + 1 :]
                    if y["event"] in ("submit", "cancel", "walk", "grip", "release")
                ),
                len(raw),
            )
            gaps = [geo.wrist(z[15:18], z[18:27].reshape(3, 3))[0] for z in raw[k:next_k]]
            low = int(np.argmin(gaps))
            line = dict(
                open_max_z_margin_mm=float(anchor + 0.140 - raw[opening, 17]) * 1000,
                prior_anchor_match=bool(abs(anchor - ticks[ix - 1, 11]) < 1e-10),
                wrist_at_drive_mm=float(gaps[0]),
                wrist_min_before_next_mm=float(gaps[low]),
                wrist_min_after_ms=2 * low,
                suite=group,
                trial=f.name,
                release_b_step=opening,
                drive_step=k,
                cid=int(e["id"]),
                anchor_mm=float(anchor) * 1000,
                dz_mm=float(dz) * 1000,
                start_z_mm=float(start) * 1000,
                end_z_mm=float(end) * 1000,
                margin_mm=float(end - start) * 1000,
                up=up,
                up_ends_lower=reversed_z,
                observed_ms=n * 2,
                min_z_before_next_mm=float(raw[k:next_k, 17].min()) * 1000,
                x_mm=1000 * float(raw[k, 15]),
                y_mm=1000 * float(raw[k, 16]),
                rx_to_next_or_eof_ms=2 * (next_k - k),
                drop_before_next_mm=1000 * float(raw[k:next_k, 17].min() - start),
                dz_observed_mm=1000 * float(raw[k + n, 17] - start),
                safety=alert,
                table_alarm_before_next=bool(
                    alert == "safety_stop:table_collision" and k < stop <= next_k
                ),
            )
            summary["first_splines"] += 1
            summary["up"] += int(up)
            summary["up_ends_lower"] += int(reversed_z)
            if tracked:
                cur = active[line["cid"]]
                previous = [
                    c
                    for c in active.values()
                    if closing <= c["propose"] < cur["propose"] and c["phase"] == "DESCEND_PLACE"
                ]
                check(
                    cur["phase"] == "RETRACT" and abs(cur["payload"][2] - dz) < 1e-10 and previous,
                    "old state machine",
                )
                line.update(signal(previous, cur, frames[: cur["check"] + 1]))
            details.append(line)
            opening = None
    check(offset == len(curve), "earlier target knot count")
    return summary, details


def main(r34, b3, g3, b43, out, base=ROOT):
    roots = {
        **{k: r34 / k for k in list(SUITES)[:3]},
        "xr_paired34": r34 / "xr_paired34/runs",
        "B3": b3,
        "G3": g3,
        "B43": b43,
    }
    check(
        not out.exists() and not any(out.is_relative_to(d) for d in (r34, b3, g3, b43)),
        "use a fresh external directory",
    )
    audit = []
    episodes = []
    summary = {}
    for group, expected in SUITES.items():
        sources = sorted(z.parent for z in roots[group].glob("*/states.bin"))
        check(len(sources) == expected, f"{group} incomplete")
        scene = "scene_l_station.xml" if group == "confirm34_lstation" else "scene_two_station.xml"
        geo = Geometry(base / "research/r34/scenes" / scene)
        rows = []
        splines = []
        for f in sources:
            try:
                item, details = recount(f, group, geo)
            except Exception as exc:
                raise ValueError(f"input {group}/{f.name}") from exc
            rows.append(item)
            splines.extend(details)
        summary[group] = dict(
            trials=len(rows),
            table_alarms=sum(q["safety"] == "safety_stop:table_collision" for q in rows),
            opened_b=sum(q["opens_b"] for q in rows),
            first_splines=len(splines),
            up=sum(q["up"] for q in splines),
            lower=sum(q["up_ends_lower"] for q in splines),
            alarm_on_lower=sum(
                q["up_ends_lower"] and q["table_alarm_before_next"] for q in splines
            ),
            alarm_after_first_spline=sum(q["table_alarm_before_next"] for q in splines),
            with_proxy=sum(q.get("proxy_margin_mm") is not None for q in splines),
            proxy_disagreements=sum(
                (q["proxy_margin_mm"] < 0) != q["up_ends_lower"]
                for q in splines
                if q.get("proxy_margin_mm") is not None and q["up"]
            ),
            smallest_margin_mm=min((q["margin_mm"] for q in splines if q["up"]), default=None),
        )
        print(group, summary[group], flush=True)
        audit.extend(rows)
        episodes.extend(splines)
    out.mkdir(parents=True)
    table(out / "history_sources.csv", audit)
    table(out / "history_retraction.csv", episodes)
    write(out / "history_summary.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ["r34", "b3", "g3", "b43", "out"]:
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--base", type=Path, default=ROOT)
    main(**{k: v.resolve() for k, v in vars(parser.parse_args()).items()})
