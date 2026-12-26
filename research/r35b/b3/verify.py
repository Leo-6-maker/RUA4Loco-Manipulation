"""Validate the historical B3 proposal only. This is never a launch authorization."""

import hashlib
import json
from collections import Counter
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PLAN = HERE / "preregistration.json"
SHA = "6298150d621d7a8c056650776797d96ab00d07fca5075e2a74a6a494a72c88fb"
CANONICAL = "eb297a8a50b01c57269cddfd73bb648f6541025669ff8e55ab7804a6e2369852"


def require(flag, reason):
    if not flag:
        raise ValueError(reason)


def validate(plan):
    """Check design invariants separately from the frozen schedule and input hashes."""
    require(
        plan["kind"] == "proposal_only" and plan["approved"] is False and plan["started"] == 0,
        "authorization",
    )
    cells = plan["cells"]
    require(len(cells) == plan["assigned"] == 24 and plan["pairs"] == 12, "allocation")
    require(len({r["run_id"] for r in cells}) == 24, "duplicate")
    require([r["order"] for r in cells] == list(range(1, 25)), "order")
    levels = list(product(("direct", "xr"), (0, 40), (1, 2, 3), ("R0", "R1")))
    require(
        Counter((r["transport"], r["delay_ms"], r["repeat"], r["scheduler"]) for r in cells)
        == Counter(levels),
        "factorial",
    )
    first = Counter()
    for a, b in zip(cells[::2], cells[1::2], strict=True):
        pair_id = f"b3_{a['transport']}_{a['delay_ms']}_{a['repeat']}"
        require(
            a["pair_id"] == b["pair_id"] == pair_id and a["scheduler"] != b["scheduler"],
            "paired adjacency",
        )
        for r in (a, b):
            require(
                r["run_id"] == pair_id + "_" + r["scheduler"]
                and all(r[k] == a[k] for k in ("transport", "delay_ms", "repeat")),
                "within-pair factors",
            )
        first[(a["transport"], a["delay_ms"], a["scheduler"])] += 1
    require(len(first) == 8 and sorted(first.values()) == [1] * 4 + [2] * 4, "stratum balance")
    require(
        all(
            sum(v for (t, d, s), v in first.items() if s == "R0" and level in (t, d)) == 3
            for level in ("direct", "xr", 0, 40)
        ),
        "marginal balance",
    )
    raw = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    require(
        hashlib.sha256(raw).hexdigest() == CANONICAL, "unregistered treatment, threshold or order"
    )
    for path, digest in plan["committed_files"].items():
        require(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest, "input " + path)
    require(
        json.loads((ROOT / "reports/r35b/manifest.json").read_text())["physics_assets"]
        == plan["assets"],
        "G2 assets",
    )
    return dict(
        version=plan["version"],
        cells=len(cells),
        pairs=len(cells) // 2,
        R0_first=6,
        R1_first=6,
        physical_starts=0,
        approved=False,
        sha256=SHA,
    )


def verify(path=PLAN):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == SHA, "protocol bytes")
    return validate(json.loads(data))


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True))
