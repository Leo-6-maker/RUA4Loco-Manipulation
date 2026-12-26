"""Add non-overwriting recording links to a separate, existing Studio's ignored skills directory."""

import argparse
from pathlib import Path

from check_e005 import ROOT, lines, need, read, sha

from rua.studio.archive import replay
from rua.studio.session import DIGEST


def expose(batch, dest, seeds, cases, arms):
    need(
        (dest / "assets/mujoco/mobile.xml").is_file()
        and sha(dest / "assets/mujoco/mobile.xml") == DIGEST,
        "model",
    )
    target = dest / "outputs/skills"
    need(target.is_dir() and not target.is_symlink(), target)
    need(batch.parent.resolve() == ROOT.resolve(), "invalid batch")
    seal = read(batch / "seal.json")
    need(sha(batch / "results.jsonl") == seal["files"]["results.jsonl"], "ledger mismatch")
    total = 0
    for r in lines(batch / "results.jsonl"):
        if r["seed"] not in seeds or r["case"] not in cases or (arms and r["arm"] not in arms):
            continue
        name = r["run"]
        need(
            r["status"] == "complete"
            and name.startswith(batch.name + "_")
            and Path(name).name == name,
            name,
        )
        source = (batch / "runs" / name).resolve()
        need(
            source.parent == (batch / "runs").resolve()
            and sha(source / "sha256.json") == seal["runs"][name],
            name,
        )
        replay(str(source), "E005")
        link = target / name
        if link.is_symlink():
            need(link.resolve() == source, link)
        else:
            link.symlink_to(source, target_is_directory=True)
        print(name)
        total += 1
    need(total > 0, "no matches")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("batch")
    p.add_argument("studio", type=Path)
    p.add_argument("--seeds", type=int, nargs="+", required=True)
    p.add_argument("--cases", nargs="+", required=True)
    p.add_argument("--arms", nargs="+")
    args = p.parse_args()
    expose(ROOT / args.batch, args.studio, args.seeds, args.cases, args.arms)
