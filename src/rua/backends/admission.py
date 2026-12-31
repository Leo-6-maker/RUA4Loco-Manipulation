"""Pure last-feedback checks for the unique writer. No ledger labels or future events."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from rua.harness.mobile import standing
from rua.harness.receipts import Unresolved, Withdrawn


@dataclass(frozen=True)
class PriorArm:
    request: int
    epoch: int
    write_frame: int
    seen: bool = False

    seen_tick: int | None = None
    write_ns: int | None = None

    def observe(self, row, arrival_ns=None):
        if row[5] != self.epoch:
            return None
        if (
            not self.seen
            and row[0] > self.write_frame
            and row[6] == self.request
            and not row[29]
            and row[4] == 2
            and 0 <= row[1] - row[2] <= 0.025
            and (self.write_ns is None or (arrival_ns is not None and arrival_ns >= self.write_ns))
        ):
            return replace(self, seen=True, seen_tick=int(row[0]))
        return self


# Separate engineering bound for a silent channel. Never compare this
# limit to proposal age, and never substitute wall time for capture age.
ASYNC_FEED_TIMEOUT_NS = 100_000_000
SYNC_FEED_TIMEOUT_NS = 8_000_000_000


def stance_failures(row):
    return [
        label
        for label, fail in (
            ("feet", row[28] != 15),
            ("walking", bool(row[38])),
            ("settled", row[45] < 55),
            ("speed", row[43] >= 0.035),
            ("yaw_rate", abs(row[41]) >= 0.08),
        )
        if fail
    ]


def before_write(row, packet, *, scheduler, prior, frame_age_ns=0, async_rt=False):
    """Validate one already-authorized proposal on the latest atomic snapshot.

    A local withdrawal is definitive non-dispatch. No proof of prior selection
    means no replacement write. This rule is independent of transmission time.
    """
    if scheduler not in ("R0", "R1"):
        raise ValueError("unregistered scheduler")
    if len(row) != 52 or row[29] or not all(map(math.isfinite, row)):
        raise Unresolved("protected or invalid feed")
    if (
        any(row[i] != int(row[i]) or row[i] < 0 for i in (0, 5, 6, 28, 45))
        or row[1] < 0
        or row[2] < 0
        or row[2] > row[1] + 1e-9
        or row[7] not in (0, 1)
        or row[38] not in (0, 1)
        or row[28] > 15
        or row[43] < 0
        or any(
            not math.isclose(math.hypot(*q), 1.0, abs_tol=1e-5) for q in (row[11:15], row[48:52])
        )
    ):
        raise Unresolved("invalid_feed")
    if row[4] != 2:
        raise Unresolved("invalid_mode")
    if row[5] != packet[2]:
        raise Unresolved("invalid_epoch")
    if frame_age_ns < 0:
        raise Unresolved("clock_regression")
    op = packet[0]
    if op == 2:
        return  # cancellation must not wait for standstill or new sensor data
    if row[0] >= 4200:
        raise Withdrawn("deadline")
    if row[1] - row[2] > 0.025:
        raise Withdrawn("stale_capture")
    if frame_age_ns > (ASYNC_FEED_TIMEOUT_NS if async_rt else SYNC_FEED_TIMEOUT_NS):
        raise Withdrawn("feedback_stalled")
    if op in (1, 3, 4) and not standing(row):
        raise Withdrawn("stance")
    if scheduler == "R1" and op == 1:
        if row[7]:
            raise Withdrawn("arm_busy")
        if prior and prior.epoch == row[5] and not prior.seen:
            raise Withdrawn("selection_unobserved")


def in_flight(sent, fence_ns, receipts, applications):
    """Offline causal classification with actual monotonic event stamps only.

    Missing first-use time cannot be filled from simulation time or an RPC.
    No control branch reads this diagnostic.
    """
    result = {}
    for cid, write in sent.items():
        start = write["send_ns"]
        if start >= fence_ns:
            continue
        rx = receipts.get(cid)
        effect = applications.get(cid)
        if rx is None:
            if effect is not None:
                raise ValueError("application without receipt")
            result[cid] = "receipt_unknown"
        elif rx < start or (effect is not None and effect < rx):
            raise ValueError("clock order")
        elif rx > fence_ns:
            result[cid] = "sent_unreceived"
        elif effect is None:
            result[cid] = "received_application_unknown"
        elif effect > fence_ns:
            result[cid] = "received_unapplied"
        else:
            result[cid] = "applied"
    return result
