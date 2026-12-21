"""Compare two identical startup sequences without equating a restart to a reset."""

import argparse
import json
from pathlib import Path

from rua.evaluation.native import compare_starts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    args = p.parse_args()
    result = compare_starts(args.first, args.second)
    print(json.dumps(result, indent=2))
    return int(not result["consistent"])


if __name__ == "__main__":
    raise SystemExit(main())
