"""Validate sealed samples, event order and timing with no simulator imports at runtime."""

import csv
import sys
from pathlib import Path

import numpy as np
from r7_common import WS, lines, read, require, rows, sha, write
from r10_campaign import index
from r14_score import runpath
from r15_interruption import observation_audit as audit

from rua.evaluation.r2 import table


def review(root):
    records = list(csv.DictReader((root / "trials.csv").open()))
    special = []
    bands = []
    for record in records:
        slot = root / record["slot"]
        if record["attempts"] == "0":
            require(not slot.exists(), "unused slot")
            continue
        require(index(slot) == read(root / (slot.name + ".seal")), "slot")
        a = audit(slot)
        p = runpath(slot)
        events = lines(p / "ros.jsonl")
        modes = [(t, v) for t, k, v in events if k == "mode"]
        first_key = next(t for t, k, v in events if k == "key")
        data = table(p, "sim2")
        before = data[data[:, 1] < first_key]
        first_tick = data[data[:, 3] == 3][0, 1]
        request_rows = before[before[:, 3] == 4]
        callbacks = before[before[:, 3] == 5]
        st = read(p / "buffer.json")
        require(st["rows"] == int(record["frames"]) and not st["overflow"], "buffer")
        special.append(
            dict(
                slot=slot.name,
                first_tick=first_tick,
                first_key=first_key,
                first_mode=modes[0][1],
                first_mode_seen=modes[0][0],
                first_mode_minus_tick_ms=1000 * (modes[0][0] - first_tick),
                full_modes=modes,
                prestart_requests=len(request_rows),
                prestart_mode_callbacks=len(callbacks),
                prestart_arm_targets=int(sum(before[:, 3] == 8)),
                receipt=a["receipts"],
                monitor_warning="[MuJoCo] Arm MPC command watchdog expired"
                in (p / "sim.log").read_text(errors="replace"),
            )
        )
        for i in range(1, len(a["driver_acks"]) + 1):
            with np.load(slot / f"review/physical-{i}/out.npz") as d:
                t = d["sim"]
                duration = d["sampled_ms"]
                j = int(duration.argmax())
                lower = t[j] - duration[j] / 1000
                qualified = (t >= lower - 1e-9) & (t <= t[j])
                gaps = np.diff(t)
                breaks = np.flatnonzero(gaps > 0.020000001)
                require(
                    np.all(duration[breaks + 1] == 0)
                    and np.diff(t[qualified]).max() <= 0.020000001,
                    "gap reset",
                )
                bands.append(
                    dict(
                        slot=slot.name,
                        seq=i,
                        begin_sim=lower,
                        end_sim=t[j],
                        physical_ms=duration[j],
                        max_segment_gap_ms=np.diff(t[qualified]).max() * 1000,
                        max_window_gap_ms=gaps.max() * 1000,
                        breaks=[(t[b], t[b + 1]) for b in breaks],
                    )
                )
    rows(root / "startup_modes.csv", special)
    if bands:
        rows(root / "sample_intervals.csv", bands)
    src = WS / "src/ctrl/rl_sar/src/rl_sar"
    write(
        root / "startup_sources.json",
        {k: sha(src / k) for k in ("include/rl_sim_mujoco.hpp", "src/rl_sim_mujoco.cpp")},
    )
    print("Audited", len(special), "starts and", len(bands), "actions")


if __name__ == "__main__":
    review(Path(sys.argv[1]))
