"""R3 batch observer plus a local-only independent hand mailbox. No EE or base requests."""

import math
import mmap
import os
import struct
import time

import r2_probe
import ros_probe

WIDTH = 224 * 8


def fresh(row, now):
    if not row or not 0 <= now - row[0] <= 0.1 or not all(map(math.isfinite, row)):
        raise RuntimeError("Missing or stale hand feedback")
    if int(row[10]) != 15 or row[11] or row[14] != 27:
        raise RuntimeError("Support, contact or dimension")
    if abs(row[8] - row[9]) >= 0.001 or abs(row[7] - (0.001048 + row[8] + row[9])) > 0.0002:
        raise RuntimeError("Hand observation mismatch")


class Trial(r2_probe.Trial):
    def feedback(self):
        result = super().feedback()
        if hasattr(self, "bus"):
            self.readback()
            if math.dist(self.initial, self.last["ee"][1][:3]) > 0.030:
                raise RuntimeError("WBC EE envelope")
        return result

    def readback(self):
        n, fault = struct.unpack_from("<QQ", self.bus)
        if not n or fault or n > 65536:
            raise RuntimeError("Receiver unavailable")
        row = struct.unpack_from("<16d", self.bus, n * WIDTH)
        fresh(row, time.monotonic())
        return row

    def action(self, seq, target):
        b = self.bus
        start = time.monotonic()
        struct.pack_into("<Qdd", b, 24, seq, start, target)
        struct.pack_into("<Q", b, 16, seq)
        self.log("hand_sent", dict(seq=seq, issued=start, travel=target, gap=0.001048 + 2 * target))
        settled = None
        observed = False

        def done():
            nonlocal settled, observed
            v = self.readback()
            if v[3] < 0 or v[4] > seq:
                raise RuntimeError("Unexpected hand receipt")
            if v[4] != seq:
                if time.monotonic() - start > 0.1:
                    raise RuntimeError("No receiver confirmation")
                return False
            if not observed:
                observed = True
                self.log("hand_seen", list(v))
            if abs(v[7] - (0.001048 + 2 * target)) > 0.002 or abs(v[6] - target) > 1e-9:
                settled = None
                return False
            if settled is None:
                settled = v[1]
            return v[1] - settled >= 0.15

        self.spin(2.2, done, wbc=True)
        self.log("hand_effect", list(self.readback()))

    def exercise(self):
        self.guard()
        # Preview only. The historical reference and full path gates remain closed.
        planned = r2_probe.prior.preview(
            r2_probe.prior.request("C2"),
            self.last["ee"][1],
            self.last["obs"][1],
            self.last["obs"][0],
        )
        self.log("sys0_preview", planned)

        with (self.out / "hand.map").open("r+b") as f:
            self.bus = mmap.mmap(f.fileno(), 0)
        n = struct.unpack_from("<Q", self.bus)[0]
        for i in range(1, n + 1):
            row = struct.unpack_from("<16d", self.bus, i * WIDTH)
            if row[0] >= self.b_start:
                fresh(row, row[0])
        self.readback()
        self.mark("R1_drift")
        t = time.monotonic()
        if self.spec["sys0"]["stage"] == "fingers":
            for seq, value in enumerate((0.040, 0.003, 0.040), 1):
                self.action(seq, value)
        self.spin(max(0.1, 3.9 - (time.monotonic() - t)), wbc=True)
        self.feedback()


if __name__ == "__main__":
    if os.environ.get("RMW_IMPLEMENTATION") != "rmw_fastrtps_cpp":
        raise SystemExit("Isolation")
    ros_probe.Trial = Trial
    raise SystemExit(ros_probe.main())
