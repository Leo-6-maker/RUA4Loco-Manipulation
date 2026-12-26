"""Offline replay of the original R17/R21 check, with a non-actuating stop sink.

Invoke only in a separate offline process. The original clock callables are replaced
in that process for the duration of an individual capture and then restored.
"""

from unittest.mock import patch

import r17_feed as original


def replay(rows, epoch, alive):
    trips = [i for i, row in enumerate(rows) if row["event"] == "TRIP"]
    if len(trips) != 1 or trips[0] == 0 or "ages" not in rows[trips[0] - 1]:
        raise ValueError("expected a single recorded check followed by a latched trip")
    requests = []
    polls = []
    samples = {}
    output = []
    trip = rows[trips[0]]

    def poll():
        polls.append(at)
        return alive(at)

    def get_mono():
        if i > trips[0]:
            return at  # a later commit can be observed after the latch
        if requests:
            return trip["request_return"]
        if guard.failure:
            return trip["ns"]
        return at

    guard = original.Guard(epoch, lambda: requests.append(at), poll)
    with patch.object(original, "clock", get_mono), patch.object(original, "wall", lambda: real):
        for i, row in enumerate(rows):
            kind = row["event"]
            at = row["ns"]
            if kind == "COMMIT":
                previous = {
                    k: v for k, v in row.items() if k not in ("event", "source", "ns", "key")
                }
                guard.commit(row["key"], previous)
                if guard.latest[row["key"]] != row:
                    raise ValueError("source or metadata mismatch")
                samples[row["key"]] = i + 1
            if kind == "ARM":
                with patch.object(guard.thread, "start", lambda: None):
                    guard.arm(row["gids"])
                if guard.rows[-1] != row:
                    raise ValueError("arm mismatch")
            if "real_ages" not in row:
                continue
            readings = {
                (z["header"] or z["dds"]) + row["real_ages"][key] for key, z in guard.latest.items()
            }
            if len(readings) != 1:
                raise ValueError("independent arms do not identify a common realtime read")
            real = readings.pop()
            n = len(guard.rows)
            decision = guard.read(kind)
            measured = guard.rows[n]
            want = i != trips[0] - 1
            stop = len(requests)
            diff = measured != row or decision != want or stop != int(not want)
            output.append(
                dict(
                    line=i + 1,
                    ns=at,
                    real_ns=real,
                    kind=kind,
                    sources=samples.copy(),
                    expected_seq=row["seq"],
                    actual_seq=measured["seq"],
                    expected_mono=row["ages"],
                    actual_mono=measured["ages"],
                    expected_real=row["real_ages"],
                    actual_real=measured["real_ages"],
                    expected=want,
                    decision=decision,
                    called_alive=bool(polls and polls[-1] == at),
                    latched=guard.failure,
                    stop=stop,
                    expected_stop=int(not want),
                    difference=diff,
                )
            )
            if diff:
                raise ValueError(f"mismatch at line {i + 1}")
        if (
            requests != [output[-1]["ns"]]
            or [r for r in guard.rows if r["event"] == "TRIP"] != [trip]
            or guard.read("AFTER")
        ):
            raise ValueError("trip was not uniquely retained")
    return output
