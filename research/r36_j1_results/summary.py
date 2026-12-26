"""Fixed-allocation descriptive statistics. Uses only public reduced records."""

from __future__ import annotations

import math
from collections import Counter, defaultdict

from .audit_io import ARMS, check

CONTRASTS = {
    "11-S": {"11": 1, "S": -1},
    "11-00": {"11": 1, "00": -1},
    "11-01": {"11": 1, "01": -1},
    "11-10": {"11": 1, "10": -1},
    "11-10-01+00": {"11": 1, "00": 1, "10": -1, "01": -1},
    "10-00": {"10": 1, "00": -1},
    "01-00": {"01": 1, "00": -1},
}
BINARY = (
    "started",
    "completed",
    "full_window",
    "grasp",
    "lift",
    "cross",
    "carry",
    "carried_with_walk",
    "b_support",
    "lost_held",
    "retouch",
    "last_chain",
    "at42",
    "credible_claim",
    "credible_and_delivered",
    "false_claim",
    "chain_clean",
    "published",
    "published_success",
    "full_acceptance",
    "caller_received",
    "ack_verified",
    "false_public",
    "safety_stop",
    "violation",
    "collision",
    "floor_drop",
    "unauthorized",
    "abort",
    "sealed_hold",
    "unresolved",
    "h2_change",
)
COSTS = (
    "path_m",
    "tcp_path_m",
    "wall_ms",
    "seal_ms",
    "recoveries",
    "recovery_actions",
    "regrasp",
    "b_regrasp",
    "b_relift",
    "recovery_path_m",
    "recovery_ms",
    "reposition",
    "cancels",
    "opens",
    "closes",
    "releases",
    "recontacts",
    "sent",
    "accepted",
    "busy",
    "withdrawn",
    "r1_veto",
    "discordant_votes",
    "would_veto_busy",
    "would_veto_accepted",
    "true_drives",
    "proxies",
    "withdrawal_to_next",
    "d2_waits",
    "d2_wait_gaps",
    "d2_early",
    "d2_calls",
    "d2_changes",
    "d3_calls",
    "d3_changes",
    "d3_hold",
    "fallback_calls",
    "selector_calls",
    "crossed_update",
    "actor_updates",
    "solve_updates",
)


def exact(w, losses):
    """One two-sided conditional test on discordant binary outcomes."""
    n = w + losses
    return min(1.0, math.ldexp(2.0 * sum(math.comb(n, j) for j in range(1 + min(w, losses))), -n))


def percentiles(groups):
    """Stratified empirical paired bootstrap, exact integer polynomial coefficients."""
    counts = [1]
    offset = n = 0
    for xs in groups:
        if not xs:
            continue
        n += len(xs)
        low = min(xs)
        span = max(xs) - low
        if span == 0:
            offset += sum(xs)
            continue
        # Resample the paired score of the whole block within its stratum.
        hist = Counter(x - low for x in xs)
        for _ in xs:
            out = [0] * (len(counts) + span)
            for k, a in hist.items():
                for j, b in enumerate(counts):
                    out[j + k] += a * b
            counts = out
            offset += low
    if not n:
        return None
    total = sum(counts)

    def threshold(part):
        r = part * total
        for k, weight in enumerate(counts):
            r -= 40 * weight
            if r <= 0:
                return (offset + k) / n
        raise ValueError("invalid bootstrap mass")

    return [threshold(1), threshold(39)]


def bin_upper(x, n, tail):
    if x == n:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(64):
        p = (lo + hi) / 2
        cdf = math.fsum(math.comb(n, j) * p**j * (1 - p) ** (n - j) for j in range(x + 1))
        if cdf > tail:
            lo = p
        else:
            hi = p
    return hi


def conservative(w, losses, n):
    """Supplementary simultaneous CP bounds for two multinomial cell rates.

    Only an independent identically distributed block model. Nondegenerate
    when the empirical bootstrap sees no observed discordance.
    """

    def low(x):
        return 1 - bin_upper(n - x, n, 0.0125)

    def high(x):
        return bin_upper(x, n, 0.0125)

    return [low(w) - high(losses), high(w) - low(losses)]


def matrix(rows):
    blocks = {}
    seen = set()
    for x in sorted(rows, key=lambda r: r["order"]):
        arm = x["arm"]
        b = blocks.setdefault(x["block_id"], {})
        check(x["run_id"] not in seen and arm not in b and arm in ARMS, "duplicate pairing")
        if b:
            prev = next(iter(b.values()))
            check(
                all(
                    x[k] == prev[k]
                    for k in ("template", "vision_seed", "stratum", "phase", "shift", "xr_added_ms")
                ),
                "unpaired inputs",
            )
        b[arm] = x
        seen.add(x["run_id"])
    check(
        len(blocks) == 32 and all(set(b) == set(ARMS) for b in blocks.values()), "incomplete grid"
    )
    return blocks


def totals(rows):
    n = len(rows)
    arms = {}
    wins = sum(x.get("at42") is True for x in rows)
    attempted = sum(x["started"] for x in rows)
    for key in BINARY:
        vals = [x.get(key) for x in rows]
        check(all(v is None or type(v) is bool for v in vals), "ambiguous outcome")
        count = vals.count(True)
        missing = vals.count(None)
        arms[key] = dict(
            yes=count,
            no=n - count - missing,
            missing=missing,
            credit=count / n,
            known_rate=count / (n - missing) if n > missing else None,
            bounds=[count / n, (count + missing) / n],
        )
    costs = {}
    for key in COSTS:
        vals = [r.get(key) for r in rows if r.get(key) is not None]
        check(
            all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in vals), "bad cost"
        )
        total = math.fsum(vals) if vals else None
        costs[key] = dict(
            observed=len(vals),
            sum=total,
            per_observed_delivery=total / wins if wins and len(vals) == attempted else None,
            per_assignment=total / n if len(vals) == n else None,
            per_delivery=total / wins if wins and len(vals) == n else None,
        )
    return dict(
        assigned=n, metrics=arms, costs=costs, statuses=dict(Counter(r["status"] for r in rows))
    )


def paired(blocks, label, field):
    weights = CONTRASTS[label]
    rows = []
    for block, b in blocks.items():
        terms = {a: b[a].get(field) for a in weights}
        check(all(type(v) is bool or v is None for v in terms.values()), "not a binary endpoint")
        credit = sum(weights[a] for a, x in terms.items() if x is True)
        left = sum(weights[a] for a, x in terms.items() if x is None and weights[a] < 0)
        right = sum(weights[a] for a, x in terms.items() if x is None and weights[a] > 0)
        known = all(x is not None for x in terms.values())
        rows.append(
            dict(
                block_id=block,
                template=b["11"]["template"],
                tier=b["11"]["stratum"],
                xr_added_ms=b["11"]["xr_added_ms"],
                endpoint=field,
                contrast=label,
                credit=credit,
                known=known,
                physical_delta=credit if known and field == "at42" else None,
                lo=credit + left,
                hi=credit + right,
            )
        )
    return rows


def estimate(rows):
    label = rows[0]["contrast"]
    key = rows[0]["endpoint"]
    binary = len(CONTRASTS[label]) == 2

    def score(items):
        if not items:
            return None
        by_stratum = defaultdict(list)
        for r in items:
            by_stratum[(r["tier"], r["xr_added_ms"])].append(r["credit"])
        n = len(items)
        win = [r["block_id"] for r in items if r["credit"] > 0]
        loss = [r["block_id"] for r in items if r["credit"] < 0]
        net = sum(r["credit"] for r in items)
        return dict(
            n=n,
            wins=len(win),
            losses=len(loss),
            ties=n - len(win) - len(loss),
            positive_blocks=win,
            negative_blocks=loss,
            net=net,
            delta=net / n,
            bootstrap95=percentiles(by_stratum.values()),
            mcnemar_exact=exact(len(win), len(loss)) if binary else None,
            iid_sensitivity95=conservative(len(win), len(loss), n) if binary else None,
            histogram=dict(sorted(Counter(x["credit"] for x in items).items())),
        )

    missing = [r["block_id"] for r in rows if not r["known"]]
    return dict(
        endpoint=key,
        contrast=label,
        credit=score(rows),
        complete=score([r for r in rows if r["known"]]),
        unknown_blocks=missing,
        bounds=[sum(x[k] for x in rows) / len(rows) for k in ("lo", "hi")],
    )


def summarize(rows):
    grid = matrix(rows)
    arms = {a: totals([b[a] for b in grid.values()]) for a in ARMS}
    endpoints = (
        "at42",
        "credible_claim",
        "full_acceptance",
        "ack_verified",
        "published",
        "caller_received",
        "grasp",
        "lift",
        "carry",
        "safety_stop",
        "collision",
    )
    stats = {}
    details = []
    strata = []
    for field in endpoints:
        stats[field] = {}
        for label in CONTRASTS:
            contrasts = paired(grid, label, field)
            stats[field][label] = estimate(contrasts)
            details.extend(contrasts)
            if field in ("at42", "full_acceptance"):
                for split in ("xr_added_ms", "template", "tier", "omit_template"):
                    for t in sorted({r[split.removeprefix("omit_")] for r in contrasts}):
                        sub = [
                            r
                            for r in contrasts
                            if ((r[split.removeprefix("omit_")] == t) != split.startswith("omit_"))
                        ]
                        delta = sum(r["credit"] for r in sub)
                        strata.append(
                            dict(
                                endpoint=field,
                                contrast=label,
                                split=split,
                                level=t,
                                n=len(sub),
                                known=sum(r["known"] for r in sub),
                                net=delta,
                                mean=delta / len(sub),
                                wins=sum(r["credit"] > 0 for r in sub),
                                losses=sum(r["credit"] < 0 for r in sub),
                                lo=sum(r["lo"] for r in sub) / len(sub),
                                hi=sum(r["hi"] for r in sub) / len(sub),
                            )
                        )
    return dict(arms=arms, statistics=stats), details, strata


def compare_official(summary, official):
    for a, values in summary["arms"].items():
        m = values["metrics"]["at42"]
        old = official["arms"][a]
        check(
            m["yes"] == old["successes"]
            and m["no"] == old["known_failures"]
            and m["missing"] == old["na"]
            and m["bounds"] == old["missing_bounds"],
            "arm count",
        )
    for ref in official["contrasts"]:
        calc = summary["statistics"]["at42"][ref["name"]]
        p = calc["credit"]
        check(
            all(p[k] == ref[k] for k in ("n", "wins", "ties", "losses", "net", "bootstrap95"))
            and p["delta"] == ref["difference"]
            and p["mcnemar_exact"] == ref["mcnemar_two_sided_unadjusted"]
            and calc["unknown_blocks"] == ref["blocks_with_na"]
            and calc["bounds"] == ref["missing_bounds"],
            "paired count",
        )
