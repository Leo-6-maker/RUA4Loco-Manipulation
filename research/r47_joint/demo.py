"""Public RUA path. Synthetic fixtures only, no launch facility."""

import argparse
import json

from research.r47c.dialogue import CASES, example


def run(case="missing"):
    return dict(adapter="contract_fixture", **example(case))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, default="missing")
    args = parser.parse_args()
    print(json.dumps(run(args.case), ensure_ascii=False, indent=2))
