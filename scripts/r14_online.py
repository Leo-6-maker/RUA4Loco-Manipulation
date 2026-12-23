"""Only in the registered simulation island. Replace the old warmup at its one call site."""

import json
import math
import os
import struct
import subprocess
import time
from pathlib import Path

import r13_online
from r14_ready import Startup, check

now = time.monotonic


def identity(pid):
    return f"{pid}:{Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]}"


class Source:
    """Tail only this process's new stdout file. No search over historical logs."""

    def __init__(self, folder, child, run):
        self.path = folder / "sim.log"
        self.child = child
        self.generation = identity(child.pid)
        self.key = run + ":" + self.generation
        self.stream = self.path.open("rb", buffering=0)
        self.inode = os.fstat(self.stream.fileno())
        self.gate = Startup(self.key)
        self.journal = (folder / "startup.jsonl").open("x", buffering=1)
        self.previous = now()
        self.ready_lower = None
        self.n = 0
        self.previous_end = b""

    def note(self, label, **data):
        self.n += 1
        record = dict(
            seq=self.n,
            source=self.key,
            entry=int(len(self.gate.history) >= 3),
            event=label,
            mono=now(),
            state=self.gate.state,
            **data,
        )
        self.journal.write(json.dumps(record, allow_nan=False) + "\n")

    def poll(self):
        p = self.child
        check(p.poll() is None and identity(p.pid) == self.generation, "sim process changed")
        st = self.path.stat()
        check(
            os.path.samestat(self.inode, st) and os.path.samefile(self.path, f"/proc/{p.pid}/fd/1"),
            "stdout replaced",
        )
        i = self.gate.offset
        check(
            st.st_size >= i
            and os.pread(self.stream.fileno(), len(self.previous_end), i - len(self.previous_end))
            == self.previous_end,
            "truncated stdout",
        )
        raw = self.stream.read()
        n = len(self.gate.history)
        at = now()
        self.gate.feed(self.key, i, raw, at)
        self.previous_end = (self.previous_end + raw)[-96:]
        for kind, stamp in self.gate.history[n:]:
            self.note(
                kind,
                receipt=stamp,
                lower=self.previous,
                bytes_seen=self.gate.offset,
                mtime_ns=st.st_mtime_ns,
            )
            if kind == "DONE":
                self.ready_lower = self.previous
        self.previous = at

    def close(self):
        self.stream.close()
        self.journal.close()


def controls(path, pid, keys):
    # Inspect only complete rows committed by this exact frozen producer.
    found = {k: [] for k in (1, 2, 14, 3, 7, 10)}
    with (path / "sim2.bin").open("rb", buffering=0) as f:
        check(f.read(8) == bytes(8), "trace overflow")
        f.seek(704)
        for j in range(1, 65537):
            r = struct.unpack("<8d624xd8x", f.read(704))
            if not r[0]:
                break
            check(r[0] == j and r[2] == pid and r[3] not in (15, 16), "trace origin or conflict")
            if r[3] in found:
                found[r[3]].append(r)
    seq = list(range(1, len(keys) + 1))
    for k in (1, 2, 14):
        check(
            [r[5] for r in found[k]] == seq and all(r[6] == 1 for r in found[k]),
            "pending or duplicate input",
        )
    check([r[7] for r in found[2]] == [ord(c) for c in keys], "wrong payload")
    reads = [r for r in found[3] if r[4] != 0]
    check(
        [r[4] for r in reads] == [int(c) + 27 for c in keys]
        and [r[8] for r in reads] == [r[7] for r in found[14]],
        "wrong key or cycle",
    )
    check(all(r[4] == 0 for r in found[7]), "input remains set")
    n = len(found[10])
    check(
        n > 0
        and len(found[3]) >= n
        and len(found[7]) >= n
        and all(found[k][n - 1][8] == n for k in (3, 7, 10)),
        "uncommitted cycle",
    )
    return found[3][n - 1], found[10][n - 1]


def snapshot(folder, width):
    with (folder / "hand.map").open("rb", buffering=0) as f:
        n, fault, pending = struct.unpack("<3Q", f.read(24))
        check(1 <= n <= 65536 and not fault and not pending, "driver not idle")
        f.seek(n * width)
        row = struct.unpack("<224d", f.read(width))
    with (folder / "samples.map").open("rb", buffering=0) as f:
        m, overflow = struct.unpack("<Qd", f.read(16))
        check(1 <= m <= 65536 and not overflow, "state overflow")
        f.seek(m * 256)
        sim = struct.unpack("<32d", f.read(256))
    return n, row, sim


def adapter(parent, ros, provider, grant):
    check(grant["version"] == "SYS0-R14" and grant["entry"] == "r14_online.py", "wrong campaign")

    class Ready(parent):
        step = "initial"
        stream14 = None

        def start(self, name, args):
            if name != "sim":
                return super().start(name, args)
            check(
                not self.children and args == [grant["binary"], "go2_x5", "scene"],
                "wrong simulator",
            )
            with (
                (self.out / "sim.log").open("xb") as out,
                (self.out / "sim.stderr").open("xb") as err,
            ):
                p = subprocess.Popen(
                    args, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True
                )
            self.children.append(p)
            self.stream14 = Source(self.out, p, grant["run_id"])
            self.log("child", dict(role=name, pid=p.pid, wall=now()))

        def owners14(self):
            def endpoints(records):
                return [(x.node_name, tuple(x.endpoint_gid)) for x in records]

            a = endpoints(self.node.get_publishers_info_by_topic(ros.KEY))
            b = endpoints(self.node.get_subscriptions_info_by_topic(ros.KEY))
            check(
                [x[0] for x in a] == [self.node.get_name()] and [x[0] for x in b] == [ros.SIM],
                "nonexclusive key",
            )
            return a, b

        def facts(self):
            s = self.stream14
            s.poll()
            read, applied = controls(self.out, s.child.pid, "0")
            n, h, sim = snapshot(self.out, provider.WIDTH)
            provider.fresh(h, now())
            low, high = self.cfg["height_range_m"]
            limit = self.cfg2["feedback_s"]
            healthy = all(
                math.isfinite(x) for x in (*h, *sim, *self.last["arm"], *self.last["odom"])
            )
            times = [applied[1], read[1], sim[0], h[0], self.recv["arm"], self.recv["odom"]]
            ok = (
                healthy
                and abs(math.hypot(*h[19:23]) - 1) < 1e-4
                and low < h[18] < high
                and low < self.last["odom"][2] < high
            )
            data = dict(
                generation=s.key,
                mode=self.last["mode"],
                leg_rl=read[7],
                idle=not any(h[2:7]) and not any(sim[2:7]),
                protected=ok and not any(p.poll() is not None for p in self.children),
                support=h[10],
                exclusive=self.owners14() == self.authority14,
                source_fresh=s.gate.done - s.ready_lower <= limit,
                max_age=limit,
                times=times,
                cycle=int(applied[8]),
                sim=applied[4],
                sample=n,
                base_z=h[18],
            )
            s.note("CHECK", facts=data)
            return data

        def post(self):
            s = self.stream14
            s.poll()
            check(now() < s.gate.deadline, "startup deadline")
            if s.gate.state != "RL":
                return False
            r, a = controls(self.out, s.child.pid, "01")
            n, h, sim = snapshot(self.out, provider.WIDTH)
            if not s.gate.active(now(), r[7], sim[2], any(abs(x) > 1e-8 for x in h[69:81])):
                return False
            provider.fresh(h, now())
            check(
                0 <= now() - a[1] <= self.cfg2["feedback_s"]
                and self.last["mode"] == "DAMPING"
                and self.authority14 == self.owners14(),
                "RL feedback",
            )
            s.note(
                "RL_OBSERVED", cycle=int(r[8]), sim=r[6], sample=n, inferences=sim[2], ctrl=h[69:81]
            )
            return True

        def spin(self, sec, predicate=None, wbc=False):
            s = self.stream14
            if self.step == "armed":
                check(
                    sec == self.cfg["warmup_stand_s"] and not wbc and predicate is None,
                    "warmup site",
                )
                self.step = "pending"

                def ready():
                    s.poll()
                    if s.gate.done is None:
                        return False
                    # Require a new completed control sample after receiving the signal.
                    _, row, _ = snapshot(self.out, provider.WIDTH)
                    return row[0] > s.gate.done

                return super().spin(s.gate.deadline - now() - 1, ready)
            if self.step == "sent":
                check(sec == 1 and not wbc and predicate is None, "settle site")
                self.step = "settling"
            elif self.step == "settling":
                check(sec == 10 and not wbc and predicate is not None, "RL confirmation site")
                self.step = "checking"
                return super().spin(
                    min(sec, s.gate.deadline - now()), lambda: self.post() and predicate()
                )
            return super().spin(sec, predicate, wbc)

        def key(self, value):
            s = self.stream14
            if value == "0":
                check(self.step == "initial", "duplicate start")
                self.authority14 = self.owners14()
                s.poll()
                s.gate.arm(now(), self.cfg["warmup_stand_s"] + 1 + 10)
                s.note("ARM", deadline=s.gate.deadline)
                self.step = "armed"
            elif value == "1":
                check(self.step == "pending", "duplicate RL")

                def claim():
                    with (self.out / "rl.intent").open("x") as f:
                        f.write(s.key)
                        f.flush()
                        os.fsync(f.fileno())
                    s.note("CONSUME")

                submit = super().key
                s.gate.release(self.facts, claim, lambda: submit("1"), now)
                self.step = "sent"
                return
            elif value == "3":
                check(self.step == "checking" and self.post(), "no RL application")
                self.step = "normal"
            return super().key(value)

        def log(self, k, v):
            if k == "key" and v == "1":
                s = self.stream14
                check(s.gate.consumed and self.step == "pending", "unpermitted publish")
                facts = self.facts()
                s.gate.verify(now(), facts)
                self.step = "publishing"
            return super().log(k, v)

        def close(self):
            try:
                super().close()
            finally:
                if self.stream14:
                    self.stream14.close()

    return Ready


if __name__ == "__main__":
    raise SystemExit(r13_online.main(adapter))
