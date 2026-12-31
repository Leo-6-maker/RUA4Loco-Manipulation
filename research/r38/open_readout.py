"""Conditional action-level evidence for an opening that was actually delayed."""

from math import dist

from research.r37.records import check


def confirm(left, right):
    r = left["row"]
    if r["disposition"] != "pending_open_pair":
        return
    fork = left["fork"]
    event = fork["visible"]["trigger"]["event"]
    r["disposition"] = "unmatched_open"

    # Same number in the grasp history, same station and natural H1 transition.
    # An earlier timing difference in another grasp cannot substitute.
    def natural(case):
        return [t for t, p in case["record"]["policy"]["trace"] if p == "RELEASE"]

    one, two = natural(left), natural(right)
    check(event in one, "not a committed release")
    i = one.index(event)
    if i >= len(two):
        return

    def matched(case, ticks):
        # A mid-carry drop can add an A-station open before the first placement.
        # Anchor on the accepted RELEASE command, never on a raw grip index.
        end = ticks[i + 1] if i + 1 < len(ticks) else 4200
        op = next(
            (
                c
                for c in case["cmds"]
                if c["phase"] == "RELEASE"
                and c["op"] == "grip"
                and c["payload"][0] >= 0.035
                and c["accepted"]
                and ticks[i] < c["rx_tick"] < end
            ),
            None,
        )
        if not op:
            return None
        return next((x for x in case["attempts"] if x["open_ms"] == 10 * op["rx_tick"]), None)

    a, b = matched(left, one), matched(right, two)
    if (
        not a
        or not b
        or a["station"] != b["station"]
        or not any(
            x["tick"] == two[i] and x["default"] == "RELEASE" and x["action"] == "KEEP"
            for x in right["record"]["choices"]
        )
        or a["open_ms"] is None
        or b["open_ms"] is None
        or a["open_ms"] != r["next_proxy_ms"]
    ):
        return
    lag_a = a["open_ms"] - 10 * event
    lag_b = b["open_ms"] - 10 * two[i]
    if min(lag_a, lag_b) <= 0:
        return
    data = dict(
        candidate_event=event,
        ref_event=two[i],
        candidate_open_ms=a["open_ms"],
        ref_open_ms=b["open_ms"],
        candidate_latency_ms=lag_a,
        ref_latency_ms=lag_b,
        candidate_detach_ms=a["detach_ms"],
        ref_detach_ms=b["detach_ms"],
    )
    fork["event_comparison"] = data
    r.update(
        open_latency_delta_ms=lag_a - lag_b,
        open_attempt=a["attempt"],
        disposition="incomplete_open",
    )
    if any(x["detach_ms"] is None or x["jaw_motion_mm"] <= 0 for x in (a, b)):
        return
    v, w = a["open_to_detach_mm"], b["open_to_detach_mm"]
    mm = dist(v, w)
    data.update(vector_difference_mm=mm, candidate_mm=v, reference_mm=w)
    r.update(detach_delta_mm=mm, disposition="timing_only" if lag_a != lag_b else "same_timing")
    if lag_a > lag_b and mm >= 1:
        r.update(disposition="delayed_open_motion", sustained=True, real_effect_ms=a["detach_ms"])
