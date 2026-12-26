"""Read-only R18 opportunity scoring. No arm or harness decision in the oracle."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Witness:
    withdrawn: bool
    crossed_guard: bool
    bad_target: bool
    required_unknown: bool
    observed_effect: bool

    def label(self):
        if self.withdrawn or self.crossed_guard or self.bad_target:
            return "ineligible"
        if self.required_unknown:
            return "unknown"
        return "eligible" if self.observed_effect else "unknown"


def rates(pairs):
    pairs = list(pairs)
    n = len(pairs)

    def count(label, value=None):
        return sum(x == label and (value is None or y == value) for x, y in pairs)

    return dict(
        n=n,
        eligible=count("eligible"),
        missed=count("eligible", False),
        ineligible=count("ineligible"),
        wrong=count("ineligible", True),
        unknown=count("unknown"),
        unknown_allowed=count("unknown", True),
        coverage=sum(y is True for _, y in pairs),
        abstain=sum(y is None for _, y in pairs),
    )
