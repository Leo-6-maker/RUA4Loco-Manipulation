"""Read-only append-only hand mailbox. One independent cursor per generation."""

import json
import math
import struct
import threading
import time


class Cursor:
    def __init__(self, mail, width, fresh, trip):
        self.mail = mail
        self.width = width
        self.fresh = fresh
        self.trip = trip
        self.last = 0
        self.started = None
        self.source = None
        self.rows = []
        self.fault = None
        self.end = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.watch, name="hand_observer", daemon=True)

    def sample(self):
        with self.lock:
            if self.fault:
                raise RuntimeError(self.fault)
            lo = time.monotonic_ns()
            n, f, p = struct.unpack_from("<QQQ", self.mail)
            hi = time.monotonic_ns()
            item = dict(lo=lo, hi=hi, head=n, fault=f, pending=p, prev=self.last)
            self.rows.append(item)
            try:
                if not 1 <= n <= 65536 or f or p or n < self.last:
                    raise RuntimeError("mailbox or authority")
                if self.started is None:
                    self.started = n
                begin = min(n, self.last + 1) if self.last else n
                for i in range(begin, n + 1):
                    h = struct.unpack_from("<43d", self.mail, i * self.width)
                    now = time.monotonic()
                    item.update(index=i, source=h[0], checked=now)
                    if i == begin:
                        item.update(first=i, oldest=h[0], oldest_age=now - h[0])
                    if (
                        not all(map(math.isfinite, h))
                        or h[14] != 27
                        or h[11]
                        or h[10] != 15
                        or h[15] != 4
                        or any(h[2:7])
                    ):
                        raise RuntimeError("invalid support, authority or dimensions")
                    if self.source is not None and (
                        h[0] <= self.source if i > self.last else h[0] != self.source
                    ):
                        raise RuntimeError("timestamp order or changed record")
                    self.fresh(h, now)
                    self.source = h[0]
                    self.last = i
                item["done"] = time.monotonic_ns()
                if item["done"] * 1e-9 - self.source > 0.1:
                    raise RuntimeError("frame overdue on return")
            except BaseException as exc:
                self.fault = repr(exc)
                item["error"] = self.fault
                raise

    def start(self):
        self.sample()
        self.thread.start()

    def watch(self):
        try:
            while not self.end.wait(0.002):
                self.sample()
        except BaseException as exc:
            self.trip("hand " + repr(exc))

    def check(self):
        if not self.thread.is_alive() or self.end.is_set():
            raise RuntimeError("observer down")
        self.sample()

    def finish(self, folder):
        self.end.set()
        if self.thread.ident:
            self.thread.join(2)
        if self.thread.is_alive():
            raise RuntimeError("hand observer join")
        if not self.fault:
            self.sample()
        with (folder / "cursor.jsonl").open("x") as dest:
            for r in self.rows:
                print(json.dumps(r), file=dest)
