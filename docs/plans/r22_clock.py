"""Read-only paired Linux clock sampling. Not a controller, sync test or safety gate."""

import argparse
import json
import time
from pathlib import Path


def sample():
    a = time.monotonic_ns()
    r = time.clock_gettime_ns(time.CLOCK_REALTIME)
    b = time.monotonic_ns()
    return {"m0_ns": a, "real_ns": r, "m1_ns": b}


def summarize(rows):
    previous = None
    count = 0
    width = gap = forward = backward = 0
    first = last = 0
    for row in rows:
        a, r, b = [row[key] for key in ("m0_ns", "real_ns", "m1_ns")]
        if not all(type(x) is int for x in (a, r, b)) or not 0 <= a <= b or r <= 0:
            raise ValueError("expected ordered integer nanoseconds")
        lo, hi = r - b, r - a
        if previous is None:
            first = b
        else:
            prior_lo, prior_hi, prior_a, prior_b = previous
            if a < prior_b:
                raise ValueError("overlap, replay disorder or boot change")
            gap = max(gap, b - prior_a)
            forward = max(forward, lo - prior_hi)
            backward = max(backward, prior_lo - hi)
        width = max(width, b - a)
        previous = (lo, hi, a, b)
        last = a
        count += 1
    if count < 2:
        raise ValueError("at least two bracketed readings required")
    return {
        "scope": "observations_only",
        "count": count,
        "span_lower_ns": last - first,
        "max_bracket_ns": width,
        "max_read_gap_upper_ns": gap,
        "largest_adjacent_backward_lower_ns": backward,
        "largest_adjacent_forward_lower_ns": forward,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--read", type=Path, help="JSONL containing bracketed readings")
    mode.add_argument("--record", type=Path, help="Create a new file, never replace a trace")
    cli.add_argument("--seconds", type=int, default=15)
    cli.add_argument("--period-ms", type=int, default=10)
    args = cli.parse_args()
    if not (1 <= args.seconds <= 600 and 1 <= args.period_ms <= 100):
        cli.error("expected 1..600 seconds and a 1..100 ms sample period")
    try:
        if args.read:
            with args.read.open(encoding="utf-8") as stream:
                result = summarize(json.loads(line) for line in stream)
        else:
            with args.record.open("x", encoding="utf-8") as output:

                def capture():
                    start = time.monotonic_ns()
                    while True:
                        row = sample()
                        output.write(json.dumps(row) + "\n")
                        yield row
                        if row["m0_ns"] - start >= args.seconds * 10**9:
                            break
                        time.sleep(args.period_ms / 1000)

                result = summarize(capture())
        print(json.dumps(result))
    except (KeyError, TypeError, ValueError, OSError) as error:
        cli.error(str(error))


if __name__ == "__main__":
    main()
