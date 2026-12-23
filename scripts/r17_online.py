"""R17 G only. Use the unmodified R14.2 stand entry, one subscriber and one stop writer."""

import json
import threading
from contextlib import contextmanager

import r13_online
from r14_observer import targeted
from r14_online import adapter
from r17_feed import AC, BC, Guard, clock, listen, provenance, writers

TOPICS = {"ac": AC, "bc": BC}


def build(parent, ros, provider, grant, seen):
    if (
        grant["slot"] != "D0"
        or grant["stage17"] not in ("G1", "G2")
        or grant["version"] != "SYS0-R17"
        or grant["entry"] != "r17_online.py"
        or grant["startup"] != {"version": "SYS0-R14.2", "entry": "r14_online.py"}
    ):
        raise RuntimeError("standing only")
    ready = adapter(
        parent,
        ros,
        provider,
        dict(**grant["startup"], binary=grant["binary"], run_id=grant["run_id"]),
    )

    class Stand(ready):
        def __init__(self, folder):
            super().__init__(folder)
            self.stop_lock = threading.Lock()
            self.stopping = False
            self.safety = Guard(grant["run_id"], lambda: self.key("2"), self.alive)
            self.pinned = None

        def alive(self):
            return len(self.children) == 2 and all(p.poll() is None for p in self.children)

        def key(self, value):
            with self.stop_lock:
                if value == "2":
                    if self.stopping:
                        return
                    self.stopping = True
                elif self.stopping or self.safety.failure or value not in ("0", "1", "3", "5"):
                    raise RuntimeError("dispatch inhibited")
                super().key(value)

        def request(self, *args, **kw):
            raise RuntimeError("read only")

        def action(self, *args, **kw):
            raise RuntimeError("no gripper")

        def receive(self, k, m):
            cb = clock()
            meta = seen.pop(id(m), None)
            if k in TOPICS:
                if self.pinned is None:
                    self.pinned = writers(self.node, TOPICS, "go2_x5_ocs2")
                rec = provenance(m, *meta, cb, self.pinned[k])
            super().receive(k, m)
            if k in TOPICS:
                self.safety.commit(k, rec)
            if k == "mode" and m.data == "HOLD":
                self.safety.rows.append(dict(ns=clock(), event="HOLD"))
            if self.safety.failure and not self.released:
                raise RuntimeError("independent protection")

        def feedback(self):
            if not self.safety.read("GUARD"):
                raise RuntimeError("independent protection")
            ages = super().feedback()
            if self.pinned != writers(self.node, TOPICS, "go2_x5_ocs2"):
                raise RuntimeError("writer changed")
            self.safety.rows.append(dict(event="ORIGINAL", ns=clock(), age=ages))
            return ages

        def mark(self, phase):
            if phase == "B_hold":
                self.safety.arm(writers(self.node, TOPICS, "go2_x5_ocs2"))
            super().mark(phase)
            if phase == "E_cancel":
                if not self.safety.read("RELEASE") or not self.safety.end():
                    raise RuntimeError("lost feedback at release")

        def close(self):
            self.safety.end()
            try:
                super().close()
            finally:
                with (self.out / "supervision.jsonl").open("x") as f:
                    for r in self.safety.rows:
                        f.write(json.dumps(r, allow_nan=False) + "\n")

    return Stand


def main():
    r13_online.private()
    captured = {}

    @contextmanager
    def listeners(*args):
        with targeted(*args), listen() as seen:
            captured["events"] = seen
            yield

    # The adapter is constructed before listener installation.
    class Proxy:
        def pop(self, *args):
            return captured["events"].pop(*args)

    return r13_online.main(lambda *a: build(*a, Proxy()), listeners)


if __name__ == "__main__":
    raise SystemExit(main())
