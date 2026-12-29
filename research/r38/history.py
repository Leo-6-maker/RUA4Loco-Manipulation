"""Read-only original-prefix checks. Nothing in this module is used by a policy."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from research.r35b import b13_evidence
from research.r36b.vision import VisionStream
from research.r37 import choice
from research.r37.design import CAMPAIGN, OUT
from research.r37.records import REPORT, check, csvfile, data, rows, sha


def original(name):
    stage = name[0]
    order = int(name[1:])
    item = next(
        x for x in rows(REPORT / "ledger.csv") if x["stage"] == stage and int(x["order"]) == order
    )
    root = OUT / (CAMPAIGN + "-" + stage)
    folder = root / item["run_id"]
    seal = root / f"checked-{order:03d}.json"
    check(item["checked_sha"] == sha(seal), "original seal")
    files = data(seal)["files"]
    for f in (
        "inputs.json",
        "record.json",
        "feed.bin",
        "states.bin",
        "targets.csv",
        "ticks.bin",
        "events.csv",
        "causal.json",
        "physical.json",
    ):
        check(sha(folder / f) == files[f], f"changed original {f}")
    return (
        folder,
        data(folder / "inputs.json")["cell"],
        data(folder / "record.json"),
        data(folder / "causal.json"),
    )


def samples(folder, cell, rec, until):
    s = b13_evidence.restore(folder, rec)
    camera = VisionStream(cell["vision_seed"])
    frames = []
    for (raw, a), v, b in zip(s.rows, s.visibility_ns, rec["vision"], strict=True):
        f = camera.push(raw, a, v)
        check(f.audit() == b, "unmatched observation")
        frames.append(f)
        if f.tick == until:
            break
    check(frames[-1].tick == until, "missing tick")
    return frames


def refusal(name):
    folder, c, rec, ca = original(name)
    t = rec["policy"]["done_tick"]
    goal = rec["policy"]["goal_xy"]
    f = samples(folder, c, rec, t)
    r = f[-1].row
    u = next(x for x in reversed(f[:-1]) if x.source_tick != f[-1].source_tick)
    dx, dy = r[30] - r[15], r[31] - r[16]
    sn, cs = math.sin(r[42]), math.cos(r[42])
    xb, yb = cs * dx + sn * dy, -sn * dx + cs * dy
    need = 15.5 if abs(yb) > 0.165 or not 0.360 <= xb <= 0.460 else 10.8
    sec = (4200 - t) / 100
    seen = math.dist(r[30:32], goal) * 1000
    prior = math.dist(u.row[30:32], goal) * 1000
    meta = rec["policy"]["decisions"][-1]
    check(
        meta["point"] == "refusal"
        and meta["t_need"] == need
        and sec < need
        and round(seen, 2) == meta["xy_err_mm"]
        and ca["commands"][-1]["event"] == "release",
        "different D3",
    )
    states = np.memmap(folder / "states.bin", dtype="<f8", mode="r").reshape(-1, 64)
    k = c["origin_step"] + t * 5
    truth = states[k]
    actual = math.dist(truth[49:51], goal) * 1000
    eligible = sec >= (13.0 if need == 15.5 else 9.5)
    return dict(
        name=name,
        arm=c["arm"],
        template=c["template"],
        tick=t,
        remaining_s=sec,
        need_s=need,
        in_band=eligible,
        prior_source=u.source_tick,
        source=f[-1].source_tick,
        fresh=f[-1].source_tick == t - 3,
        prev_mm=prior,
        vision_mm=seen,
        true_mm=actual,
        true_outside=actual > 15,
        end_mm=math.dist(states[-1, 49:51], goal) * 1000,
        dx_mm=1000 * xb,
        dy_mm=1000 * yb,
        attempts=rec["policy"]["recovery_attempts"],
        b=bool(int(truth[61]) & 4),
        pads=int(truth[59]),
        speed_mm_s=math.hypot(*truth[56:59]) * 1000,
        raw=sha(folder / "record.json"),
    )


def wait(name, t):
    folder, c, rec, ca = original(name)
    f = samples(folder, c, rec, t)
    by = {a["tick"]: a for a in rec["choices"]}
    a, b = by[t - 1], by[t]
    for v in (a, b):
        check(
            choice.select(
                c["rule"],
                choice.Now(**v["now"]),
                choice.Estimate(**v["estimate"]),
                v["iters"],
                v["ready"],
            )
            == v["action"],
            "counterexample",
        )
    p = {p["tick"]: p for p in rec["proposals"]}
    cmd = next(v for v in ca["commands"] if v["cid"] == p[t]["proposal"]["cid"])
    check(
        a["action"] == "WAIT"
        and b["action"] == "KEEP"
        and b["candidate"][5] < 0
        and p[t - 1]["state"] == "idle"
        and p[t]["state"] == "sent"
        and f[-1].source_tick == f[-2].source_tick
        and cmd["first_drive_step"] is not None,
        "unconfirmed descent",
    )
    return dict(
        name=name,
        wait=t - 1,
        keep=t,
        source=b["source"],
        dz_mm=b["candidate"][5] * 1000,
        rx=cmd["rx_tick"],
        drive_step=cmd["first_drive_step"],
        at42=data(folder / "physical.json")["at42"],
        raw=sha(folder / "record.json"),
    )


def alarm():
    folder, c, rec, ca = original("V17")
    targets = (folder / "targets.csv").read_text().splitlines()
    z = float(targets[-1].split(",")[3]) * 1000
    states = np.memmap(folder / "states.bin", dtype="<f8", mode="r").reshape(-1, 64)
    a, g = ca["commands"][-2:]
    e = rows(folder / "events.csv")[-1]
    check(
        a["cid"] == 1009
        and g["cid"] == 1010
        and g["event"] == "grip"
        and rec["terminal"]["active_id"] == 1009
        and int(e["step"]) == len(states)
        and e["event"] == "safety_stop:table_collision",
        "grip chain",
    )
    for x, expect in zip((a, g), ((558, 559, 560), (606, 607, 608)), strict=True):
        check(
            tuple(x["targets"][k]["tick"] for k in ("propose", "write", "receive")) == expect,
            "wrong timing",
        )
    check(round(z, 3) == 404.731, "target")
    return dict(
        name="V17",
        arm_drive=a["first_drive_step"],
        grip_proxy=g["proxy_step"],
        z_target_mm=z,
        z_tcp_last_mm=1000 * states[-1, 17],
        last_step=len(states) - 1,
        alarm_step=int(e["step"]),
        alarm_tick=int(e["tick"]),
        raw=sha(folder / "record.json"),
    )


def main(out):
    out = Path(out)
    out.mkdir(exist_ok=False)
    hist = [
        refusal(f"{r['stage']}{int(r['order']):02}")
        for r in rows(REPORT / "ledger.csv")
        if r["abort_reason"] == "unrecoverable_time_infeasible_b"
    ]
    check(len(hist) == 15, "historical population")
    csvfile(out / "refusals.csv", hist)
    csvfile(out / "counterexamples.csv", [wait("D14", 3619), wait("D25", 2114), alarm()])


if __name__ == "__main__":
    import sys

    main(sys.argv[1])
