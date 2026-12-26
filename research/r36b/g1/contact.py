"""G1 contact audit. Run *after* saving the blind verdict, never inside a policy.

Every index is a 2 ms absolute state row. Interval ends are exclusive. A rise
is a measured OFF -> ON transition. Being in contact as a wrench starts is
not itself a rise. Re-grasp and release are separated at accepted GRIP rows.
"""

import csv
import math
from pathlib import Path

import numpy as np

from research.r35b.b2.intake import digest, require, same

from .. import allocation, blind


def _impulse(force, steps):
    return None if force is None else [f * blind.DT * steps for f in force]


def disturbance_rows(states, events, markers, lines, origin_step):
    """Validate all frame bits against the complete fired script, including drain.

    Keep both actual sample coverage and in-budget coverage. Flags observe
    application categories only. Impulses assume the frozen force magnitudes,
    and simultaneous wrenches cannot be separated by flags.
    """
    s = np.asarray(states)
    n = len(s)
    require(
        0 < origin_step < n
        and s.shape == (n, 64)
        and np.isfinite(s).all()
        and np.array_equal(s[:, 0], np.arange(n))
        and np.all(np.abs(s[:, 1] - s[:, 0] * blind.DT) < 1e-8)
        and np.isin(s[:, 7], np.arange(16)).all()
        and np.isin(s[:, 59], np.arange(4)).all()
        and np.isin(s[:, 61], np.arange(8)).all(),
        "disturbance timeline",
    )
    anchors = allocation._anchors(s, events, markers, origin_step)
    expected = np.zeros(n, dtype=np.uint8)
    multiplicity = np.zeros(n, dtype=int)
    rows = []
    stop = origin_step + blind.LIMIT
    for line in lines[1:]:
        cfg = allocation._event(line)
        k = anchors.get(cfg["trigger"])
        count = cfg["end_offset_exclusive"] - cfg["first_possible_offset"]
        a = b = None
        coverage = task_steps = 0
        if k is not None:
            first = k + cfg["first_possible_offset"]
            end = min(n, k + cfg["end_offset_exclusive"])
            if end > first:
                a, b = first, end
                coverage = b - a
                task_steps = max(0, min(stop, b) - a)
                expected[a:b] |= 1 if cfg["kind"] == "WRENCH" else 4
                multiplicity[a:b] += 1
        rows.append(
            dict(
                cfg,
                expected_steps=count,
                anchor_step=k,
                first_step=a,
                end_exclusive=b,
                triggered=k is not None,
                observed_offset=a - k if a is not None else None,
                status="not_triggered"
                if k is None
                else "outside_record"
                if not coverage
                else "partial"
                if coverage < count
                else "active",
                active_steps=coverage,
                task_steps=task_steps,
                impulse_xyz_ns=_impulse(cfg["force_xyz_n"], coverage),
                task_impulse_xyz_ns=_impulse(cfg["force_xyz_n"], task_steps),
            )
        )
    mismatch = blind._first((s[:, 7].astype(int) & 7) != expected)
    require(mismatch is None, f"disturbance bit mismatch at {mismatch}")
    for row in rows:
        row["overlap"] = bool(
            row["active_steps"]
            and np.any(multiplicity[row["first_step"] : row["end_exclusive"]] > 1)
        )
    return rows


def _contact(mask, opened, stop, *, pad=False):
    runs = blind._spans(mask, opened, stop)
    held = bool(mask[opened])
    rises = [i for i, _ in runs if i > opened]
    # No evidence of detachment from an object absent at open.
    release_rises = rises if held or not pad else []
    return dict(
        at_open=held,
        runs=runs,
        rises=rises,
        loss_step=blind._first(~mask, opened + 1, stop) if held else None,
        return_step=next(iter(release_rises), None),
    )


def _exposure(contact, a, b, stop):
    """Split durations and rising edges independently, never duplicate a rise."""
    runs = contact["runs"]
    spans = {}
    for phase, lo, hi in [("before", 0, a), ("during", a, b), ("after", b, stop)]:
        spans[phase] = dict(
            steps=sum(max(0, min(j, hi) - max(i, lo)) for i, j in runs),
            rises=[i for i in contact["rises"] if lo <= i < hi],
        )
    spans["continuous_at_onset"] = any(i < a < j for i, j in runs)
    return spans


def contact_rows(states, jaw, origin, disturbances):
    """Project accepted jaw events and physical transitions with explicit cuts."""
    s = np.asarray(states)
    deadline = origin + blind.LIMIT
    end = min(len(s), deadline)
    require(0 <= origin < end, "missing contact samples")
    require(
        all(origin <= k < len(s) and 0 <= w <= 0.044 for k, w in jaw)
        and all(p[0] < q[0] for p, q in zip(jaw, jaw[1:], strict=False)),
        "ambiguous jaw",
    )
    pad = s[:, 59] != 0
    support = s[:, 61].astype(int)
    table = (support & 4) != 0
    lift = (s[:, 59] == 3) & (support == 0) & (s[:, 51] >= 0.580)
    runs = blind._runs(jaw, end)
    releases = []
    for i, (closed, opened) in enumerate(runs):
        if opened is None:
            continue
        close = until = None
        if i + 1 < len(runs):
            close, until = runs[i + 1]
        stop = close if close is not None else end
        repad = _contact(pad, opened, stop, pad=True)
        retable = _contact(table, opened, stop)
        lifts = blind._spans(lift, close, until or end) if close is not None else []
        releases.append(
            dict(
                prior_close_step=closed,
                open_step=opened,
                passive_end_exclusive=stop,
                cut="next_close"
                if close is not None
                else "deadline"
                if end == deadline
                else "short_record",
                pad=repad,
                table_b=retable,
                next_close_step=close,
                after_close_first_pad=blind._first(pad, close, until or end)
                if close is not None
                else None,
                next_open_step=until,
                subsequent_lift_runs=lifts,
                subsequent_lift_ms=sum((b - a) * 2 for a, b in lifts),
            )
        )
    by_open = {r["open_step"]: r for r in releases}
    external = []
    for event in disturbances:
        row = dict(
            event,
            release_retouch_step=None,
            release_repad_step=None,
            force_retouch_step=None,
            force_repad_step=None,
            exposure=None,
        )
        external.append(row)
        if event["trigger"] != "release_b" or event["anchor_step"] is None:
            continue
        if event["anchor_step"] >= end:
            continue
        release = by_open[event["anchor_step"]]
        stop = release["passive_end_exclusive"]
        row["passive_end_exclusive"] = stop
        a, b = event["first_step"], event["end_exclusive"]
        if a is not None and a < stop:
            row["exposure"] = {}
        for tag, field in (("pad", "repad"), ("table_b", "retouch")):
            contact = release[tag]
            row[f"release_{field}_step"] = contact["return_step"]
            if row["exposure"] is None:
                continue
            row["exposure"][tag] = _exposure(contact, a, b, stop)
            if contact["return_step"] is not None:
                row[f"force_{field}_step"] = next((k for k in contact["rises"] if k >= a), None)
    return dict(end_step=end, releases=releases, disturbances=external)


def contact_audit(folder: Path, physical: dict, cell: dict) -> dict:
    """Join script only after blind freeze. Failure does not erase the score."""
    folder = Path(folder)
    lines = cell["disturbances"]
    template = cell["template"]
    origin = cell["origin_step"]
    require(
        lines == allocation._templates()[template]
        and allocation._read(folder / "disturbances.txt", cell["script_sha256"])
        == ("\n".join(lines) + "\n").encode(),
        "foreign script",
    )
    require(
        {n: digest(folder / n) for n in blind.FILES} == physical.get("sources"),
        "different physical streams",
    )

    def table(name):
        with (folder / name).open(encoding="utf8", newline="") as f:
            return list(csv.DictReader(f))

    jaw, _, _ = blind._events(folder / "events.csv", origin)
    states = np.fromfile(folder / "states.bin", dtype="<f8").reshape(-1, 64)
    require(
        len(states) > origin and states.nbytes == (folder / "states.bin").stat().st_size,
        "partial frame",
    )
    pose = list(map(float, lines[0].split()[1:]))
    require(math.dist(pose[:3], states[0, 49:52]) < 1e-9, "initial position")
    if len(pose) == 7:
        q = pose[3:]
        require(
            math.dist([x / math.hypot(*q) for x in q], states[0, 52:56]) < 1e-9, "initial rotation"
        )
    events = table("events.csv")
    markers = table("markers.csv")
    rows = disturbance_rows(states, events, markers, lines, origin)
    result = contact_rows(states, jaw, origin, rows)
    for row in result["disturbances"]:
        step = row["anchor_step"]
        tick = None if step is None else (step - origin) // 5
        row["goal_version"] = None if tick is None else allocation.goal_version(template, tick)
        row["goal_at_trigger"] = (
            None if tick is None else list(allocation.active_goal(template, tick))
        )
    require(
        origin == physical["origin_step"] and result["end_step"] == physical["end_step"],
        "different physical clock",
    )
    require(
        same(
            physical["goal_history"],
            [
                [t, g]
                for t, g in allocation.goal_history(template)
                if origin + 5 * t < result["end_step"]
            ],
        ),
        "different effective goals",
    )
    for r, p in zip(result["releases"], physical["releases"], strict=True):
        require(
            r["open_step"] == p["open_step"]
            and r["pad"]["loss_step"] == p["pad_loss_step"]
            and r["pad"]["return_step"] == p["recontact_step"]
            and r["table_b"]["return_step"] == p["b_return_step"]
            and r["pad"]["runs"] == p["pad_runs"]
            and r["table_b"]["runs"] == p["b_support_runs"],
            "contact disagreement",
        )
    return result
