"""After verified input loss, embargo legacy and spend only unused fixed slots."""

import argparse
from pathlib import Path

from run_e003_r3 import BUILD, ROOT3, SPEC, execute, qualified, r2, state, write_json

from rua.studio.feed import own


def resume(ws, phase):
    spec = state(ws)
    previous = sorted((ROOT3 / "runs").glob("*/manifest.json"))
    order = SPEC["pilot"] + sum(SPEC["order"], [])
    if not 8 <= len(previous) <= 10:
        raise ValueError("Unexpected cohort or exhausted budget")
    for n, p in enumerate(previous):
        m = r2.read(p)
        folder = p.parent
        result = r2.read(folder / "metrics.json")
        gate = r2.read(ROOT3 / "gates" / (folder.name + ".json"))
        if (
            m["pair"] != spec["pair"]
            or m["r3"] != spec["r3"]
            or m["inputs"] != spec["inputs"]
            or any(spec["code"].get(k) != h for k, h in m["code"].items())
        ):
            raise ValueError("Frozen instruments changed")
        if n < 8 and (m["group"] != order[n] or not m["git_commit"].startswith("d6c8180")):
            raise ValueError("Mismatched attempt")
        if n >= 8 and (m["git_commit"] != spec["git_commit"] or m["group"] != "fixed"):
            raise ValueError("Recheck revision mismatch")
        for f, h in r2.read(folder / "hashes.json").items():
            if r2.digest(folder / f) != h:
                raise ValueError(f)
        if n == 7:
            if not (
                folder.name.endswith("fa8d7a2a")
                and result["chain"]["class"] == "input_not_consumed"
                and result["exits"] == [0, 0]
                and not gate["admit"]
            ):
                raise ValueError("Wrong failure")
        elif not gate["admit"] or not result["ready"]:
            raise ValueError("Additional stop")
    n = len(previous)
    if phase != ("recheck" if n == 8 else "confirm"):
        raise ValueError("Independent recheck required")
    slot = 1 if n == 8 else n - 1
    if n > 8 and order[slot + 1] != "fixed":
        raise ValueError("Legacy embargo")
    spec.update(
        build_id=spec["pair"]["products"]["fixed"][:12],
        cohort="after-fa8d7a2a",
        prior_stop="fa8d7a2a",
    )
    result = r2.run(
        ws,
        spec,
        BUILD / "fixed",
        "H0",
        phase,
        slot,
        "batch",
        group="fixed",
        executor=execute,
        count=1 if n == 8 else 10,
    )
    folder = ROOT3 / "runs" / result["run"]
    gate = ROOT3 / "gates" / (folder.name + ".json")
    try:
        check = qualified(folder, "fixed")
        state(ws)
        write_json(gate, dict(admit=True, **check))
        print(folder.name, check["ms"], flush=True)
    except Exception as e:
        write_json(gate, dict(admit=False, error=str(e)))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    parser.add_argument("stage", choices=["recheck", "confirm"])
    args = parser.parse_args()
    ws = args.workspace.resolve()
    with own(ws, r2.OUT):
        resume(ws, args.stage)
