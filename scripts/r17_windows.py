"""Read-only per-epoch startup and geometry ledger. No service calls."""

import json
import math
import sys
from pathlib import Path

import numpy as np
from r7_common import lines, read, require, rows, sha
from r14_score import runpath
from r16_baseline import C03, OLD, ROOT
from r16_path import bound, inspect, world
from r17_batch import OUT
from wbc_prefix import installed

from rua.evaluation.r2 import table

R16 = Path("../rua-sys0-r16") / ROOT


def batches():
    for k in ("D0", "X1", "X2", "Q-D", "Q-A"):
        yield C03 / k
    for r in read(R16 / "baseline.json")["groups"]:
        yield OLD / r["group"] / r["slot"]
    yield OUT / "G1"
    yield OUT / "G2"


def history(folder, planner, bag):
    p = runpath(folder)
    spec = read(p / "manifest.json")
    ev = lines(p / "ros.jsonl")
    sim = np.fromfile(p / "sim.bin", dtype="<f8").reshape(-1, 32)
    monotonic = sim[:, 0]
    grant = read(folder / "admission.json")
    epoch = lines(p / "startup.jsonl")[0]["source"]
    scope = "R17.1" if folder.parent == OUT else "archive"

    def first(key, cond=lambda x: True):
        return next((t, v) for t, k, v in ev if k == key and cond(v))

    def event(k, t, status="VERIFIED", domain=None, **info):
        record = dict(
            run_id=p.name,
            slot=folder.name,
            scope=scope,
            boot_epoch=epoch,
            request_id=None,
            mode_epoch=grant["run_id"] + ":WBC1",
            event=k,
            mono_s=t,
            status=status,
            controller_s=domain,
            **info,
        )
        if t:
            i = monotonic.searchsorted(t)
            if 0 < i < len(sim):
                record.update(
                    sim_s_bracket=sim[i - 1 : i + 1, 1].tolist(),
                    step_bracket=np.rint(sim[i - 1 : i + 1, 1] / spec["timestep"])
                    .astype(int)
                    .tolist(),
                    wall_bracket_s=monotonic[i - 1 : i + 1].tolist(),
                    bracket_ms=(monotonic[i] - monotonic[i - 1]) * 1e3,
                )
        bag.append(record)

    mode, _ = first("mode", lambda v: v == "WBC")
    start, ee = first("ee", lambda v: v[2])
    obs, x = first("obs", lambda v: v[0] == ee[0])
    solver, ref = first("policy_window")
    b, _ = first("phase", lambda v: v == "B_hold")
    check, data = first("precheck")
    last = first("key", lambda v: v == "2")[0]
    ack = next(t for t, k, v in ev if t > last and k == "mode" and v == "HOLD")
    targets = [v for t, k, v in ev if k == "target_window" and t <= check]
    br = table(p, "bridge")
    first_bridge = next(
        (
            r
            for r in br
            if r[1] > mode and r[74] == ee[0] and r[83] == 1 and list(r[76:83]) == ee[1]
        ),
        None,
    )
    wbc = (p / "wbc.log").read_text(errors="replace")
    attributed = (
        sum(k == "mode" and v == "WBC" for t, k, v in ev) == 1
        and ref == [[ee[0]], [ee[1]]]
        and ee[0] > 0
        and start >= mode
        and solver > mode
        and sum(k == "ee" and v[0] == ee[0] for t, k, v in ev) == 1
        and all(ee[0] not in a[0] for a in targets)
        and wbc.count("MPC is reset") == 1
        and first_bridge is not None
    )
    event("mode", mode)
    event("enabled", start, domain=ee[0], pose=ee[1])
    event("same_stamp_obs", obs, domain=x[0], state=x[1])
    event("service_response", None, "UNKNOWN")
    event(
        "first_policy",
        solver,
        "VERIFIED" if attributed else "UNKNOWN",
        ref[0][0],
        window=ref,
        proof="downstream only",
    )
    if first_bridge is not None:
        event(
            "first_bridge_with_target",
            first_bridge[1],
            domain=first_bridge[4],
            selected_id="UNKNOWN",
        )
    values = [
        (t, v, 1000 * math.dist(v[1][:3], ee[1][:3]))
        for t, k, v in ev
        if k == "ee" and v[2] and start <= t <= check
    ]
    j = next(i for i, item in enumerate(values) if item[2] > 10)
    require(j > 0, "no in-band sample")
    (inside, vin, di), (outside, vout, do) = values[j - 1 : j + 1]
    event("last_in", inside, domain=vin[0], mm=di)
    event("first_out", outside, domain=vout[0], mm=do)
    event("B", b)
    event("precheck_log", check, domain=data["controller"])
    for name in ("early_owner", "ready", "mrt_selected_id", "stop_clearance"):
        event(name, None, "UNKNOWN")
    for name in (
        "external_commit",
        "bind",
        "first_publish",
        "external_install",
        "external_apply",
        "active_cancel",
    ):
        event(name, None, "NOT_RUN")
    event("routine_or_protective_stop", last)
    event("HOLD", ack)
    m = data["actual"]
    r = data["reference_window"][1][-1][:7]
    d = np.subtract(r[:3], m[:3]) * 1e3
    doc = world(r, m)
    windows = bound(planner, doc, m, data["controller"])
    details = inspect(r, m, doc, windows)
    path = np.array([v["position"] for v in doc["ee"]["waypoints"]])
    speed = np.diff(path, axis=0) / 0.05
    acc = np.diff(speed, axis=0) / 0.05
    require("ENDPOINT" in details["reject"] and "WINDOW" in details["reject"], p.name)
    event(
        "shadow_reject",
        check,
        "FAILED",
        data["controller"],
        endpoint=r,
        M=m,
        D=doc["ee"]["waypoints"][-1],
        first_bound=windows[0][1][0],
        effective=ref,
        actual_sent=None,
        preview=details,
    )
    g = dict(
        slot=folder.name,
        scope=scope,
        run_id=p.name,
        dx_mm=d[0],
        dy_mm=d[1],
        dz_mm=d[2],
        start_mm=np.linalg.norm(d),
        end_mm=np.linalg.norm(d + [0, 0, 10]),
        inequality_mm2=d @ d + 20 * d[2],
        speed_sample_max_mps=np.linalg.norm(speed, axis=1).max(),
        acc_sample_max_mps2=np.linalg.norm(acc, axis=1).max(),
        bound_samples=details["points"],
        first_jump_mm=details["first_jump_m"] * 1e3,
        full_mm=details["max_m"] * 1e3,
        attitude_rad=details["max_window_rad"],
        authority="UNKNOWN",
        clearance="UNKNOWN",
        physical="NOT_RUN",
        reject=details["reject"],
    )

    def dt(s):
        return 1000 * (s - start)

    inp = dict(
        run_id=p.name,
        reset_seen_ms=dt(solver) if attributed else "NA",
        ee_seen_ms=0,
        obs_seen_ms=dt(obs),
        owner_seen_ms="NA",
        checks_done_ms="NA",
        last_in_ms=dt(inside),
        first_out_ms=dt(outside),
        clock_bound_ms="NA",
        lag_lo_ms="NA",
        lag_hi_ms="NA",
        dx_mm=d[0],
        dy_mm=d[1],
        dz_mm=d[2],
    )
    summary = dict(
        slot=folder.name,
        scope=scope,
        reset="INDIRECT" if attributed else "RESET_UNATTRIBUTED",
        **inp,
        topic_windows=len(targets),
        last_mm=di,
        out_mm=do,
        gap_ms=(outside - inside) * 1e3,
        controller_step_ms=(vout[0] - vin[0]) * 1e3,
        controller_out_ms=(vout[0] - ee[0]) * 1e3,
        B_start_ms=dt(b),
        precheck_ms=dt(check),
        precheck_after_out_ms=(check - outside) * 1e3,
        first_bridge_ms=dt(first_bridge[1]) if first_bridge is not None else "UNKNOWN",
        evidence=sha(p / "ros.jsonl"),
    )
    return summary, inp, g


def main(dest):
    dest.mkdir()
    data = []
    cases = []
    geometry = []
    bag = []
    planner = installed(read(runpath(OUT / "G1") / "manifest.json"))
    for f in batches():
        summary, row, g = history(f, planner, bag)
        data.append(summary)
        cases.append(row)
        geometry.append(g)
    rows(dest / "window_inputs.csv", cases)
    rows(dest / "startup_windows.csv", data)
    rows(dest / "geometry.csv", geometry)
    with (dest / "native_events.jsonl").open("x") as h:
        for v in sorted(bag, key=lambda r: (r["run_id"], r["mono_s"] or float("inf"))):
            h.write(json.dumps(v, allow_nan=False) + "\n")
    for r in data:
        print(
            r["slot"],
            r["reset"],
            *[
                round(r[k], 2) if r[k] != "NA" else r[k]
                for k in ("reset_seen_ms", "last_in_ms", "first_out_ms", "precheck_after_out_ms")
            ],
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
