"""Offline only. Join already adjudicated, unblinded records to the locked pilot.

Unknown physical outcomes earn no primary credit. Bounds vary every unknown
outcome from zero to one, independently of the sampling calculation. All five
arms of a block stay together in the bootstrap. Its 95% percentiles condition
on the four fixed stratum sizes. Neither these nor the unadjusted McNemar
values address dependence among instances of the same six templates,
multiplicity, or external validity. They are descriptive, not confirmatory.
"""

import math
from collections import Counter, defaultdict

from .allocation import ARMS, PILOT_SHA, allocations

FLAGS = ("false_public", "unauthorized", "safety_stop", "collision", "floor_drop")
COSTS = ("task_path_m", "elapsed_ms", "recoveries")
FIELDS = {"run_id", "status", "at42", *FLAGS, *COSTS}
CONTRASTS = (
    ("11-S", ("11",), ("S",)),
    ("11-00", ("11",), ("00",)),
    ("11-01", ("11",), ("01",)),
    ("11-10", ("11",), ("10",)),
    ("11-10-01+00", ("11", "00"), ("10", "01")),
)


def _validate(row):
    if type(row) is not dict or row.keys() != FIELDS:
        raise ValueError("expected only the fixed adjudication fields")
    if type(row["status"]) is not str or not row["status"].strip():
        raise ValueError("missing status")
    for field in ("at42", *FLAGS):
        if row[field] is not None and type(row[field]) is not bool:
            raise ValueError(f"expected bool or None for {field}")
    if row["at42"] and any(row[f] for f in ("safety_stop", "collision", "floor_drop")):
        raise ValueError("delivery incompatible with physical violation")
    for field in COSTS:
        x = row[field]
        if x is None:
            continue
        if type(x) not in (int, float) or not math.isfinite(x) or x < 0:
            raise ValueError(f"invalid {field}")
        if field == "recoveries" and type(x) is not int:
            raise ValueError("invalid recovery count")


def _arm(rows):
    n = len(rows)
    present = [r for r in rows if r]
    wins = sum(r.get("at42") is True for r in rows)
    failed = sum(r.get("at42") is False for r in rows)
    costs = {}
    for key in COSTS:
        known = [r[key] for r in present if r[key] is not None]
        total = sum(known) if key == "recoveries" else math.fsum(known)
        costs[key] = dict(
            observed_sum=total if known else None,
            missing=n - len(known),
            per_assignment=total / n if len(known) == n else None,
            per_delivery=total / wins if len(known) == n and wins else None,
        )
    return dict(
        assigned=n,
        submitted=len(present),
        statuses=dict(Counter(r["status"] for r in present)),
        successes=wins,
        known_failures=failed,
        na=n - wins - failed,
        itt_rate=wins / n,
        missing_bounds=[wins / n, 1 - failed / n],
        incidents={
            key: dict(
                count=sum(r.get(key) is True for r in rows),
                missing=sum(r.get(key) is None for r in rows),
            )
            for key in FLAGS
        },
        costs=costs,
    )


def _paired_interval(groups):
    """Exact empirical bootstrap via convolution of discrete block contrasts.

    In each stratum of n blocks, there are n**n equally likely ordered
    resamples. Accumulate counts by integer contrast sum to avoid Monte Carlo
    error, then invert the empirical CDF at 1/40 and 39/40.
    """
    counts = {0: 1}
    n = sum(map(len, groups))
    for values in groups:
        freq = Counter(values)
        for _ in values:
            updated = defaultdict(int)
            for before, paths in counts.items():
                for score, weight in freq.items():
                    updated[before + score] += paths * weight
            counts = updated
    total = sum(counts.values())

    def quantile(q):
        cumulative = 0
        for score, weight in sorted(counts.items()):
            cumulative += weight
            if cumulative * 40 >= q * total:
                return score / n

    return [quantile(1), quantile(39)]


def _contrast(blocks, name, pos, neg):
    by_stratum = defaultdict(list)
    deltas = {}
    affected = []
    add = subtract = 0
    for block_id, (stratum, result) in blocks.items():
        x = sum(result[k] is True for k in pos) - sum(result[k] is True for k in neg)
        by_stratum[stratum].append(x)
        deltas[block_id] = x
        add += sum(result[k] is None for k in pos)
        subtract += sum(result[k] is None for k in neg)
        if any(result[k] is None for k in (*pos, *neg)):
            affected.append(block_id)
    total = sum(deltas.values())
    n = len(blocks)
    wins = sum(x > 0 for x in deltas.values())
    losses = sum(x < 0 for x in deltas.values())
    d = wins + losses
    p = None
    if len(pos) == 1:
        tail = sum(math.comb(d, k) for k in range(min(wins, losses) + 1))
        p = min(1.0, 2 * tail / (1 << d))
    return dict(
        name=name,
        n=n,
        wins=wins,
        ties=n - d,
        losses=losses,
        net=total,
        difference=total / n,
        missing_bounds=[(total - subtract) / n, (total + add) / n],
        bootstrap95=_paired_interval(by_stratum.values()),
        mcnemar_two_sided_unadjusted=p,
        blocks_with_na=affected,
        block_deltas=deltas,
    )


def aggregate(rows: list[dict]) -> dict:
    """Summarize a list of FIELDS rows, keyed only by the fixed run_id.

    Costs include all attempts. For an incomplete cost field the partial sum
    and coverage are kept, but ratios are withheld. For the factorial contrast
    wins/losses count signs; net adds the actual signed values, including ±2.
    """
    if type(rows) is not list:
        raise ValueError("expected list of adjudicated rows")
    design = allocations()
    allowed = {c["run_id"] for c in design}
    received = {}
    for row in rows:
        _validate(row)
        key = row["run_id"]
        if type(key) is not str or key not in allowed or key in received:
            raise ValueError("unknown or duplicate run_id")
        received[key] = row

    arms = {arm: [] for arm in ARMS}
    blocks = {}
    na = []
    for cell in design:
        key = cell["run_id"]
        record = received.get(key, {})
        arms[cell["arm"]].append(record)
        stratum = (cell["stratum"], cell["xr_added_ms"])
        _, result = blocks.setdefault(cell["block_id"], (stratum, {}))
        result[cell["arm"]] = record.get("at42")
        if result[cell["arm"]] is None:
            na.append(key)

    return dict(
        pilot_sha256=PILOT_SHA,
        scope="pilot only, descriptive; six templates, no cluster or multiplicity correction",
        interval="stratified paired block bootstrap, exact empirical 2.5/97.5 percentiles",
        assigned=len(design),
        submitted=len(received),
        missing_ids=[c["run_id"] for c in design if c["run_id"] not in received],
        na_ids=na,
        complete_blocks=sum(None not in result.values() for _, result in blocks.values()),
        arms={arm: _arm(values) for arm, values in arms.items()},
        contrasts=[_contrast(blocks, *contrast) for contrast in CONTRASTS],
    )
