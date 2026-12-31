"""One post-commit camera hold. No change to the native FEED or noise tape."""

import time
from bisect import bisect_right
from dataclasses import replace

from research.r36b.g1.port import Port
from research.r36b.vision import DELAY, VisionStream
from research.r37.records import check

from .design import CAMPAIGN
from .policy import Method


class Camera(VisionStream):
    event = None

    def arm(self, tick, index, commit_ns):
        check(self.event is None and index >= tick, "repeated or early camera event")
        self.event = dict(
            wait=tick, commit_ns=commit_ns, published=index, target=index + 1, delivered=False
        )

    def push(self, row, arrival_ns, visible_ns=None):
        previous = self._last
        frame = super().push(row, arrival_ns, visible_ns)
        if not self.event or frame.protected or frame.tick != self.event["target"]:
            return frame
        check(
            not self.event["delivered"]
            and previous is not None
            and visible_ns > self.event["commit_ns"],
            "camera chronology",
        )
        self._last = previous
        src, capture, arrived, published, packet, pv, q = previous
        lag = frame.tick - src
        self.event.update(
            delivered=True,
            source=src,
            original_source=frame.source_tick,
            publication_ns=visible_ns,
            already_dropped=frame.dropped,
        )
        # Only the vision estimate and its support classification are held.
        # The dual proxy still comes from current jaw position and pressure.
        out = list(frame.row)
        out[30:36], out[48:52] = pv, q
        out[37] = 2.0 if pv[2] < 0.25 else (1.0 if pv[1] < 0.45 else 4.0) if pv[2] <= 0.545 else 0.0
        return replace(
            frame,
            row=tuple(out),
            dropped=True,
            source_tick=src,
            lag_ticks=lag,
            vision_age_ms=1000 * (row[1] - capture),
            drop_age_ms=10.0 * max(0, lag - DELAY),
            source_arrival_ns=arrived,
            source_visible_ns=published,
            source_capture_s=capture,
            source_packet_ns=packet,
        )


class StudyPort(Port):
    def propose(self, row, packet, phase):
        p = self.pending
        if (
            p is not None
            and p.reason == "R37_WAIT"
            and self.cell["stratum"] == "repeat_once"
            and self.vision.event is None
        ):
            check(not packet[0], "wait cannot write")
            # Hold the publisher mutex only across this no-write commit and stamp.
            with self.session.cv:
                super().propose(row, packet, phase)
                self.vision.arm(p.tick, int(self.session.rows[-1][0][0]), time.monotonic_ns())
        else:
            super().propose(row, packet, phase)

    def study(self):
        return dict(repeat=self.vision.event, shadow=self.policy.shadow)


def variant(req, arm):
    if arm == "OPEN":
        from .opening import Opening

        return Opening(req)
    if arm == "REC":
        from .recovery import Recovery

        return Recovery(req)
    return Method(req, arm)


def managed_port(cell, s, req):
    if cell.get("campaign") == "r39-overlap-v1":
        from research.r39.stance import select

        port = StudyPort(cell, s, select(req, cell["arm"]))
        port.vision = Camera(cell["vision_seed"])
        return port
    check(cell["campaign"] == CAMPAIGN, "foreign task")
    port = StudyPort(cell, s, variant(req, cell["arm"]))
    port.vision = Camera(cell["vision_seed"])
    return port


def reconstruction(cell, req, record, s):
    if cell.get("campaign") == "r39-overlap-v1":
        from research.r39.stance import select

        check(record["repeat"] is None, "camera hold not enabled")
        return select(req, cell["arm"]), Camera(cell["vision_seed"])
    check(cell["campaign"] == CAMPAIGN, "campaign")
    sensor = Camera(cell["vision_seed"])
    event = record["repeat"]
    wait = next(
        (
            i
            for i, p in enumerate(record["proposals"])
            if p["state"] == "idle" and p["proposal"] and p["proposal"]["reason"] == "R37_WAIT"
        ),
        None,
    )
    if cell["stratum"] == "repeat_once" and wait is not None:
        decision = s.decisions[wait]
        stamp = event["commit_ns"]
        index = bisect_right(s.visibility_ns, stamp) - 1
        check(
            decision[2] <= stamp
            and not decision[4][0]
            and index >= 0
            and (wait + 1 == len(s.decisions) or stamp < s.decisions[wait + 1][2]),
            "wait stamp outside committed idle",
        )
        sensor.arm(decision[0], int(s.rows[index][0][0]), stamp)
    else:
        check(event is None, "unexpected camera event")
    return variant(req, cell["arm"]), sensor
