"""Read a sealed SL plant directory. This diagnostic never imports controller code."""

import argparse
import csv
import json
import math
from pathlib import Path
from struct import Struct

STATE = Struct("<64d")
TICK = Struct("<24d")


def next_inference(phase, rx_drive):
    """Return the first inference that could see a persistent new WALK velocity."""
    if phase not in range(4) or rx_drive < 0 or rx_drive % 2:
        raise ValueError("expected a valid phase and an even receive drive")
    return rx_drive + 1 + (phase - rx_drive - 1) % 4


def step(drive):
    return drive * 5 // 2


def read_at(stream, schema, index):
    stream.seek(index * schema.size)
    data = stream.read(schema.size)
    if len(data) != schema.size:
        raise ValueError("truncated recording")
    row = schema.unpack(data)
    if not all(map(math.isfinite, row)):
        raise ValueError("nonfinite recording")
    if schema is STATE and row[0] != index:
        raise ValueError("state step")
    if schema is TICK and (row[1] != index or row[0] != step(index)):
        raise ValueError("drive clock")
    return row


def inspect_run(folder, phase, shift):
    """Use accepted event clocks. Validate the expected SL flags and inference counter."""
    if shift % 2 or abs(shift) > 40 or phase not in range(4):
        raise ValueError("unsupported schedule")
    with (folder / "events.csv").open(encoding="utf-8", newline="") as f:
        events = list(csv.DictReader(f))
    with (folder / "states.bin").open("rb") as states:
        for i, event in enumerate(events):
            if event["event"] != "walk":
                continue
            k = int(event["step"])
            row = read_at(states, STATE, k)
            if row[59] == 3 and row[51] > 0.54:
                following = events[i + 1 :]
                break
        else:
            return {"status": "no_qualifying_walk"}
        tick = int(event["tick"])
        rx = 2300 + shift + 2 * tick
        if tick < 0 or k != step(rx):
            raise ValueError("receipt clock mismatch")
        first = next_inference(phase, rx)
        other = any(
            e["event"] in {"cancel", "release", "walk"} and int(e["step"]) <= step(first)
            for e in following
        )
        speed = math.hypot(float(event["dx"]), float(event["dy"]))
        if other or not math.isfinite(speed) or speed == 0:
            return {"status": "ambiguous_or_zero_walk", "rx_step": k}
        window = [read_at(states, STATE, k + j) for j in range(246)]
    with (folder / "ticks.bin").open("rb") as ticks:
        prev = read_at(ticks, TICK, rx - 1)[4]
        for d in range(rx, first + 1):
            count = read_at(ticks, TICK, d)[4]
            if count - prev != int(d % 4 == phase):
                raise ValueError("unexpected RL counter edge")
            prev = count
    # SL offset 0 is armed after the disturbances pass on the receive step.
    flags = [int(r[7]) for r in window]
    slip = [j for j, v in enumerate(flags) if v & 4]
    wrench = [j for j, v in enumerate(flags) if v & 1]
    if slip != list(range(1, 210)) or wrench != list(range(210, 245)):
        raise ValueError("SL disturbance flags disagree with the event clock")

    def relative(r):
        return tuple(r[49 + j] - r[15 + j] for j in range(3))

    start = relative(row)
    return {
        "status": "timing_checked",
        "command_id": int(event["id"]),
        "rx_tick": tick,
        "rx_step": k,
        "first_eligible_infer_step": step(first),
        "eligible_delay_ms": 2 * (step(first) - k),
        "leg_drive_step": None,
        "first_feet_change_ms": next((2 * j for j, r in enumerate(window) if r[4] != row[4]), None),
        "first_not_dual_pad_ms": next((2 * j for j, r in enumerate(window) if r[59] != 3), None),
        "peak_world_object_minus_tcp_change_m": max(math.dist(relative(r), start) for r in window),
        "base_xy_change_at_490ms_m": math.dist(row[8:10], window[-1][8:10]),
        "slip_steps": len(slip),
        "wrench_steps": len(wrench),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--phase", required=True, type=int, help="absolute plant phase from ledger")
    parser.add_argument("--shift", required=True, type=int)
    args = parser.parse_args()
    print(json.dumps(inspect_run(args.folder, args.phase, args.shift), indent=2))
