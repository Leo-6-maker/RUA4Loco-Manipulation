"""Small-sample paired comparisons. No physics, SDK, candidate or numpy import."""

from collections import Counter, defaultdict
from math import comb, fsum, sqrt

from .records import check

ARMS = ("C0", "C1", "C2", "C3")
ENDPOINTS = ("at42", "delivered_exit42", "measured_exit42", "credible_claim", "full_acceptance")


def score_interval(s, n):
    """Wilson pointwise 95% interval on credited delivery per allocated arm."""
    if not n:
        return None
    check(0 <= s <= n, "invalid proportion")
    z = 1.959963984540054
    mid = s + z * z / 2
    gap = z * sqrt(s * (1 - s / n) + z * z / 4)
    return [max(0.0, (mid - gap) / (n + z * z)), min(1.0, (mid + gap) / (n + z * z))]


def exact(w, losses):
    """Two-sided conditional sign test on fully observed discordant pairs."""
    n = w + losses
    check(min(w, losses) >= 0, "negative count")
    if not n:
        return None
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(w, losses) + 1)) / (1 << n))


def bootstrap(vectors):
    """Exact joint 95% percentile bootstrap using whole four-arm blocks.

    Compress each block to the vector of three within-block contrasts. Drawing
    a single vector reproduces the same dependence as drawing its four records.
    Integer convolution enumerates all n**n ordered samples without Monte Carlo.
    """
    sample = Counter(vectors)
    n = sum(sample.values())
    check(n > 0 and all(len(k) == 3 for k in sample), "empty or malformed block")
    pmf = {(0, 0, 0): 1}
    for _ in range(n):
        after = defaultdict(int)
        for (a, b, c), weight in pmf.items():
            for (x, y, z), count in sample.items():
                after[a + x, b + y, c + z] += weight * count
        pmf = after
    total = n**n
    check(sum(pmf.values()) == total, "inexact bootstrap")
    intervals = []
    for i in range(3):
        marginal = Counter()
        for row, count in pmf.items():
            marginal[row[i]] += count
        cdf = 0
        quantiles = []
        for k, count in sorted(marginal.items()):
            cdf += count
            for q in (1, 39)[len(quantiles) :]:
                if 40 * cdf >= q * total:
                    quantiles.append(100 * k / n)
        intervals.append(quantiles)
    return intervals


def blocked(rows):
    groups = defaultdict(dict)
    for row in rows:
        group = groups[row["block_id"]]
        arm = row["arm"]
        check(arm in ARMS and arm not in group, "unknown or duplicated arm")
        group[arm] = row
    check(len(groups) and all(set(g) == set(ARMS) for g in groups.values()), "lost allocation")
    for g in groups.values():
        for name in ("stage", "template", "delay_ms", "vision_seed", "phase", "shift"):
            check(len({r[name] for r in g.values()}) == 1, "unmatched " + name)
    return list(groups.values())


def value(x):
    check(type(x) is bool or x is None, "invalid evidence code")
    return int(x is True)


def comparison(g, endpoint, control):
    top, other = g["C3"], g[control]
    x, y = top[endpoint], other[endpoint]
    net = value(x) - value(y)
    return dict(
        stage=top["stage"],
        block_id=top["block_id"],
        template=top["template"],
        delay_ms=top["delay_ms"],
        comparison="C3-" + control,
        endpoint=endpoint,
        C3=top["order"],
        comparator=other["order"],
        trial=x,
        reference=y,
        credited_delta=net,
        min_delta=net - int(y is None),
        max_delta=net + int(x is None),
        result=(
            "unknown"
            if x is None or y is None
            else "win"
            if net > 0
            else "loss"
            if net < 0
            else "both_delivered"
            if x
            else "both_failed"
        ),
    )


def paired(groups):
    return [comparison(g, ep, arm) for g in groups for ep in ENDPOINTS for arm in ARMS[:3]]


def evaluate(groups, endpoint, subset):
    vectors = [
        tuple(value(g["C3"][endpoint]) - value(g[a][endpoint]) for a in ARMS[:3]) for g in groups
    ]
    n = len(groups)
    intervals = bootstrap(vectors)
    out = []
    for arm, ci in zip(ARMS[:3], intervals, strict=True):
        pairs = [comparison(g, endpoint, arm) for g in groups]
        counts = Counter(x["result"] for x in pairs)
        w, loss = counts["win"], counts["loss"]
        known = n - counts["unknown"]
        plus = sum(value(x["trial"]) for x in pairs)
        minus = sum(value(x["reference"]) for x in pairs)
        out.append(
            dict(
                subset=subset,
                endpoint=endpoint,
                comparison="C3-" + arm,
                n=n,
                C3=plus,
                comparator=minus,
                win=w,
                both_yes=counts["both_delivered"],
                both_no=counts["both_failed"],
                loss=loss,
                unknown=n - known,
                net_pp=100 * (plus - minus) / n,
                min_pp=100 * sum(x["min_delta"] for x in pairs) / n,
                max_pp=100 * sum(x["max_delta"] for x in pairs) / n,
                complete_pp=100 * (w - loss) / known if known else None,
                boot_low_pp=ci[0],
                boot_high_pp=ci[1],
                discordant=w + loss,
                exact_p=exact(w, loss),
                zero_discordance_upper95=(
                    1 - 0.025 ** (1 / known) if known and not w + loss else None
                ),
            )
        )
    return out


def strata(groups):
    for ep in ENDPOINTS:
        yield from evaluate(groups, ep, "all")
    for column in ("template", "delay_ms"):
        labels = sorted({g["C3"][column] for g in groups})
        for label in labels:
            same = [g for g in groups if g["C3"][column] == label]
            yield from evaluate(same, "at42", f"{column}={label}")
            if column == "template":
                for delay in sorted({g["C3"]["delay_ms"] for g in same}):
                    cells = [g for g in same if g["C3"]["delay_ms"] == delay]
                    yield from evaluate(cells, "at42", f"{label}@{delay}")
                without = [g for g in groups if g["C3"][column] != label]
                if without:
                    yield from evaluate(without, "at42", f"omit={label}")


SIGNS = (
    "started",
    "finished",
    "full_window",
    "grasp",
    "lift",
    "carry",
    "carried_with_walk",
    "place_reached",
    "last_chain",
    "retouch",
    "at42",
    "measured_exit42",
    "delivered_exit42",
    "claim_made",
    "credible_claim",
    "chain_clean",
    "full_acceptance",
    "caller_received",
    "signed_success",
    "lost_held",
    "safety_stop",
    "violation",
    "collision",
    "floor_drop",
    "false_claim",
    "false_public",
    "unauthorized",
    "unresolved",
    "changed",
)
COSTS = (
    "observed_s",
    "path_m",
    "tcp_path_m",
    "commands_sent",
    "busy",
    "withdrawals",
    "regrasp",
    "recovery_decisions",
    "b_regrasp",
    "b_relift",
    "recontacts",
    "motion_driven",
    "ruled_wait",
    "wait_until_next_decision_ms",
    "ruled_release",
    "cost_s",
)


def summary(groups):
    result = {}
    for arm in ARMS:
        rows = [g[arm] for g in groups]
        n = len(rows)
        measures = {}
        for key in SIGNS:
            yes = sum(value(r.get(key)) for r in rows)
            unknown = sum(r.get(key) is None for r in rows)
            measures[key] = dict(
                yes=yes,
                no=n - yes - unknown,
                unknown=unknown,
                credit=yes / n,
                upper=(yes + unknown) / n,
                wilson=score_interval(yes, n),
            )
        s = measures["at42"]["yes"]
        z = measures["delivered_exit42"]["yes"]
        costs = {}
        for k in COSTS:
            xs = [v for r in rows if (v := r.get(k)) is not None]
            total = fsum(xs)
            costs[k] = dict(
                n=len(xs),
                observed_total=total,
                mean_observed=total / len(xs) if xs else None,
                per_delivery=total / s if s else None,
                per_delivery_with_exit=total / z if z else None,
            )
        result[arm] = dict(n=n, measures=measures, costs=costs)
    return result


def as_table(groups):
    result = summary(groups)
    for arm in ARMS:
        row = result[arm]
        yield dict(
            arm=arm,
            n=row["n"],
            **{
                key + suffix: obj[field]
                for key, obj in row["measures"].items()
                for field, suffix in (("yes", ""), ("unknown", "_NA"))
            },
            **{
                key + suffix: obj[field]
                for key, obj in row["costs"].items()
                for field, suffix in (("observed_total", "_sum"), ("per_delivery", "_per_delivery"))
            },
        )
