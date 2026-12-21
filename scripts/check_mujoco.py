"""Run the independent headless check or a separate optional RGB probe."""

import argparse
from pathlib import Path

from rua.backends.mujoco_smoke import check, render
from rua.evaluation.record import encode, revision, run_dir, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true", help="Only probe rendering")
    args = parser.parse_args()
    path = Path("assets/mujoco/drop.xml")
    name = "render" if args.render else "physics"
    result = render(path) if args.render else check(path)
    folder = run_dir(Path("outputs"), "P2A")
    write_json(folder / (name + ".json"), {**revision(), **result})
    print(encode(result))
    print(folder)


if __name__ == "__main__":
    main()
