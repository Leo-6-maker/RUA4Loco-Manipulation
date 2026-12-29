"""Third implementation of key physical metrics from exported predicate runs.

Integer bit m is measured frame m, 2 ms each. No dependency on the run,
the scoring code used at execution, the candidate, numpy or reported grades.
"""

from math import ceil, isfinite

from .records import check


def interval(a, b):
    return 0 if b <= a else (1 << b) - (1 << a)


def decode(spans, n):
    before = -1
    bits = 0
    for a, b in spans:
        check(type(a) is int and type(b) is int and 0 <= a < b <= n and before < a, "invalid mask")
        bits |= interval(a, b)
        before = b
    return bits


def first_bit(bits):
    return (bits & -bits).bit_length() - 1 if bits else None


def first_run(bits, count):
    # A run of length r begins wherever r adjacent right shifts all agree.
    ok = bits
    for i in range(1, count):
        ok &= bits >> i
    return first_bit(ok)


def safety(p):
    s = p["safety"]
    nums = [s[k] for k in ("min_m", "max_m", "max_tilt", "peak_solve_ms")]
    check(all(map(isfinite, nums)) and nums[0] <= nums[1], "nonphysical safety evidence")
    breach = bool(
        s["collision"]
        or s["floor"]
        or s["feet"]
        or s["stop"]
        or nums[0] <= 0.16
        or nums[1] >= 0.5
        or nums[2] > 28
        or nums[3] > 100
    )
    check(breach == (s["first"] is not None), "conflicting safety witness")
    certain = p["ended"] and p["n"] == 21000
    return False if breach or s["exit"] == 2 else True if certain else None


def withdraw(p, opened, chain, safe):
    n = p["n"]
    full = n == 21000 and p["ended"]
    passed = False if full or safe is False else None
    early = rise = tail = None
    if opened is not None:
        x = next(s for s in p["exits"] if s["opened"] == opened)
        moves = x["moves"]
        bound = n
        ups = []
        prev = opened
        for k, op, z, dur in moves:
            check(prev < k < n and isfinite(z) and isfinite(dur), "impossible phase")
            prev = k
            if op != "submit" or z <= 0:
                bound = k
                break
            ups.append([k, k + ceil(dur * 500 - 1e-7)])
        if ups:
            start = ups[0][0]
            end = min(bound, ups[-1][1])
            hits = decode(x["geometric_spans"], n)
            rise = first_run(hits & interval(start, end), 25)
            early = True if rise is not None else False if full or end < n else None
            if full:
                final = interval(20900, 21000)
                tail = (hits & final) == final
                passed = bool(safe and chain and early and tail)
        elif full:
            early = False
    return dict(
        measured_exit42=passed,
        retract_phase_exit=early,
        exit_confirmed_ms=(rise + 25) * 2 if rise is not None else None,
        tail_clear=tail,
    )


def compute(p, template, tick):
    n = p["n"]
    check(type(n) is int and 0 < n <= 21000 and type(p["ended"]) is bool, "bad span")
    safe = safety(p)
    masks = {k: decode(p[k], n) for k in ("contact", "both", "high", "free", "b", "align", "slow")}
    c = masks["contact"]
    both = masks["both"]
    check(not (both & ~c) and not (masks["b"] & masks["free"]), "contradictory physical masks")
    lifts = both & masks["high"] & masks["free"]
    previous = -1
    attempts = []
    for i, width in p["grip"]:
        check(previous < i < n and 0 <= width <= 0.044, "impossible jaw record")
        previous = i
        if width < 0.020 and (not attempts or attempts[-1][1] is not None):
            attempts.append([i, None])
        elif width >= 0.035 and attempts and attempts[-1][1] is None:
            attempts[-1][1] = i
    runs = []
    chain = 0
    for ix, (a, o) in enumerate(attempts):
        stop = attempts[ix + 1][0] if ix + 1 < len(attempts) else n
        segment = interval(a, o if o is not None else stop)
        dual = first_bit(both & segment)
        available = lifts & segment
        last = available.bit_length() - 1 if available else None
        detached = first_bit(interval(o + 1, stop) & ~c) if o is not None and c & (1 << o) else None
        valid = detached is not None and last is not None and not (interval(last, o) & ~c)
        returns = c & ~(c << 1) & interval(detached, stop) if detached is not None else 0
        if valid:
            chain |= interval(detached, stop)
        runs.append(
            dict(
                close=a,
                open=o,
                dual=dual,
                lift=first_bit(available),
                last=last,
                detach=detached,
                valid=valid,
                passive=returns.bit_count(),
            )
        )
    last = runs[-1] if runs else {}
    qualified = chain & masks["b"] & ~c & masks["align"] & masks["slow"]
    final = interval(20900, 21000)
    achieved = n == 21000 and (qualified & final) == final
    success = achieved if safe is True else safe
    exit_row = withdraw(p, last.get("open"), last.get("valid", False), safe)
    exited = exit_row["measured_exit42"]
    credible = False
    claim_window = None
    if tick is not None:
        check(type(tick) is int and 0 <= tick <= 4200, "invalid claim tick")
        end = tick * 5
        low = end - 100
        previous_target = template == "F4" and end < 5300 < n
        cross = template == "F4" and low < 5300 <= end
        bad = p["safety"]["first"]
        if end <= n:
            claim_window = (
                low >= 0
                and not cross
                and (bad is None or bad >= end)
                and (qualified & interval(low, end)) == interval(low, end)
            )
        credible = False if previous_target else claim_window

    def instant(key):
        return next((x[key] * 2 for x in runs if x[key] is not None), None)

    result = dict(
        at42=success,
        safe=safe,
        **exit_row,
        delivered_exit42=exited if exited is not True else success,
        physical_window_42=achieved if n == 21000 else None,
        last_chain=last.get("valid", False),
        closes=len(runs),
        opens=sum(x["open"] is not None for x in runs),
        last_open_ms=2 * last["open"] if last.get("open") is not None else None,
        releases=sum(x["valid"] for x in runs),
        recontacts=sum(x["passive"] for x in runs),
        grasp_ms=instant("dual"),
        lift_ms=instant("lift"),
        claim_window=claim_window,
        credible_claim=credible,
    )
    for key, bits in (
        ("chain", chain),
        ("support", masks["b"]),
        ("speed", masks["slow"]),
        ("pad", ~c),
        ("position", masks["align"]),
    ):
        result["bad_" + key] = 100 - (final & bits).bit_count() if n == 21000 else None
    return result, runs
