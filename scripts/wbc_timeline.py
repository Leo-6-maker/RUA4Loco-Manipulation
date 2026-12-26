"""One-way reconstruction of the original WBC hold boundary and physical reaction."""

from math import dist
from pathlib import Path

from wbc_ledger import ROOT, lines, need, read, sha

from rua.backends.telemetry import Prefix


def timeline(folder):
    seal = read(folder / "hashes.json")
    need(all(sha(folder / k) == v for k, v in seal.items()), "history")
    p = Prefix(folder.name)
    start = fail = abort = None
    initial = None
    marks = []
    z = []
    peak = 0.0
    for row in lines(folder / "ros.jsonl"):
        t, k, v = row
        p.push(row)
        if k == "phase" and v == "B_hold":
            start = t
            initial = p.anchor
        if k in ("mode", "phase", "key", "abort_cause", "precheck", "hand_sent", "hand_effect"):
            marks.append(dict(seq=p.sequence, wall=t, name=k, value=v))
        if k == "abort_cause":
            abort = v
        if start and (k in ("phase", "precheck") and t != start or k == "abort_cause"):
            start = None
        if not start:
            continue
        if k == "ee":
            peak = max(peak, dist(initial, v[1][:3]))
        if k == "odom":
            z.append(v[2])
        if (
            z
            and fail is None
            and (max(z) - min(z) > 0.03 or peak > 0.03 or not 0.15 < z[-1] < 0.50)
        ):
            fail = dict(wall=t, sequence=p.sequence, peak_m=peak, z_span=max(z) - min(z))
            marks.append(dict(seq=p.sequence, wall=t, name="ENVELOPE", value=fail))
    return dict(
        run=folder.name,
        generation=read(folder / "manifest.json")["experiment_id"],
        first_failure=fail,
        tcp_peak_m=peak,
        height_span=max(z) - min(z),
        abort=abort,
        halted=p.halted,
        events=marks,
        publishers=0,
        native_steps=0,
        sha=sha(folder / "hashes.json"),
    )


def history_examples():
    bad = next(Path("../rua-loco-mani/outputs/E003-R2/runs").glob("*c48e1730"))
    good = ROOT / "runs" / read(ROOT / "slots/W0-02/native.json")["run"]
    examples = list(map(timeline, (good, bad)))
    need(
        examples[1]["halted"]
        and examples[1]["abort"] == "Hold envelope"
        and not examples[0]["halted"],
        "historical stop",
    )
    return examples
