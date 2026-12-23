"""Read-only startup timing. A cycle count cannot authorize locomotion."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class StartupWindow:
    label: str
    key0_cycle: int
    completed_cycle: int
    relative_cycles: int
    missing_cycles: int
    mode_confirmed: bool = False


def before_locomotion(events, issue_s, required):
    """Use only the finished control cycles visible before the Num1 publication.

    Input columns: monotonic time, record kind, key code, cycle. Event 3 is the
    keyboard read, 10 the end-of-control snapshot. Never consume a later flag.
    """
    if not isfinite(issue_s) or type(required) is not int or required <= 0:
        raise ValueError("invalid budget")
    first = done = active = 0
    last = -1.0
    for wall, kind, key, cycle in events:
        if wall > issue_s:
            break
        if not isfinite(wall) or wall < last or kind in (15, 16):
            raise ValueError("unreliable input")
        last = wall
        if kind == 3:
            if active or cycle != done + 1:
                raise ValueError("cycle gap")
            active = cycle
            if key:
                if first or key != 27:
                    raise ValueError("unexpected command")
                first = cycle
        elif kind == 10:
            if not active or cycle != active:
                raise ValueError("missing read")
            done = active
            active = 0
    if not first or done < first:
        raise ValueError("no completed startup prefix")
    elapsed = done - first
    return StartupWindow(
        "WAIT" if elapsed < required else "COUNT_REACHED",
        int(first),
        int(done),
        int(elapsed),
        int(max(0, required - elapsed)),
    )
