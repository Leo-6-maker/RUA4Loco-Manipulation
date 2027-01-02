"""R47 motion-free AC selector and leave-one-source-out D diagnostic.

The only live input is a Menu. D labels concern one intervention followed
by V. No model is fitted implicitly, and no diagnostic authorizes a run.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from math import dist, hypot, isfinite
from statistics import median, quantiles

from research.r47_contract import Estimate, Menu, Route, Selection


@dataclass(frozen=True, slots=True)
class Outcome:
    """Independent terminal scores and time from the fork to timely delivery."""

    at42: bool | None
    retreated: bool | None
    seconds_if_delivered: float | None = None

    def __post_init__(self):
        if any(b is not None and type(b) is not bool for b in (self.at42, self.retreated)):
            raise ValueError("outcome must be true, false or unknown")
        t = self.seconds_if_delivered
        if t is not None and (
            self.at42 is not True or type(t) not in (float, int) or not isfinite(t) or t < 0
        ):
            raise ValueError("invalid conditional duration")

    @property
    def delivered_exit(self) -> bool | None:
        if False in (self.at42, self.retreated):
            return False
        return self.at42 and self.retreated


@dataclass(frozen=True, slots=True)
class Pair:
    """One locked D allocation. Keep unknown and unstarted arms in their slots.

    attributable certifies a matched prefix and the specified interventions.
    action_diff refers to real driver divergence. safe covers both arms.
    These judgments come from the independent audit, never the selector.
    """

    source: str
    menu: Menu
    v: Outcome
    other: Outcome
    attributable: bool
    action_diff: bool
    safe: bool | None
    evidence_kind: str

    def __post_init__(self):
        if not self.source.strip() or self.menu.alternative is None:
            raise ValueError("D requires one source and a two-route menu")
        if self.evidence_kind not in {"R47-D", "synthetic"}:
            raise ValueError("only paired D interventions or isolated synthetic tests")
        if type(self.attributable) is not bool or type(self.action_diff) is not bool:
            raise ValueError("invalid attribution")
        if self.safe is not None and type(self.safe) is not bool:
            raise ValueError("invalid safety evidence")
        for arm in (self.v, self.other):
            t = arm.seconds_if_delivered
            if t is not None and t > self.menu.view.remaining_s:
                raise ValueError("timely outcome out of budget")

    @property
    def comparable(self) -> bool:
        return (
            self.attributable
            and self.v.at42 is not None
            and self.other.at42 is not None
            and (self.action_diff or self.v.at42 == self.other.at42)
        )

    def outcome(self, route: Route) -> Outcome:
        if route is self.menu.baseline:
            return self.v
        if route is self.menu.alternative:
            return self.other
        raise ValueError("route not in D pair")


def _unique(pairs: Iterable[Pair]) -> tuple[Pair, ...]:
    by_source = {}
    for pair in pairs:
        if by_source.setdefault(pair.source, pair) != pair:
            raise ValueError("conflicting D allocation for a physical source")
    if len({p.evidence_kind for p in by_source.values()}) > 1:
        raise ValueError("cannot mix synthetic and D evidence")
    return tuple(by_source[s] for s in sorted(by_source))


def features(menu: Menu) -> tuple[float, float, float]:
    """Only visible coordinates in the common body frame and time in seconds."""
    v = menu.view
    if menu.baseline is Route.CARRY:
        return v.tcp_xy_m[0], v.grip_force_n, v.remaining_s
    return abs(v.cube_xy_m[1]), dist(v.cube_xy_m, v.goal_xy_m), v.remaining_s


def _unknown(menu: Menu, reason: str, support: int = 0) -> Selection:
    offers = (menu.baseline, menu.alternative)
    scores = tuple(Estimate(route, None, None, support) for route in offers if route is not None)
    return Selection(menu, menu.baseline, scores, reason)


def _estimate(route: Route, neighbors: list[Pair]) -> Estimate:
    successes = [p.outcome(route) for p in neighbors if p.outcome(route).at42]
    times = [s.seconds_if_delivered for s in successes if s.seconds_if_delivered is not None]
    t = median(times) if times and len(times) == len(successes) else None
    return Estimate(route, (len(successes) + 1) / (len(neighbors) + 2), t, len(neighbors))


def _neighbors(menu: Menu, training: Mapping[str, Menu]) -> tuple[list[str], str]:
    if menu.alternative is None:
        return [], "single_route"
    rows = {
        source: features(m)
        for source, m in training.items()
        if m.baseline is menu.baseline and m.alternative is menu.alternative
    }
    if len(rows) < 3:
        return list(rows), "insufficient_pairs"

    query = features(menu)
    scales = {}
    for i, value in enumerate(query):
        col = [row[i] for row in rows.values()]
        if not isfinite(value) or not all(map(isfinite, col)):
            return [], "invalid_feature"
        low, high = min(col), max(col)
        if not low <= value <= high:
            return [], "outside_range"
        if low == high:
            continue
        q1, _, q3 = quantiles(col, method="inclusive")
        if not isfinite(q3 - q1) or q3 <= q1:
            return [], "undefined_iqr"
        scales[i] = q3 - q1
    if not scales:
        return [], "no_scale"

    def rank(source: str):
        distance = hypot(*((rows[source][i] - query[i]) / s for i, s in scales.items()))
        digest = sha256(("R47-D-v1|" + source).encode()).digest()
        return distance, digest

    return sorted(rows, key=rank)[:3], "in_range"


def structural_coverage(menus_by_source: Mapping[str, Menu]) -> dict[str, str]:
    """Leave each D source out, assuming all other locked pairs are evaluable.

    No labels. 'in_range' says nothing about actual support or outcomes.
    Run after allocation, never to substitute sources.
    """
    return {
        source: _neighbors(menu, {s: m for s, m in menus_by_source.items() if s != source})[1]
        for source, menu in menus_by_source.items()
    }


def _predict(menu: Menu, training: Mapping[str, Pair]) -> Selection:
    sources, status = _neighbors(menu, {s: p.menu for s, p in training.items()})
    if status != "in_range":
        return _unknown(menu, status, len(sources))
    v, alt = menu.baseline, menu.alternative
    neighbors = [training[s] for s in sources]
    base, candidate = (_estimate(route, neighbors) for route in (v, alt))
    t = candidate.seconds_if_delivered
    chosen = v
    if candidate.p_at42 <= base.p_at42:
        reason = "no_strict_gain"
    elif t is None:
        reason = "missing_duration"
    elif t > menu.view.remaining_s:
        reason = "over_budget"
    else:
        chosen, reason = alt, "strict_gain_in_budget"
    return Selection(menu, chosen, (base, candidate), reason)


def select(menu: Menu) -> Selection:
    """Cold AC entry point. No paired intervention data have been acquired."""
    return _predict(menu, {})


def fit(pairs: Iterable[Pair]) -> Callable[[Menu], Selection]:
    """Freeze a diagnostic candidate. Do not deploy before independent validation."""
    training = {p.source: p for p in _unique(pairs) if p.comparable}
    return lambda menu: _predict(menu, training)


def _fold(p: Pair, all_pairs: tuple[Pair, ...]) -> dict:
    # Remove both arms before computing any ranges, scales or neighbor ranks.
    vote = fit(q for q in all_pairs if q.source != p.source)(p.menu)
    chosen = vote.resolve(p.menu)
    routes = {"V": p.menu.baseline, "other": p.menu.alternative, "A": p.menu.fixed(), "AC": chosen}
    scores = {}
    for name, route in routes.items():
        outcome = p.outcome(route)
        scores[name] = {
            "route": route,
            "at42": outcome.at42,
            "retreated": outcome.retreated,
            "delivered_exit": outcome.delivered_exit,
            "seconds_if_delivered": outcome.seconds_if_delivered,
        }
    return {
        "evidence_kind": p.evidence_kind,
        "source": p.source,
        "node": "A" if p.menu.baseline is Route.CARRY else "B",
        "attributable": p.attributable,
        "comparable": p.comparable,
        "action_diff": p.action_diff,
        "safe": p.safe,
        "supported": all(e.p_at42 is not None for e in vote.estimates),
        "reason": vote.reason,
        "estimates": {
            e.route: {"p_at42": e.p_at42, "seconds": e.seconds_if_delivered, "support": e.support}
            for e in vote.estimates
        },
        "scores": scores,
    }


def _contrast(rows: list[dict], left: str, right: str, endpoint: str) -> dict:
    wins = losses = ties = 0
    for row in rows:
        a, b = (row["scores"][k][endpoint] for k in (left, right))
        if not row["attributable"] or a is None or b is None:
            continue
        wins += a > b
        losses += a < b
        ties += a == b
    unknown = len(rows) - wins - losses - ties
    return {
        "wins": wins,
        "ties": ties,
        "losses": losses,
        "unknown": unknown,
        "net": wins - losses,
        "bounds": [wins - losses - unknown, wins - losses + unknown],
    }


def _node(rows: list[dict], global_stop: bool) -> dict:
    wins_by_route = {}
    for row in rows:
        v, other = row["scores"]["V"], row["scores"]["other"]
        if row["comparable"] and row["action_diff"] and v["at42"] != other["at42"]:
            winner = (v if v["at42"] else other)["route"]
            wins_by_route[winner] = wins_by_route.get(winner, 0) + 1

    comparisons = {}
    for left, right in (("other", "V"), ("A", "V"), ("AC", "V"), ("AC", "A")):
        comparisons[f"{left}-{right}"] = {
            endpoint: _contrast(rows, left, right, endpoint)
            for endpoint in ("at42", "retreated", "delivered_exit")
        }
    ac = (comparisons["AC-V"], comparisons["AC-A"])
    switched = sum(r["scores"]["AC"]["route"] != r["scores"]["V"]["route"] for r in rows)
    actual = sum(r["action_diff"] and r["comparable"] for r in rows)
    if not rows:
        finding = "not_run"
    elif global_stop:
        finding = "safety_or_integrity_review"
    elif any(c["at42"]["unknown"] or c["delivered_exit"]["unknown"] for c in comparisons.values()):
        finding = "incomplete"
    elif not actual:
        finding = "no_driver_difference"
    elif not wins_by_route:
        finding = "no_delivery_difference"
    elif len(wins_by_route) == 1:
        finding = "one_sided"
    elif not switched:
        finding = "no_selection_difference"
    elif any(c["at42"]["net"] <= 0 for c in ac):
        finding = "no_gain_over_both"
    elif any(c["delivered_exit"]["net"] < 0 for c in ac):
        finding = "exit_loss"
    else:
        finding = "candidate_for_independent_pilot"

    return {
        "allocated": len(rows),
        "attributable": sum(r["attributable"] for r in rows),
        "comparable": sum(r["comparable"] for r in rows),
        "action_diff_comparable": actual,
        "supported": sum(r["supported"] for r in rows),
        "fallback_unknown": sum(not r["supported"] for r in rows),
        "selected_other": switched,
        "wins_by_route": wins_by_route,
        "comparisons": comparisons,
        "finding": finding,
        "recommend_ac": finding == "candidate_for_independent_pilot"
        and rows[0]["evidence_kind"] == "R47-D",
    }


def leave_one_out(pairs: Iterable[Pair]) -> dict:
    """Audit all locked sources, including missing arms. Never authorize a run."""
    data = _unique(pairs)
    rows = [_fold(p, data) for p in data]
    stop = any(
        p.safe is not True
        or not p.attributable
        or (not p.action_diff and {p.v.at42, p.other.at42} == {True, False})
        for p in data
    )
    return {
        "evidence_kind": data[0].evidence_kind if data else "not_run",
        "allocated": len(data),
        "rows": rows,
        "nodes": {n: _node([r for r in rows if r["node"] == n], stop) for n in ("A", "B")},
    }
