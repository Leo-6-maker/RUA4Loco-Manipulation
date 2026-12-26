"""Handoff fault matrix. XA only for the pending buffer counterexample."""

import sys
from pathlib import Path

from matrix import batch


def rows():
    for block, (phase, shift, lag) in enumerate([(0, 0, 2), (3, 26, 6)]):
        for case, methods in dict(
            late="XB XC XD XG XS",
            running="XG XS XD XC XB",
            pre="XA XB XC XS",
            tail="XG XS",
            legal="XB XS",
        ).items():
            for method in methods.split()[:: (-1 if block else 1)]:
                yield (
                    f"C{block}_{case}_{method}",
                    dict(
                        kind="handoff",
                        phase=phase,
                        shift=shift,
                        case=case,
                        lag=lag,
                        method=method,
                        duration=1150,
                    ),
                )


if __name__ == "__main__":
    batch(Path(sys.argv[1]), "handoffs", dict(rows()))
