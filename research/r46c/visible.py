"""C3. Verify historical decisions with the original offline replay, then sample one prefix.

Run with the pinned research snapshot ahead of the R46 sources in PYTHONPATH.
Only the reference replay uses the project's locked Python dependencies.
"""

import argparse
import csv
import hashlib
import io
import math
import subprocess
from pathlib import Path

from .anchors import first_carry
from .archives import cases, digest, load, locate, pause_if_busy, require, verify
from .ledger import SOURCES, outcome
from .shadow import shadow


def comparison(root):
    rev = SOURCES["r42bC"][0]
    raw = subprocess.check_output(["git", "show", rev + ":reports/r42b/ledgers/X.csv"])
    require(
        hashlib.sha256(raw).hexdigest()
        == "33c842f085c09d7951287bae03be938f446a7ad4c2a84d4942a07789e36c4cd4",
        "X ledger",
    )
    for r in csv.DictReader(io.StringIO(raw.decode())):
        if r["arm"] == "V":
            yield (
                dict(
                    cohort="r42bX",
                    order=r["order"],
                    block=r["block_id"],
                    arm="V",
                    delay=r["delay_ms"],
                    relative=r["relative_rl_phase"],
                    phase=r["phase"],
                    shift=r["shift"],
                    outcome=outcome(r),
                ),
                locate(root, "r42bX", r),
                r,
                {},
            )


def sample(runtime, folder, cell):
    data = load(folder / "record.json")
    require(
        data["binding"]["task_id"] == cell["run_id"]
        and not data["binding"]["policy"]["fixture"]
        and digest(Path(runtime.__file__)) == data["source"],
        "policy source",
    )
    s = runtime.b13_evidence.restore(folder, data)
    require(
        s.task_id == cell["run_id"] and s.session_id == load(folder / "binding.json")["session_id"],
        "session",
    )
    checked = runtime.replay(cell, s, data)
    require(sorted(checked["rollbacks"]) == sorted(map(int, data["withdrawn"])), "rollbacks")
    result = dict(
        frames=checked["source_frames"],
        decisions=checked["decisions"],
        withdrawals=len(checked["rollbacks"]),
        template=cell["template"],
    )
    tag, saved = first_carry(data["proposals"])
    if not saved:
        return dict(**result, vote="outside")
    p = saved["proposal"]
    tick = p["tick"]
    sensor = runtime.VisionStream(cell["vision_seed"])
    frames = []
    for (row, ns), visible in zip(s.rows, s.visibility_ns, strict=True):
        v = sensor.push(row, ns, visible)
        if tick - 5 <= v.tick <= tick:
            frames.append(v)
        if v.tick == tick:
            break
    (decision_ns,) = [dec[2] for dec in s.decisions if dec[0] == tick]
    vote = shadow(
        frames,
        decision_ns=decision_ns,
        epoch=p["epoch"],
        tick=tick,
        tag="carry_a_to_b",
        op=p["packet"][0],
        first=True,
    )
    translation = math.hypot(*p["packet"][3:5]) > 0
    result.update(
        tag=tag,
        proposal=tick,
        cid=p["cid"],
        state=saved["state"],
        nonzero=int(translation),
        vote=vote.label,
        reason="+".join(vote.reasons),
        differs_V=int(translation and vote.label == "soft_start"),
        differs_F=int(translation and vote.label == "unchanged"),
    )
    if vote.label in {"unchanged", "soft_start"}:
        rows = [v.row for v in frames]
        result.update(
            visible_margin_us=(decision_ns - frames[-1].visible_ns) // 1000,
            oldest_ms=round(max(v.vision_age_ms for v in frames), 2),
            min_stable=int(min(r[45] for r in rows)),
            max_speed_mm_s=round(1000 * max(r[43] for r in rows), 4),
            max_yaw_mrad_s=round(1000 * max(abs(r[41]) for r in rows), 4),
            dz_mm=round(1000 * abs(rows[-1][10] - rows[0][10]), 5),
            finger_range_mm=round(
                1000 * max(max(r[i] for r in rows) - min(r[i] for r in rows) for i in (24, 25)), 5
            ),
            finger_offset_mm=round(1000 * (rows[-1][24] - rows[-1][25]), 5),
            width_mm=round(1000 * (rows[-1][24] + rows[-1][25]), 5),
            force_N=round(rows[-1][44], 5),
            proxy=int(rows[-1][36]),
        )
    return result


FIELDS = """cohort order block arm delay relative phase shift outcome seal frames decisions withdrawals template tag proposal cid state nonzero vote reason differs_V differs_F visible_margin_us oldest_ms min_stable max_speed_mm_s max_yaw_mrad_s dz_mm finger_range_mm finger_offset_mm width_mm force_N proxy""".split()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("cohort", choices=("r44G2", "r42bC", "r43M", "r42bX"))
    a = p.parse_args()
    if a.cohort == "r44G2":
        from research.r44 import runtime
    elif a.cohort == "r43M":
        from research.r43 import runtime
    else:
        from research.r42b import runtime

    runs = comparison(a.root) if a.cohort == "r42bX" else cases(a.root, "all")
    with a.output.open("x", newline="") as f:
        writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
        writer.writeheader()
        for key, d, r, idx in runs:
            if key["arm"] != "V" or key["cohort"] != a.cohort:
                continue
            pause_if_busy()
            c, h = verify(d, key["cohort"], r, idx)
            row = dict(**key, seal=h, **sample(runtime, d, c))
            writer.writerow(row)
            f.flush()
            print(key["order"], row["vote"], flush=True)


if __name__ == "__main__":
    main()
