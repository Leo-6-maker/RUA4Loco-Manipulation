"""Offline R34 plant control evidence, never an observation source for a policy.

The expected stream is generated without reading FEED. Call after independent
physical scoring, inside the archive's seal/identity checks. Missing evidence
does not imply a failed physical task. No simulation or XR calls.
"""

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from research.r35b import judge, settle
from research.r35b.b2.intake import digest, load, require

YAW_ATOL_RAD = 2e-14
SPEED_ATOL = 1e-10
CHECKED = (42, 6, 7, 45)
SOURCE = ("states.bin", "ticks.bin", "events.csv", "markers.csv", "feed.bin")
MARKS = {"submit": "intent", "walk": "walk_start", "cancel": "cancel", "release": "HOLD"}


class _Incomplete(Exception):
    """A missing sample or ambiguous reconstruction cannot certify the trace."""


def _need(ok, reason):
    if not ok:
        raise _Incomplete(reason)


def _yaw(q):
    w, x, y, z = q
    require(abs(math.hypot(*q) - 1) < 1e-10, "invalid body quaternion")
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def _timeline(states, ticks, events, origin, marks):
    """Reconstruct sampled plant fields from independent records, before each drain."""
    stream = defaultdict(list)
    used = set()
    for e in events:
        k, cid, tick = int(e["step"]), int(e["id"]), int(e["tick"])
        require(
            k == origin + 5 * tick
            and tick >= 0
            and k < len(states)
            and abs(float(e["sim_time"]) - states[k][1]) < 1e-8,
            "off-clock event",
        )
        require(cid > 0 and cid not in used, "duplicate command")
        used.add(cid)
        stream[k].append(e)

    # At k=0 and 1 no two archived poses precede the sensor update.
    # The first forced counter reset makes the initial value irrelevant.
    streak = None
    active = grace = 0
    epoch, mode = 1, 2
    end = None
    cache = None
    expected_marks = []
    drives = {int(t[0]): j for j, t in enumerate(ticks)}
    for k in range(2, len(states)):
        s = states[k]
        speed, gyro = judge._speed(states, k)
        walking = end is not None
        require(
            bool(int(s[7]) & 8) == (walking or grace > 0),
            f"locomotion flag at step {k}",
        )
        if grace and not walking:
            grace -= 1
        if walking or s[4] != 15 or speed >= 0.035 + SPEED_ATOL or gyro >= 0.08 + SPEED_ATOL:
            streak = 0
        elif speed >= 0.035 - SPEED_ATOL or gyro >= 0.08 - SPEED_ATOL:
            streak = None
        elif streak is not None:
            streak += 1

        if k < origin or k not in drives:
            continue
        j = drives[k]
        if end is not None and s[1] >= end - 1e-6:
            end, grace = None, 450
            expected_marks.append((k, j, "walk_end"))
        if (k - origin) % 5:
            continue

        # A cached body frame retains its ID, yaw and streak. The two busy
        # flags and epoch always come from the current drive (plant34:701-713).
        if cache is None or not int(s[7]) & 2:
            cache = {
                2: s[1],
                4: mode,
                6: active,
                42: _yaw(states[k - 1][11:15]),
                43: speed,
                45: streak,
            }
        previous = ticks[j - 1]
        busy = mode == 2 and previous[6] > 1.5 and s[1] < previous[8] - 1e-6
        yield cache | {1: s[1], 5: epoch, 7: int(busy), 38: int(end is not None or grace > 380)}

        # Commands arriving at tick t cannot change FEED[t]. GRIP and
        # RELEASE never set active_cmd_id. A busy refusal consumes its ID.
        for e in stream[k]:
            op = e["event"]
            require(mode == 2 and op in judge.ACTIONS | {"busy"}, "unexpected command")
            epoch += int(op in ("cancel", "release"))
            require(int(e["epoch"]) == epoch, "event generation")
            if op in ("busy", "submit"):
                require((op == "busy") == (busy or end is not None), "false busy or submit")
            if op in ("submit", "cancel", "walk"):
                active = int(e["id"])
            if op == "walk":
                end = s[1] + float(e["dur"])
            elif op == "cancel" and end is not None:
                end, grace = None, 450
                expected_marks.append((k, j, "cancel_walk"))
            elif op == "release":
                end, mode = None, 3
            if op in MARKS:
                expected_marks.append((k, j, MARKS[op]))

    names = {*MARKS.values(), "walk_end", "cancel_walk"}
    actual = [(int(m["step"]), int(m["cycle"]), m["event"]) for m in marks if m["event"] in names]
    require(expected_marks == actual, "marker/event disagreement")


def _compare(i, row, want):
    _need(want[45] is not None, f"unobservable settled count at tick {i}")
    for column, x in want.items():
        atol = {42: YAW_ATOL_RAD, 43: SPEED_ATOL}.get(column, 0)
        require(abs(row[column] - x) <= atol, f"FEED[{column}] at tick {i}")


def _probe(i, row, want):
    """Only one value is changed at a time, without touching the archive."""
    rejected = {}
    for col in CHECKED:
        bad = list(row)
        bad[col] = 1 - bad[col] if col == 7 else bad[col] + (0.01 if col == 42 else 1)
        try:
            _compare(i, bad, want)
        except ValueError as exc:
            require(str(exc) == f"FEED[{col}] at tick {i}", "wrong rejection")
            rejected[str(col)] = str(exc)
    require(len(rejected) == len(CHECKED), "undetected FEED mutation")
    return rejected


def _first_drive(states, ticks, events, marks, origin, hold):
    arm, peak_arm = judge._arm(states, ticks, origin, hold)
    jaw, peak_jaw = judge._jaw(states, origin, events)
    _need(peak_arm is not None and peak_jaw is not None, "missing drive samples")
    require(peak_arm < 1e-8 and peak_jaw < 1e-8, "drive effort disagrees with PD")
    rows = []
    for a in judge._applications(states, ticks, events, marks, arm, jaw):
        # "drive" means direct evidence of output, not task completion. Never
        # promote an inferred actor opportunity or gripper consistency to it.
        confirmed = a["apply_step"] if a["level"] == "drive" else None
        proxy = a["apply_step"] if a["level"] == "inferred" else None
        rows.append(
            dict(
                id=a["id"],
                event=a["event"],
                rx_step=a["step"],
                post_epoch=a["epoch"],
                level=a["level"],
                first_drive_step=confirmed,
                proxy_step=proxy,
                evidence=a["evidence"],
            )
        )
    return rows


def _audit(folder, phase, origin, probes):
    _need(all((folder / f).is_file() for f in SOURCE), "missing control original")
    require(not any((folder / f).is_symlink() for f in SOURCE), "linked control original")
    start, hold, stops, ended, marks = judge._markers(folder)
    _need(ended and not stops and start is not None, "interrupted or protected")
    require(origin is None or start == origin, "unexpected origin")
    require(type(phase) is int and 0 <= phase <= 3, "actor phase")
    states, ticks, events = judge._records(folder)
    frames = judge._rows(folder, "feed.bin", settle.FEED)
    entry = (2 * start + 4) // 5
    require(
        2260 <= entry <= 2340
        and entry * 5 // 2 == start
        and [int(m["cycle"]) for m in marks if m["event"] == "origin"] == [entry],
        "origin drive",
    )
    # The frozen 4200-tick plant keeps 120 additional drive cycles.
    final = (entry + 2 * 4200 + 120) * 5 // 2
    if hold is not None:
        final = min(final, hold + 120)
    _need(len(states) == final, "state coverage")
    _need(len(ticks) == int(marks[-1]["cycle"]) == (2 * final + 4) // 5, "drive coverage")
    _need(len(frames) == (final - start + 4) // 5 and frames, "FEED coverage")
    for j in range(entry, len(ticks)):
        require(ticks[j][4] - ticks[j - 1][4] == int(j % 4 == phase), "actor phase")

    expected = _timeline(states, ticks, events, start, marks)
    busy = changed = 0
    previous = arrival = publication = -1
    yaw_error = speed_error = 0.0
    delays = []
    rejected = {}
    for i, (r, want) in enumerate(zip(frames, expected, strict=True)):
        require(r[0] == i and r[29] == 0, "FEED sequence")
        require(r[3] <= r[-1] and r[3] > publication and r[-1] > arrival, "FEED wall clock")
        publication, arrival = r[3], r[-1]
        delays.append(arrival - int(publication))
        _compare(i, r, want)
        yaw_error = max(yaw_error, abs(r[42] - want[42]))
        speed_error = max(speed_error, abs(r[43] - want[43]))
        busy += want[7]
        changed += int(i > 0 and previous != want[6])
        previous = want[6]
        if probes and not rejected and want[7]:
            rejected = _probe(i, r, want)
    return dict(
        status="verified",
        fields_verified=True,
        frames=len(frames),
        busy_frames=busy,
        active_changes=changed,
        max_yaw_error_rad=yaw_error,
        max_speed_error_m_s=speed_error,
        feed_latency_ns=dict(min=delays[0], median=median(delays), max=delays[-1]),
        first_drive=_first_drive(states, ticks, events, marks, start, hold),
        rejected_mutations=rejected,
    )


def audit(folder: Path, *, phase=0, origin=None, probes=False):
    """Validate additional FEED controls, not ownership, merit or authorization.

    The caller must require status == 'verified' to count corroborated fields.
    Check first_drive independently for each command. No outcome is inferred
    for missing evidence, including early protection or a missing END.
    """
    try:
        return _audit(folder, phase, origin, probes)
    except (_Incomplete, OSError) as exc:
        status, reason = "unknown", str(exc)
    except (ValueError, OverflowError, KeyError, IndexError) as exc:
        reason = str(exc)
        status = "unknown" if reason.startswith(("partial record", "missing or out")) else "invalid"
    return dict(status=status, fields_verified=False, reason=reason, first_drive=[])


def _historical(root, matrix, name):
    from research.r35b.b13_evidence import verify_seal

    batch = root / "matrix_seal.json"
    ledger = root / "runs.json"
    require(digest(batch) == matrix and digest(ledger) == load(batch)["runs.json"], "batch seal")
    [row] = [r for r in load(ledger) if r["run_id"] == name]
    folder = root / name
    seal = folder / "hashes.json"
    require(row["seal"] == digest(seal), "archive identity")
    verify_seal(folder)
    result = audit(folder, phase=0, origin=5750, probes=True)
    verify_seal(folder)
    require(row["seal"] == digest(seal), "archive changed")
    details = result.pop("first_drive")
    counts = Counter((d["event"], d["level"]) for d in details)
    return dict(
        run_id=name,
        seal=row["seal"],
        **result,
        first_drive_counts={f"{op}/{lvl}": n for (op, lvl), n in counts.items()},
        commands=[[r[k] for k in COLUMNS] for r in details],
    )


COLUMNS = (
    "id",
    "event",
    "rx_step",
    "post_epoch",
    "level",
    "first_drive_step",
    "proxy_step",
    "evidence",
)


def recount(b4, g3):
    from research.r36b.history import B4, F2, G3

    return dict(
        historical_only=True,
        new_starts=0,
        columns=COLUMNS,
        matrices=dict(b43=B4, g3=G3),
        trials=[
            *(_historical(b4, B4, f"b4_{i:02}") for i in range(1, 13)),
            _historical(g3, G3, F2),
        ],
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("b4", type=Path)
    cli.add_argument("g3", type=Path)
    args = cli.parse_args()
    print(
        json.dumps(
            recount(args.b4, args.g3), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )
