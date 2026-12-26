"""Offline R10 CLI. Read the pinned local inputs and write a new comparison or verify the archive."""

import argparse
import sys
import tempfile
from pathlib import Path

from r10_campaign import ROOT, index, ledger, read, require, stage
from r10_expert import experiments
from r10_history import history
from r10_identity import snapshot
from r10_shadow import compare

MODES = {"history": ("E0", history), "fixtures": ("E1", experiments), "prefix": ("E2", compare)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", choices=MODES)
    options = p.add_mutually_exclusive_group(required=True)
    options.add_argument("--out", type=Path)
    options.add_argument("--verify", action="store_true")
    options.add_argument("--record", action="store_true")
    args = p.parse_args()
    name, operation = MODES[args.input]
    require(bool(ledger()) and snapshot() == read(ROOT / "A0/identity.json"), "check evidence")
    if args.record:
        with stage(name) as (out, results):
            results.append(operation(out))
    elif args.verify:
        with tempfile.TemporaryDirectory() as temp:
            print(operation(Path(temp)))
            require(index(Path(temp)) == index(ROOT / name), "offline discrepancy")
            print("Byte-identical", name)
    else:
        require(not args.out.resolve().is_relative_to(ROOT.resolve()), "protect original evidence")
        args.out.mkdir(parents=True, exist_ok=False)
        print(operation(args.out))
    require(
        not any(k in sys.modules for k in ("rclpy", "rospy", "mujoco")), "unexpected live module"
    )


if __name__ == "__main__":
    main()
