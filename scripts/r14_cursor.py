"""A read-only incremental consumer of committed native R3 trace records."""

import os
import struct

from r14_ready import check

ROW = struct.Struct("<8d624xd8x")


class ControlCursor:
    def __init__(self, folder, pid):
        self.path = folder / "sim2.bin"
        self.source = self.path.stat()
        self.pid = pid
        self.seen = 0
        self.tickets = {i: [] for i in (1, 2, 14)}
        self.inputs = []
        self.cycle = 0
        self.current = None
        self.cleared = 0
        self.finished = None
        self.last = None

    def update(self, keys):
        with self.path.open("rb", buffering=0) as f:
            meta = os.fstat(f.fileno())
            check(
                os.path.samestat(self.source, meta)
                and meta.st_size == self.source.st_size
                and f.read(8) == bytes(8),
                "trace identity or overflow",
            )
            if self.last:
                f.seek(self.seen * ROW.size)
                check(ROW.unpack(f.read(ROW.size)) == self.last, "trace reset")
            while True:
                f.seek((self.seen + 1) * ROW.size)
                block = f.read(128 * ROW.size)
                check(block and len(block) % ROW.size == 0, "short trace")
                for r in ROW.iter_unpack(block):
                    if not r[0]:
                        break
                    self.seen += 1
                    self.last = r
                    kind = r[3]
                    check(
                        r[0] == self.seen and r[2] == self.pid and kind not in (15, 16),
                        "trace origin or conflict",
                    )
                    if kind in self.tickets:
                        self.tickets[kind].append(r)
                    if kind == 3:
                        check(
                            r[8] == self.cycle + 1 and self.current is None, "control discontinuity"
                        )
                        self.current = r
                        if r[4]:
                            self.inputs.append(r)
                    elif kind == 7:
                        check(
                            self.current and r[8] == self.current[8] and not r[4], "uncleared key"
                        )
                        self.cleared = r[8]
                    elif kind == 10:
                        check(
                            self.current and r[8] == self.current[8] == self.cleared,
                            "control order",
                        )
                        self.cycle = int(r[8])
                        self.finished = (self.current, r)
                        self.current = None
                else:
                    continue
                break
        seq = list(range(1, len(keys) + 1))
        for received in self.tickets.values():
            check(
                [r[5] for r in received] == seq and all(r[6] == 1 for r in received),
                "pending or duplicate input",
            )
        check([r[7] for r in self.tickets[2]] == list(map(ord, keys)), "wrong payload")
        check(
            [r[4] for r in self.inputs] == [27 + int(c) for c in keys]
            and [r[8] for r in self.inputs] == [r[7] for r in self.tickets[14]],
            "wrong key or cycle",
        )
        check(self.finished is not None, "missing control")
        return self.finished


def post_event(done, received, applied, hand):
    return min(received.get("arm", -1), received.get("odom", -1), applied, hand) > done
