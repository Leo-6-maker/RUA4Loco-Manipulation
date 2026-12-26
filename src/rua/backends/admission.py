"""Pure last-feedback checks for the unique writer. No ledger labels or future events."""

from __future__ import annotations

import math
from dataclasses import dataclass

from rua.harness.mobile import standing
from rua.harness.receipts import Unresolved, Withdrawn


@dataclass(frozen=True)
class PriorArm:
    request: int
    epoch: int
    write_frame: int
    seen: bool = False

    def observe(self, row):
        if row[5] != self.epoch:
            return None
        if row[0] > self.write_frame and row[6] == self.request:
            return PriorArm(self.request, self.epoch, self.write_frame, True)
        return self


def before_write(row, packet, *, scheduler, prior):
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
        or row[4] != 2
        or row[5] != packet[2]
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
        raise Unresolved("invalid feed, mode or epoch")
    op = packet[0]
    if op == 2:
        return  # cancellation must not wait for standstill or new sensor data
    if row[0] >= 4200:
        raise Withdrawn("deadline")
    if row[1] - row[2] > 0.025:
        raise Withdrawn("stale_capture")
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
