"""Read original rclpy take metadata. No new control subscriptions or message changes."""

import json
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from r8_life import isolated

from rua.harness.continuous import ChannelWatch

clock = time.monotonic_ns
wall = time.time_ns
AC = "/go2_x5/arm/command/request"
BC = "/go2_x5/base/command"


@contextmanager
def listen():
    from rclpy.executors import Executor

    mon = sys.monitoring
    target = Executor._take_subscription.__code__
    if not {"msg_info", "sub"} <= set(target.co_varnames + target.co_cellvars):
        raise RuntimeError("unrecognized executor")
    captured = {}

    def returned(code, offset, value):
        if value is not None:
            frame = sys._getframe(1)
            msg, info = frame.f_locals["msg_info"]
            captured[id(msg)] = (info, clock())

    mon.use_tool_id(4, "R17 take observer")
    try:
        mon.register_callback(4, mon.events.PY_RETURN, returned)
        mon.set_local_events(4, target, mon.events.PY_RETURN)
        yield captured
        if mon.get_local_events(4, target) != mon.events.PY_RETURN:
            raise RuntimeError("listener lost")
    finally:
        mon.set_local_events(4, target, 0)
        mon.register_callback(4, mon.events.PY_RETURN, None)
        mon.free_tool_id(4)


def provenance(msg, info, take, cb, endpoint):
    start = clock()
    rt = wall()
    end = clock()
    src = info["source_timestamp"]
    rx = info["received_timestamp"]
    seq = info["publication_sequence_number"]
    gid = endpoint  # Graph identity, not per-packet metadata.
    header = None
    if hasattr(msg, "header"):
        stamp = msg.header.stamp
        header = 10**9 * stamp.sec + stamp.nanosec
    if not (
        seq > 0
        and int(gid, 16)
        and 0 < src <= rx <= rt
        and take <= cb <= start
        and (header is None or 0 < header <= src)
    ):
        raise RuntimeError("unverified writer or clock")
    return dict(
        seq=seq,
        dds=src,
        received=rx,
        header=header,
        gid=gid,
        info_fields=sorted(info),
        take=take,
        callback=cb,
        wall=rt,
        lo=start,
        hi=end,
    )


class Guard:
    def __init__(self, epoch, stop, alive):
        self.lock = threading.Lock()
        self.epoch = epoch
        self.stop = stop
        self.alive = alive
        self.rows = []
        self.latest = {}
        self.failure = None
        self.active = False
        self.done = threading.Event()
        self.watch = None
        self.gids = {}
        self.thread = threading.Thread(target=self.run, daemon=True)

    def arm(self, gids):
        with self.lock:
            if set(self.latest) != {"ac", "bc"} or self.watch or len(set(gids.values())) != 2:
                raise RuntimeError("source coverage")
            self.gids = gids
            now = clock()
            self.watch = ChannelWatch(self.epoch, min(r["source"] for r in self.latest.values()))
            for k, r in self.latest.items():
                if r["gid"] != gids[k] or not self.watch.offer(
                    k, self.epoch, r["seq"], r["source"], now
                ):
                    raise RuntimeError("initial source")
            self.rows.append(dict(event="ARM", ns=now, gids=gids, epoch=self.epoch))
            self.active = True
        self.thread.start()

    def commit(self, k, record):
        with self.lock:
            now = clock()
            # Fast DDS and local header use the same host realtime clock.
            # Keep both clock readings and take the older edge of the bracket.
            stamp = record["header"] or record["dds"]
            src = record["lo"] - (record["wall"] - stamp)
            r = dict(record, event="COMMIT", key=k, ns=now, source=src)
            previous = self.latest.get(k)
            if previous and (
                r["gid"] != previous["gid"]
                or r["seq"] <= previous["seq"]
                or r["dds"] <= previous["dds"]
                or src <= previous["source"]
            ):
                raise RuntimeError("writer identity or stale order")
            self.rows.append(r)
            if self.active:
                if r["gid"] != self.gids[k] or not self.watch.offer(
                    k, self.epoch, r["seq"], src, now
                ):
                    self.trip("source or gap")
                    raise RuntimeError("source or gap")
            self.latest[k] = r

    def trip(self, reason):
        if not self.active:
            return
        self.failure = reason
        self.active = False
        at = clock()
        try:
            self.stop()
        finally:
            self.rows.append(
                dict(event="TRIP", reason=reason, ns=at, request_return=clock(), due=self.watch.due)
            )

    def read(self, kind):
        with self.lock:
            if self.active:
                now = clock()
                rt = wall()
                ages = {k: now - r["source"] for k, r in self.latest.items()}
                # Check both host clocks. A step cannot make a sample younger.
                utc = {k: rt - (r["header"] or r["dds"]) for k, r in self.latest.items()}
                self.rows.append(
                    dict(
                        event=kind,
                        ns=now,
                        ages=ages,
                        real_ages=utc,
                        seq={k: r["seq"] for k, r in self.latest.items()},
                    )
                )
                if (
                    not self.watch.check(now)
                    or min(utc.values()) < 0
                    or max(utc.values()) > 100_000_000
                    or not self.alive()
                ):
                    self.trip("stale or child exit")
            return not self.failure

    def run(self):
        try:
            while not self.done.wait(0.001):
                if not self.read("WATCH"):
                    break
        except BaseException:
            with self.lock:
                self.trip("supervisor exception")

    def end(self):
        with self.lock:
            self.active = False
            self.done.set()
        if self.thread.ident:
            self.thread.join()
        return not self.failure


def writers(node, topics, owner):
    result = {}
    for k, topic in topics.items():
        (pub,) = node.get_publishers_info_by_topic(topic)
        if pub.node_name != owner:
            raise RuntimeError("unverified writer")
        result[k] = bytes(pub.endpoint_gid).hex()
    return result


def main():
    isolated()
    import rclpy
    from std_msgs.msg import Float32MultiArray
    from trajectory_msgs.msg import JointTrajectory

    rclpy.init()
    node = rclpy.create_node("r17_provenance")
    events = []
    try:
        with listen() as seen:
            topics = {"ac": "/r17/a", "bc": "/r17/b"}
            stamps = {}
            pubs = {}
            ack = []
            alive = [True]
            g = Guard("fixture", lambda: ack.append(clock()), lambda: alive[0])

            def receive(k, m):
                at = clock()
                data = provenance(
                    m, *seen.pop(id(m)), at, writers(node, topics, node.get_name())[k]
                )
                g.commit(k, data)
                lo, hi = stamps[k, data["seq"]]
                assert lo <= data["dds"] <= hi, (lo, data, hi)
                events.append(dict(data, before=lo, after=hi, channel=k))

            for k, typ in (("ac", JointTrajectory), ("bc", Float32MultiArray)):
                node.create_subscription(typ, topics[k], lambda m, key=k: receive(key, m), 10)
                pubs[k] = node.create_publisher(typ, topics[k], 10)

            def pair(i):
                m = JointTrajectory()
                m.header.stamp = node.get_clock().now().to_msg()
                for k, msg in (("ac", m), ("bc", Float32MultiArray(data=[float(i)]))):
                    before = wall()
                    pubs[k].publish(msg)
                    stamps[k, i] = before, wall()
                while len(events) < 2 * i:
                    rclpy.spin_once(node, timeout_sec=0.01)
                    if wall() - before > 500_000_000:
                        raise RuntimeError("missing callback")

            pair(1)
            gids = writers(node, topics, node.get_name())
            g.arm(gids)
            busy = threading.Thread(target=time.sleep, args=(0.103,))
            busy.start()
            for i in range(2, 32):
                time.sleep(0.005)
                pair(i)
            busy.join()
            assert g.read("GUARD") and not ack
            # No further publications. Busy consumer cannot prevent stop.
            time.sleep(0.125)
            assert not g.read("GUARD") and len(ack) == 1
            assert not g.end()
            Path("wiring.json").write_text(json.dumps(g.rows))
            other_ack = []
            h = Guard("child", lambda: other_ack.append(clock()), lambda: alive[0])
            g = h
            pair(32)
            h.arm(gids)
            alive[0] = False
            time.sleep(0.01)
            assert not h.end() and len(other_ack) == 1
            Path("summary.json").write_text(
                json.dumps(
                    dict(
                        count=len(events),
                        gids=gids,
                        stopped=ack,
                        child=other_ack,
                        channel="writer publication, private only",
                        scope="no actuator",
                    )
                )
            )
    finally:
        Path("publication.json").write_text(json.dumps(events))
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
