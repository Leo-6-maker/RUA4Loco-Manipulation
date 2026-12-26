"""Dedicated executor on the original subscriptions. No additional DDS endpoints."""

import math
import queue
import struct
import threading

from r17_feed import Guard, clock, provenance, writers

from rua.harness.early_guard import Early, locate


class Reader:
    def __init__(self, node, topics, source, boot, stop, alive, seen, observe):
        from rclpy.executors import SingleThreadedExecutor

        self.node = node
        self.topics = topics
        self.source = source
        self.seen = seen
        self.observe = observe
        self.stop_claim = threading.Lock()

        def once():
            if self.stop_claim.acquire(blocking=False):
                self.record("STOP_REQUEST")
                stop()
                self.record("STOP_RETURN")

        self.watch = Guard(boot, once, alive)
        self.stop = once
        self.early = Early(boot, self.trip)
        self.boot = boot
        self.gids = None
        self.error = None
        self.history = []
        self.samples = {}
        self.ended = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(node)
        self.queue = queue.SimpleQueue()
        self.record("SUBSCRIPTIONS", topics=topics)

    def record(self, event, **kw):
        self.history.append(dict(ns=clock(), event=event, **kw))

    def start(self):
        self.thread.start()

    def trip(self, reason):
        if self.error is None:
            self.error = reason
            self.record("LATCH", reason=reason)
            if self.early.entered and not self.early.closed:
                self.stop()

    def run(self):
        self.record("WARMUP", thread=threading.get_native_id())
        try:
            while not self.ended.is_set():
                self.executor.spin_once(timeout_sec=0.003)
                self.early.check(clock())
        except BaseException as err:
            import traceback

            self.trip(repr(err))
            self.record("exception", traceback=traceback.format_exc())
        finally:
            self.record("TERMINAL")

    def enter(self, stamp):
        if not self.early.enter(stamp):
            raise RuntimeError("generation reused")
        self.samples.clear()
        self.record("MODE", epoch=self.boot)

    def receive(self, k, msg):
        now = clock()
        meta = self.seen.pop(id(msg), None)
        if k == "mode":
            self.record("MODE_RECEIVED", mode=msg.data)
            if msg.data == "WBC":
                self.enter(now)
            elif msg.data == "HOLD":
                self.watch.rows.append(dict(ns=now, event="HOLD"))
            elif self.early.entered is not None and not self.early.closed:
                self.trip("mode")
        if k in self.topics:
            if self.gids is None:
                self.gids = writers(self.node, self.topics, self.source)
            rec = provenance(msg, *meta, now, self.gids[k])
            self.watch.commit(k, rec)
            z = self.watch.latest[k]
            ready = self.early.feed(k, self.boot, z["seq"], z["source"], z["ns"])
            if ready and self.watch.watch is None and not self.error:
                gids = writers(self.node, self.topics, self.source)
                if gids != self.gids:
                    raise RuntimeError("writer changed before arm")
                self.watch.arm(gids)
                if not self.watch.read("FIRST"):
                    raise RuntimeError("first source failed")
                self.record(
                    "READY", arm=self.watch.latest["ac"]["seq"], base=self.watch.latest["bc"]["seq"]
                )
        if self.early.entered and not self.early.closed:
            self.samples[k] = (now, msg)
            if k in ("ee", "obs") and self.watch.active and not self.error:
                self.observe(self, k, now)
        self.queue.put((k, msg, now))

    def release(self):
        self.early.close()
        ok = self.watch.end()
        self.record("CLOSED", fault=self.error)
        return ok and not self.error

    def close(self):
        if not self.early.closed:
            self.release()
        self.ended.set()
        self.thread.join(2)
        if self.thread.is_alive():
            raise RuntimeError("reader not joined")
        self.executor.remove_node(self.node)
        self.executor.shutdown(timeout_sec=1)


def inspect_shadow(reader, k, now, mailbox, width, noise):
    a = reader.samples
    if not all(t in a for t in ("ee", "obs", "policy", "odom", "ac", "bc")):
        return
    te, e = a["ee"]
    to, o = a["obs"]
    tp, policy = a["policy"]
    if not e.mode or e.time != o.time or len(o.state.value) < 12:
        return
    ep = policy.plan_target_trajectories
    if len(ep.state_trajectory) != 1:
        return
    r = list(ep.state_trajectory[0].value)
    m = list(e.state.value[:7])
    if len(r) != 7:
        return
    stamp = clock()
    n, fault = struct.unpack_from("<QQ", mailbox)
    if not 1 <= n <= 65536 or fault:
        return
    h = struct.unpack_from("<43d", mailbox, n * width)
    z = a["odom"][1].pose.pose.position.z
    last = clock()
    age = {key: last - a[key][0] for key in ("ee", "obs", "ac", "bc", "odom")}
    ok = reader.watch.read("CANDIDATE") and reader.watch.active and not reader.error
    if not ok:
        return
    if h[0] > stamp / 1e9:
        return
    gates = dict(
        source=ok,
        signal=locate(r, m, noise),
        height=0.15 < z < 0.50,
        fresh=max(age.values()) <= 100000000 and last / 1e9 - h[0] <= 0.1,
        support=h[10] == 15
        and not h[11]
        and h[14] == 27
        and abs(h[8] - h[9]) < 0.001
        and abs(h[7] - (0.001048 + h[8] + h[9])) <= 0.0002,
        joints=min(h[36:38]) >= 0 and min(o.state.value[7:9]) >= 0,
    )
    candidate = all(gates.values()) and not reader.early.closed and not reader.watch.failure
    first = candidate and not hasattr(reader, "proposed")
    if first:
        reader.proposed = (e.time, m)
    reader.record(
        "SHADOW",
        ctrl=e.time,
        ee_at=te,
        obs_at=to,
        policy_at=tp,
        measured=m,
        reset=r,
        hand=n,
        hand_at=h[0],
        q=list(h[36:38]),
        q_obs=list(o.state.value[7:9]),
        gap=math.dist(m[:3], r[:3]),
        gates=gates,
        ages=age,
        decision=first,
        local=candidate,
        eligible=False,
        reason="stand only; no owner final review or stop certificate",
        last=last,
    )
