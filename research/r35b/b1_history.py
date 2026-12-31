"""Read sealed G2 inputs and emit portable B1 projections. No plant or policy imports.

From the repository root run
python3 -I -B research/r35b/b1_history.py RAW_ROOT NEW_DIRECTORY
All binary field offsets refer to the frozen testbed34, 500 Hz, phase 0 only.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

G2 = "3e1ef948f1b02eaeb658642f348551ee163fccc4"
G2_MANIFEST = "efc9922e1dbf5ea1d1adb4194be94be256ddc4f259309ceeac25d62221b09e95"
GOAL = (0.425, 0.9)
FOLDER = Path("reports/r35b")
STATE = struct.Struct("<64d")
FEED = struct.Struct("<52dQ")
CMD = struct.Struct("<12d")
DRIVE = struct.Struct("<24d")
OPS = ("", "submit", "cancel", "grip", "release", "walk")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def file_hash(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read_csv(path):
    with path.open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


def save(path, data):
    with path.open("x", encoding="utf8", newline="") as stream:
        w = csv.DictWriter(stream, list(data[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(data)


def check_archive(p, spec, g2, row):
    src = p / "hashes.json"
    check(file_hash(src) == row["seal_sha256"], p.name + " seal")
    hashes = json.loads(src.read_bytes())
    check(
        hashes == {k: v for k, v in row.items() if k not in ("seal_sha256", "run_id") and v},
        p.name + " inventory",
    )
    for name, digest in hashes.items():
        check(Path(name).name == name and file_hash(p / name) == digest, p.name + " sealed " + name)
    inputs = json.loads((p / "inputs.json").read_bytes())
    check(
        all(inputs[k] == v for k, v in spec.items())
        and not inputs["dirty"]
        and inputs["sha"] == g2["execution_sha"][p.name]
        and inputs["assets"] == g2["physics_assets"]
        and inputs["judge"] == g2["sha256"]["research/r35b/judge.py"]
        and inputs["protocol"] == g2["sha256"]["research/r35b/PROTOCOL.md"],
        p.name + " assignment",
    )
    return hashes


def frame(name, which, r):
    return dict(
        run_id=name,
        window=which,
        step=int(r[0]),
        pads=int(r[59]),
        support=int(r[61]),
        x=r[49],
        y=r[50],
        z=r[51],
        vx=r[56],
        vy=r[57],
        vz=r[58],
    )


def stable(window):
    if len(window) != 100:
        return None
    return int(
        all(
            int(r[61]) & 4
            and r[59] == 0
            and math.dist(r[49:51], GOAL) <= 0.015
            and math.hypot(*r[56:59]) < 0.015
            for r in window
        )
    )


def inspect_states(p):
    markers = read_csv(p / "markers.csv")
    (origin,) = [int(e["step"]) for e in markers if e["event"] == "origin"]
    check(
        origin == 5750
        and markers[-1]["step"] == "END"
        and markers[-1]["event"] == "simulation_end",
        p.name + " termination",
    )
    flags = [int(e["step"]) for e in markers if "SAFETY_STOP" in e["event"]]
    s = list(STATE.iter_unpack((p / "states.bin").read_bytes()))
    for k, r in enumerate(s):
        check(
            r[0] == k and abs(r[1] - k * 0.002) < 1e-8 and all(map(math.isfinite, r)),
            p.name + " state clock",
        )
        if k >= origin and (
            r[5]
            or r[6]
            or (r[4] != 15 and not int(r[7]) & 8)
            or not 0.16 < r[10] < 0.5
            or r[62] > 28
            or r[63] > 100
        ):
            flags.append(k)
    feed = list(FEED.iter_unpack((p / "feed.bin").read_bytes()))
    flags.extend(origin + 5 * int(r[0]) for r in feed if r[29])
    check(
        all(r[0] == i and abs(r[1] - (origin + 5 * i) * 0.002) < 1e-8 for i, r in enumerate(feed)),
        p.name + " feed gap",
    )
    lifted = next(r for r in s[origin:] if r[59] == 3 and r[61] == 0 and r[51] >= 0.580)
    ticks = list(DRIVE.iter_unpack((p / "ticks.bin").read_bytes()))
    check(
        all(t[0] == i * 5 // 2 and t[1] == i for i, t in enumerate(ticks)), p.name + " drive clock"
    )

    # Exclude only published wall fields. Retain order and signed zeros in all doubles.
    def canonical(fmt, rows, i):
        return hashlib.sha256(
            b"".join(fmt.pack(*x[:i], 0.0, *x[i + 1 :]) for x in rows)
        ).hexdigest()

    signatures = dict(
        physical_sha256=hashlib.sha256(
            b"".join(STATE.pack(*r)[:504] for r in s[origin:])
        ).hexdigest(),
        drive_normal=canonical(DRIVE, [t for t in ticks if t[0] >= origin], 3),
        feed_normal=canonical(struct.Struct("<52d"), [r[:52] for r in feed], 3),
    )
    return s, origin, feed, ticks, lifted, min(flags, default=None), signatures


def first_use(s, ticks, rx, packet, following):
    """First control evidence, kept separate from direct proof of physical effect."""
    op = int(packet[0])
    k = int(rx["step"])
    drive = 2 * (k // 5)
    t = ticks[drive]
    check(k == t[0] and int(rx["epoch"]) == packet[2] + int(op in (2, 4)), "receipt clock or epoch")
    if rx["event"] == "busy":
        check(op == 1, "non-arm busy")
        return None, None
    check(rx["event"] == OPS[op], "wrong primitive")
    if op == 5:
        # dog.infer follows dog.apply. cmd_v* is updated before handling the
        # next decision packet. Even a cancellation on this step follows sampling.
        bound = next(
            (int(e["step"]) for e in following if e["event"] in ("walk", "cancel", "release")),
            len(s),
        )
        j = next(j for j in range(drive + 1, len(ticks)) if ticks[j][4] > ticks[j - 1][4])
        first = int(ticks[j][0])
        check(
            first <= bound and first < k + packet[6] * 500 and int(s[first][7]) & 8,
            "walk never active",
        )
        return first, int(ticks[j + 1][0])
    if op in (1, 2):
        check(
            t[5] == s[k][1] == t[7]
            and t[6] == (51 if op == 1 else 1)
            and abs(t[8] - t[7] - packet[6]) < 1e-8
            and t[2] == s[k][3],
            "arm target unavailable",
        )
    if op == 4:
        check(s[k][2] == 3 and t[3] == 0, "release without HOLD")
    if op == 3:
        check(not int(s[k][7]) & 4, "grip masked by slip")
    return k, k


def command_clocks(p, data, s, origin, feed, ticks, hashes):
    proposals = []
    phases = []
    for dec, packet in zip(
        read_csv(p / "decisions.csv"), CMD.iter_unpack((p / "policy.bin").read_bytes()), strict=True
    ):
        tick = int(dec["tick"])
        check(int(dec["arrival_ns"]) == feed[tick][52] and packet[8] == 0, "decision origin")
        phases.append((tick, dec["phase"]))
        if packet[0]:
            proposals.append((dec, packet))
    plant = read_csv(p / "events.csv")
    sent = data["sent"]
    ledger = data["ledger"]
    check(
        [x["request"] for x in ledger] == list(map(int, sent)) and not data["extra"],
        p.name + " missing write",
    )
    rpc = {r["cid"]: r for r in data["xr"].get("requests", []) if r["sent"]}
    details = []
    for i, ((dec, pkt), receipt, event, app) in enumerate(
        zip(proposals, ledger, plant, data["score"]["applications"], strict=True)
    ):
        cid = int(pkt[1])
        tick = int(dec["tick"])
        send = sent[str(cid)]
        stamp = int(event["mono_ns"])
        digest = hashlib.sha256(CMD.pack(*pkt)).hexdigest()
        check(
            receipt.get("session", p.name) == p.name
            and receipt["tick"] == tick
            and receipt["state"] == "sent"
            and cid == receipt["request"] == int(event["id"]) == app["id"]
            and receipt["epoch"] == pkt[2]
            and receipt["digest"] == hashlib.sha256(json.dumps(list(pkt)).encode()).hexdigest(),
            p.name + " receipt identity",
        )
        if data["xr"]:
            req = rpc[cid]
            check(
                req["payload_sha256"] == digest
                and req["owner"] == receipt["owner"]
                and req["correlated"]
                and req["terminal"] == "succeeded"
                and not req["err_code"],
                p.name + " XR",
            )
        op = int(pkt[0])
        keys = ("dx", "dy", "dz", "dur") if op in (1, 5) else ("grip",) if op == 3 else ()
        start = 7 if op == 3 else 3
        check(
            all(
                math.isclose(pkt[start + j], float(event[key]), rel_tol=1e-11, abs_tol=1e-11)
                for j, key in enumerate(keys)
            ),
            p.name + " observable packet",
        )
        use, possible = first_use(s, ticks, event, pkt, plant[i + 1 :])
        check(
            (use is not None) == receipt["received"]
            and use == app["apply_step"]
            and app["mono_ns"] == stamp
            and app["step"] == int(event["step"]),
            p.name + " first application",
        )
        details.append(
            dict(
                run_id=p.name,
                request_id=cid,
                packet_sha256=digest,
                proposal_step=origin + 5 * tick,
                latest_step=origin + 5 * send["latest_tick"],
                send_ns=send["send_ns"],
                send_end_ns=send["end_ns"],
                plant_ns=stamp,
                plant_step=int(event["step"]),
                result=event["event"],
                plant_epoch=int(event["epoch"]),
                first_active_step=use,
                first_possible_drive_step=possible,
                level=app["level"],
            )
        )
    return (
        details,
        phases,
        dict(
            policy_sha256=hashes["policy.bin"],
            phases_sha256=hashlib.sha256(json.dumps(phases).encode()).hexdigest(),
            actions_sha256=hashlib.sha256(
                json.dumps([{k: v for k, v in e.items() if k != "mono_ns"} for e in plant]).encode()
            ).hexdigest(),
        ),
    )


def extract(root, spec, g2, row):
    name = spec["run_id"]
    p = root / name
    hashes = check_archive(p, spec, g2, row)
    s, origin, feed, ticks, lift, unsafe, signatures = inspect_states(p)
    data = json.loads((p / "result.json").read_bytes())
    check(data["run_id"] == name and data["started"] and not data["errors"], name + " run identity")
    clocks, phases, other = command_clocks(p, data, s, origin, feed, ticks, hashes)
    claim = data["agent"]["done_tick"] if data["agent"]["claimed_success"] else None
    done = next((n for n, phase in phases if phase == "DONE"), None)
    check(claim == done, name + " first DONE")
    frames = [frame(name, "lift", lift)]
    deadline = origin + 21000
    trusted = None
    if claim is not None:
        end = origin + 5 * claim
        pre = s[end - 100 : end]
        frames.extend(frame(name, "claim", r) for r in pre)
        trusted = stable(pre)
        if trusted is not None:
            trusted = int(
                trusted
                and 0 <= claim <= 4200
                and lift[0] < end - 100
                and (unsafe is None or unsafe >= end)
            )
    tail = s[deadline - 100 : deadline]
    frames.extend(frame(name, "tail", r) for r in tail)
    at42 = stable(tail)
    if at42 is not None:
        at42 = int(at42 and lift[0] < deadline - 100 and unsafe is None and data["exit_code"] == 0)
    complete = all(c["first_active_step"] is not None for c in clocks)
    check(complete == data["receipts_ok"] == data["payload_ok"], name + " positive receipts")
    full = (
        None
        if claim is None
        else int(bool(trusted and at42 and complete and data["score"]["control_ok"]))
    )
    return (
        dict(
            run_id=name,
            original_claim=int(claim is not None),
            claim_tick=claim,
            claim_trusted=trusted,
            at42=at42,
            transparent_receipts=int(complete),
            full_acceptance=full,
            accounted_receipts=1,
            origin_step=origin,
            first_lift_step=int(lift[0]),
            first_unsafe_step=unsafe,
            post_frames=len(s) - origin,
            exit_code=data["exit_code"],
            seal_sha256=row["seal_sha256"],
            **signatures,
            **other,
        ),
        frames,
        clocks,
    )


def project(root):
    check(file_hash(FOLDER / "manifest.json") == G2_MANIFEST, "G2 manifest")
    g2 = json.loads((FOLDER / "manifest.json").read_bytes())
    matrix = Path("research/r35b/matrix.json")
    check(
        file_hash(matrix) == g2["sha256"][str(matrix)]
        and file_hash(FOLDER / "evidence.csv") == g2["summaries"]["evidence.csv"],
        "G2 inputs",
    )
    cells = json.loads(matrix.read_bytes())
    rows = []
    frames = []
    clocks = []
    for spec, row in zip(cells, read_csv(FOLDER / "evidence.csv"), strict=True):
        check(spec["run_id"] == row["run_id"], "assignment order")
        score, subset, commands = extract(root, spec, g2, row)
        rows.append(score)
        frames.extend(subset)
        clocks.extend(commands)
    return {"scores.csv": rows, "frames.csv": frames, "clocks.csv": clocks}


def main(root, out):
    check(
        not out.exists() and not out.resolve().is_relative_to(root.resolve()),
        "new separate destination required",
    )
    tables = project(root)
    out.mkdir(parents=True)
    for name, rows in tables.items():
        save(out / name, rows)
    manifest = {
        "g2": G2,
        "g2_manifest": G2_MANIFEST,
        "world_xy_m": GOAL,
        "files": {n: file_hash(out / n) for n in tables},
    }
    with (out / "manifest.json").open("x", encoding="utf8") as f:
        f.write(json.dumps(manifest, indent=2) + "\n")
    print({name: len(rows) for name, rows in tables.items()})


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
