"""Paired multirate schedules with an asynchronous single-slot solver worker."""

import json
import sys
from pathlib import Path


def design():
    for j, (phase, shift) in enumerate([(1, 8), (3, -16)]):
        for name, method, d in [
            ("up", "online", 5),
            ("down", "online", -5),
            ("raw", "direct", 5),
            ("hold", "cal", 0),
        ]:
            seq = [] if not d else [[0, 0, d]] * (1 if name == "raw" else 2)
            for paced in [False, True][:: 1 if j == 0 else -1]:
                yield (
                    f"P{j}_{name}_{'worker' if paced else 'sync'}",
                    dict(
                        kind="chain",
                        phase=phase,
                        shift=shift,
                        duration=720 if name != "raw" else 360,
                        moves=seq,
                        method=method,
                        **{"async": paced},
                    ),
                )


def main(o):
    sys.path.insert(0, str(o / "paced"))
    from launch_paced import FREE, ownership, run

    cases = dict(design())
    p = o / "timing.json"
    if not p.exists():
        p.write_text(json.dumps(cases, indent=2))
    assert cases == json.loads(p.read_text())
    for k, v in list(cases.items()):
        if k.startswith("P0_hold") and (o / k / "exception.log").exists():
            cases[k + "_v2"] = v
    for name, s in cases.items():
        if (o / "pause").exists():
            break
        if (o / name).exists():
            assert (o / name / "inputs.json").exists()
            continue
        try:
            run(o, name, s)
        except RuntimeError:
            if ownership() != FREE:
                raise
            if not (o / name / "exception.log").exists():
                raise
            # A failed physical or timing guard closes the individual graph-free copy.
            # Data are retained; an independent comparator starts from the original scene.


if __name__ == "__main__":
    main(Path(sys.argv[1]))
