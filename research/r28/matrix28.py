"""Pre-assign simulation-only comparisons before observing any member."""

import json
import os
import subprocess
import sys
from pathlib import Path

from paired import obj


def spec(study=0, window=14, phase=1, shift=8, paced=False, axis=0, dist=0, rounds=1):
    return dict(
        study=study,
        window=window,
        phase=phase,
        shift=shift,
        paced=paced,
        axis=axis,
        dist=dist,
        rounds=rounds,
        method="same",
        brake=360,
        duration=750,
    )


def cases(block):
    if block == "scout":
        z = {"N": spec(), "I": spec(7), "P": spec(14), "J": spec(7, 30), "K": spec(14, 30)}
        z.update({f"X{k}{d}": spec(7, 14, axis=k, dist=d) for k in range(1, 7) for d in (6, -6)})
        return z
    if block == "cycle":
        return {f"H{j}": spec(phase=j, shift=8 - j * 4, rounds=4) for j in (1, 2)}
    if block == "replica":
        return {
            f"{n}{p}": spec(j, 14, p, sh, True)
            for p, sh in [(0, 24), (2, -18), (3, 12)]
            for n, j in (
                [("N", 0), ("I", 7), ("P", 14)] if p == 0 else [("P", 14), ("I", 7), ("N", 0)]
            )
        }
    raise ValueError(block)


def invoke(folder, block, jobs, select):
    sys.path.insert(0, str(folder))
    import launch

    p = folder.parent / (block + ".json")
    if not p.exists():
        p.write_text(json.dumps(jobs, indent=2))
    assert obj(p) == jobs
    for k, s in jobs.items():
        if select and k not in select:
            continue
        assert not (folder / k).exists()
        with (folder.parent / "starts.jsonl").open("a") as f:
            print(
                json.dumps(
                    dict(
                        group=block,
                        folder=folder.name,
                        name=k,
                        commit=subprocess.check_output(
                            ["git", "rev-parse", "HEAD"], text=True
                        ).strip(),
                        dirty=subprocess.check_output(["git", "status", "--porcelain"], text=True),
                    )
                ),
                file=f,
            )
        launch.run(folder, k, s)


if __name__ == "__main__":
    invoke(Path(os.environ["O"]) / "lab", sys.argv[1], cases(sys.argv[1]), sys.argv[2:])
