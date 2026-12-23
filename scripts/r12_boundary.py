"""Physical-clock observability at WBC entry. Read-only, no command API."""

from bisect import bisect_left, bisect_right
from pathlib import Path

import numpy as np
from r7_common import R6, WS, git, lines, read, require, rows, sha, write
from r10_campaign import index

from rua.evaluation.r2 import table

ROOT = Path("outputs/SYS0-R12/p01")
PREV = Path("../rua-sys0-r11/outputs/SYS0-R11/h01")
BASE = "a405e5b0ac6c9eb0193a0903067f0dba78f27b0f"
SEAL = "de3051bef70f458f445b6ea9a1ace1491daab6398bcf484df5941822d4206456"
HIST = Path("outputs/SYS0-R10/e01/source")


def verify_inputs():
    require(
        sha(PREV / "seal.json") == SEAL
        and {k: v for k, v in index(PREV).items() if k != "seal.json"} == read(PREV / "seal.json"),
        "R11 evidence",
    )
    require(git("merge-base", BASE, "HEAD") == BASE, "ancestry")
    provider = read(R6 / "provider.json")
    for path, pin in provider["inputs"].items():
        require(sha(WS / path) == pin, path)
    return provider


def physical_marks(stream, dt):
    """Sources 3 and 10 observe d->time under the same per-cycle simulator lock."""
    on = stream[stream[:, 3] == 3]
    off = stream[stream[:, 3] == 10]
    require(len(on) == len(off) and len(on) > 0, "incomplete control cycles")
    np.testing.assert_array_equal(on[:, 86], off[:, 86])
    np.testing.assert_array_equal(on[:, 6], off[:, 4])
    require(np.all(on[:, 1] <= off[:, 1]) and np.all(off[:-1, 1] < on[1:, 1]), "overlap")
    ticks = np.rint(on[:, 6] / dt).astype(int)
    require(
        np.all(np.abs(on[:, 6] - ticks * dt) < 1e-8) and np.all(np.diff(ticks) >= 0),
        "invalid ticks",
    )
    return [
        (float(t), int(step))
        for a, b, step in zip(on[:, 1], off[:, 1], ticks, strict=True)
        for t in (a, b)
    ]


def bracket(marks, t):
    left = bisect_right(marks, t, key=lambda z: z[0]) - 1
    right = bisect_left(marks, t, key=lambda z: z[0])
    require(left >= 0 and right < len(marks), "clock not bracketed")
    return marks[left][1], marks[right][1]


def timeline(doc):
    run = doc["run"]
    (folder,) = R6.glob("runs/*" + run)
    hashes = read(folder / "hashes.json")
    require(sha(folder / "hashes.json") == doc["source"], "identity")
    for k in (
        "manifest.json",
        "loaded.json",
        "sim2.bin",
        "ros.jsonl",
        "bridge.bin",
        "rx.bin",
        "update.bin",
    ):
        require(sha(folder / k) == hashes[k], k)
    manifest = read(folder / "manifest.json")
    dt = manifest["timestep"]
    require(dt == 0.002 and manifest["runner_mode"] == "batch", "physics")
    log = lines(folder / "ros.jsonl")
    (ack,) = [t for t, k, v in log if k == "mode" and v == "WBC"]
    stop = next(t for t, k, v in log if k == "mode" and v == "HOLD" and t > ack)
    s = table(folder, "sim2")
    (mode,) = [v for v in s if v[3] == 5 and not v[4] and not v[5] and 0 <= ack - v[1] < 0.1]
    tick = s[s[:, 86] == mode[86]]
    (key,) = tick[tick[:, 3] == 3]
    (sent,) = tick[tick[:, 3] == 4]
    require(key[4] == 32 and key[1] <= sent[1] <= mode[1] <= ack, "mode order")
    anchor = int(round(key[6] / dt))
    marks = physical_marks(s, dt)
    low, high = bracket(marks, ack)
    require(low >= anchor, "noncausal confirmation")
    ee = [(t, v[0]) for t, k, v in log if k == "ee" and ack <= t < stop and v[2] == 1]
    obs = {v[0]: t for t, k, v in log if k == "obs" and ack <= t < stop}
    pair, stamp = min((max(t, obs[epoch]), epoch) for t, epoch in ee if epoch in obs)
    require(stamp == ee[0][1], "unexpected first pair")
    b = table(folder, "bridge")
    rx = table(folder, "rx")
    swap = table(folder, "update")
    events = [
        ("native_mode", mode[1]),
        ("ack", ack),
        ("enabled_ee", ee[0][0]),
        ("matched_obs", obs[stamp]),
        ("pair_ready", pair),
        ("wall_6ms", ack + 3 * dt),
        ("first_policy_rx", rx[0, 1]),
        ("first_swap", swap[0, 1]),
        ("first_bridge", b[0, 1]),
        ("first_arm_use", next(v[1] for v in s if v[3] == 9 and v[4] == 1)),
        ("B_starts", next(t for t, k, v in log if k == "phase" and v == "B_hold")),
        ("precheck", next(t for t, k, v in log if k == "precheck")),
    ]
    data = []
    for label, t in sorted(events, key=lambda e: e[1]):
        a, z = bracket(marks, t)
        if t >= ack:
            lower = max(0, a - high)
            upper = z - low
        else:
            lower, upper = a - high, min(z - low, 0)
        if t == ack:
            lower = upper = 0
        data.append(
            dict(
                run=run,
                event=label,
                wall_s=float(t),
                wall_ms=(t - ack) * 1000,
                min_tick=a,
                max_tick=z,
                relative_to_mode_min=a - anchor,
                relative_to_mode_max=z - anchor,
                relative_to_ack_min=lower,
                relative_to_ack_max=upper,
                exact_plus_three=lower == upper == 3,
                ack_is_clock_barrier=False,
            )
        )
    by = {v["event"]: v for v in data}

    def delta(k):
        row = by[k]
        return row["relative_to_ack_min"], row["relative_to_ack_max"]

    return data, dict(
        run=run,
        mode_tick=anchor,
        ack_tick_min=low,
        ack_tick_max=high,
        pair_after_ms=1000 * (pair - ack),
        pair_min=delta("pair_ready")[0],
        pair_max=delta("pair_ready")[1],
        wall6_min=delta("wall_6ms")[0],
        wall6_max=delta("wall_6ms")[1],
        first_use_min=delta("first_arm_use")[0],
        first_use_max=delta("first_arm_use")[1],
        pause_ack="UNOBSERVED",
        held_until_install="UNPROVEN",
        matched_epoch_s=stamp,
        loaded={
            k: v["sha"] for k, v in read(folder / "loaded.json").items() if isinstance(v, dict)
        },
    )


def inspect(out):
    provider = verify_inputs()
    data, summary = [], []
    for doc in read(PREV / "handoff/summary.json"):
        events, detail = timeline(doc)
        data += events
        summary.append(detail)
    require(
        len(summary) == 4 and all(v["loaded"] == summary[0]["loaded"] for v in summary), "cohort"
    )
    binaries = read(HIST / "FINAL_RESULT.json")["frozen_binaries"]
    comparisons = []
    for name, role in [
        ("fixed", "native_binary"),
        ("mobile_manipulator_mpc_node", "solver_binary"),
        ("go2_x5_ocs2_node", "controller_binary"),
    ]:
        desired = binaries[role]["sha256"]
        require(desired == binaries[role]["expected"], "old hash")
        current = summary[0]["loaded"][name]
        comparisons.append(
            dict(
                role=role,
                historical_sha256=desired,
                local_loaded_sha256=current,
                identical=desired == current,
            )
        )
    out.mkdir()
    rows(out / "clock.csv", data)
    rows(out / "boundaries.csv", ({k: v for k, v in r.items() if k != "loaded"} for r in summary))
    rows(out / "binaries.csv", comparisons)
    write(
        out / "input.json",
        dict(base=BASE, previous=SEAL, provider=provider["inputs"], actual=summary[0]["loaded"]),
    )
    return summary


if __name__ == "__main__":
    for doc in inspect(ROOT / "boundary"):
        print(
            doc["run"],
            doc["mode_tick"],
            doc["pair_min"],
            doc["pair_max"],
            doc["wall6_min"],
            doc["wall6_max"],
        )
