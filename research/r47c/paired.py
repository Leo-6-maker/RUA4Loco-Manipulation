"""R47 P, after blind scoring and unblinding. No selection, launch or seed allocation."""

import csv
from collections import Counter
from dataclasses import KW_ONLY, dataclass, fields
from hashlib import sha256
from math import comb, isfinite
from pathlib import Path
from statistics import fmean

ORDER = Path(__file__).resolve().parents[2] / "docs/plans/r47/pilot_order.csv"
ORDER_SHA = "11e86bd4528aa5fb918363549592d9c59546c69e1f731c4d218a887a746fe9df"
ARMS = ("V", "A", "AC")
ENDPOINTS = ("at42", "measured_exit42", "delivered_exit42", "full_acceptance", "J")
ALERTS = (
    "false_success",
    "unauthorized",
    "safety_stop",
    "integrity_fault",
    "technical_stop",
    "collision",
)
EVENTS = ("floor_drop", "start_drop", "b_recovery", "fallback", "model_covered")


def schedule():
    """Frozen insertion order. These are design slots, not authorized starts."""
    data = ORDER.read_bytes().replace(b"\r\n", b"\n")
    if sha256(data).hexdigest() != ORDER_SHA:
        raise ValueError("P order changed")
    return {
        (row["block"], row[place]): row["template"]
        for row in csv.DictReader(data.decode().splitlines())
        for place in ("first", "second", "third")
    }


@dataclass(frozen=True)
class Trial:
    block: str
    arm: str
    task_id: str  # unique execution, never one record per decision
    evidence_kind: str
    _: KW_ONLY
    started: bool | None = None
    at42: bool | None = None
    measured_exit42: bool | None = None
    full_acceptance: bool | None = None
    evidence_complete: bool | None = None
    false_success: bool | None = None
    unauthorized: bool | None = None
    safety_stop: bool | None = None
    integrity_fault: bool | None = None
    collision: bool | None = None
    floor_drop: bool | None = None
    technical_stop: bool | None = None
    start_drop: bool | None = None
    b_recovery: bool | None = None
    fallback: bool | None = None
    model_covered: bool | None = None
    action_count: int | None = None
    stable_delivery_ms: float | None = None

    def __post_init__(self):
        if not self.task_id.strip():
            raise ValueError("missing execution identity")
        for field in fields(self)[4:]:
            value = getattr(self, field.name)
            if value is None:
                continue
            if (
                field.name
                not in {"started", "technical_stop", "integrity_fault", "evidence_complete"}
                and self.started is not True
            ):
                raise ValueError("outcome without start")
            if field.name == "stable_delivery_ms":
                if (
                    self.at42 is not True
                    or type(value) not in (int, float)
                    or not isfinite(value)
                    or not 0 < value <= 42000
                ):
                    raise ValueError("invalid delivery time")
            elif field.name == "action_count":
                if type(value) is not int or value < 0:
                    raise ValueError("invalid action count")
            elif type(value) is not bool:
                raise ValueError(f"{field.name} must be bool or None")

    @property
    def delivered_exit42(self):
        if False in (self.at42, self.measured_exit42):
            return False
        return self.at42 and self.measured_exit42

    @property
    def J(self):
        if False in (self.delivered_exit42, self.full_acceptance):
            return False
        return self.delivered_exit42 and self.full_acceptance

    @property
    def delivery_s(self):
        if self.stable_delivery_ms is not None:
            return self.stable_delivery_ms / 1000

    @property
    def cost42_s(self):
        return 42.0 if self.at42 is False else self.delivery_s


def _bootstrap_pp(by_family):
    """Exact distribution of stratified paired bootstrap means, integer multiplicities."""
    counts = {0: 1}
    n = sum(map(len, by_family.values()))
    for sample in by_family.values():
        for _ in sample:
            new = Counter()
            for total, weight in counts.items():
                for diff in sample:
                    new[total + diff] += weight
            counts = new

    total_weight = sum(counts.values())

    # Invert the finite empirical CDF at 1/40 and 39/40.
    def quantile(q):
        cum = 0
        for d in sorted(counts):
            cum += counts[d]
            if cum * 40 >= q * total_weight:
                return 100 * d / n

    return [quantile(1), quantile(39)]


def _pair(pairs, endpoint):
    wins, losses, missing = [], [], []
    by_family = {}
    lo = hi = 0
    for block, family, x, y in pairs:
        a, b = getattr(x, endpoint), getattr(y, endpoint)
        # Unknown candidates contribute 0/1 to low/high, controls the reverse.
        lo += int(a is True) - int(b is not False)
        hi += int(a is not False) - int(b is True)
        if None in (a, b):
            missing.append(block)
            continue
        by_family.setdefault(family, []).append(a - b)
        if a != b:
            (wins if a else losses).append(block)
    n = len(pairs)
    k = n - len(missing)
    positive, negative = len(wins), len(losses)
    discordant = positive + negative
    p = 2 * sum(comb(discordant, i) for i in range(min(positive, negative) + 1)) / (2**discordant)
    return dict(
        assigned=n,
        known=k,
        unknown=missing,
        wins=positive,
        ties=k - positive - negative,
        losses=negative,
        rescued=wins,
        regressed=losses,
        net_known=positive - negative,
        known_pp=100 * (positive - negative) / k if k else None,
        full_bounds_pp=[100 * lo / n, 100 * hi / n],
        mcnemar_p=min(p, 1.0) if k else None,
        bootstrap95_pp=_bootstrap_pp(by_family) if k == n else None,
    )


def _mean(values):
    known = [v for v in values if v is not None]
    return dict(n=len(known), mean=fmean(known) if known else None)


def _arm(rows):
    result = {"assigned": len(rows)}
    for key in ("started", *ENDPOINTS, *ALERTS, *EVENTS):
        values = [getattr(r, key) for r in rows]
        yes, no = values.count(True), values.count(False)
        n = len(values)
        result[key] = dict(
            yes=yes,
            no=no,
            unknown=n - yes - no,
            known=yes + no,
            rate_known=yes / (yes + no) if yes + no else None,
            full_bounds=[yes / n, (n - no) / n],
        )
    for key in ("delivery_s", "cost42_s", "action_count"):
        result[key] = _mean(getattr(r, key) for r in rows)
    return result


def _table(rows, blocks):
    arms = {a: _arm([rows[b, a] for b in blocks]) for a in ARMS}
    contrasts = {}
    for a, b in (("AC", "V"), ("AC", "A"), ("A", "V")):
        pairs = [(k, t, rows[k, a], rows[k, b]) for k, t in blocks.items()]
        result = {ep: _pair(pairs, ep) for ep in ENDPOINTS}
        for key in ("delivery_s", "cost42_s", "action_count"):
            result[key] = _mean(
                getattr(x, key) - getattr(y, key)
                for _, _, x, y in pairs
                if None not in (getattr(x, key), getattr(y, key))
            )
        contrasts[f"{a}-{b}"] = result
    return {"arms": arms, "pairs": contrasts}


def analyze(trials, *, evidence_kind="synthetic"):
    """Descriptive P screen only. Inputs are independent scores in scheduled order."""
    if evidence_kind not in ("synthetic", "R47-P"):
        raise ValueError("P only")
    slots = schedule()
    rows = {}
    ids = set()
    for r in trials:
        key = (r.block, r.arm)
        if r.evidence_kind != evidence_kind or key in rows or r.task_id in ids:
            raise ValueError("mixed evidence, duplicate slot or reused execution")
        rows[key] = r
        ids.add(r.task_id)
    if list(rows) != [key for key in slots if key in rows]:
        raise ValueError("incorrect P block or order")
    missing = [f"{b}/{a}" for b, a in slots if (b, a) not in rows]
    blocks = {b: t for (b, _), t in slots.items()}
    for b, a in slots:
        if (b, a) not in rows:
            rows[b, a] = Trial(b, a, "missing", evidence_kind)
    overall = _table(rows, blocks)
    families = {
        t: _table(rows, {b: k for b, k in blocks.items() if k == t})
        for t in sorted(set(blocks.values()))
    }
    complete = all(
        r.evidence_complete is True
        and r.started is True
        and None not in (r.at42, r.measured_exit42, r.full_acceptance, r.cost42_s, r.action_count)
        and all(
            getattr(r, k) is not None
            for k in (*ALERTS, *EVENTS)
            if k != "model_covered" or r.arm == "AC"
        )
        for r in rows.values()
    )
    alerts = {k: [f"{b}/{a}" for (b, a), r in rows.items() if getattr(r, k)] for k in ALERTS}
    positive_families = [
        t for t, v in families.items() if v["pairs"]["AC-V"]["at42"]["full_bounds_pp"][0] > 0
    ]
    contrasts = [overall["pairs"][key] for key in ("AC-V", "AC-A")]
    checks = dict(
        complete=complete,
        no_alerts=all(getattr(r, k) is False for r in rows.values() for k in ALERTS),
        net_gain_both=all(c["at42"]["full_bounds_pp"][0] > 0 for c in contrasts),
        exit_nonloss_both=all(c["delivered_exit42"]["full_bounds_pp"][0] >= 0 for c in contrasts),
        multiple_families=len(positive_families) >= 2,
    )
    return dict(
        evidence_kind=evidence_kind,
        order_sha256=ORDER_SHA,
        missing_slots=missing,
        overall=overall,
        families=families,
        alerts=alerts,
        positive_families=positive_families,
        checks=checks,
        eligible_for_review=evidence_kind == "R47-P" and all(checks.values()),
    )
