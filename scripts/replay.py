"""Check one mock episode or every pair under a run directory."""

import argparse
from pathlib import Path

from rua.evaluation.replay import verify_run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(f"Verified {verify_run(args.folder)} mock episodes.")


if __name__ == "__main__":
    main()
