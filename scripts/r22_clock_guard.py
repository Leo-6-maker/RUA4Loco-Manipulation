"""Read-only Linux clock adapter and additive veto for the original R21 reader.

No graph, time changes, subscriptions, permissions or actuators are created here.
The containing process owns a private one-way host pulse, shutdown and evidence.
"""

import ctypes as c
import errno
import mmap
import os
import platform
import struct
import threading
import time
from pathlib import Path

from r17_feed import Guard, clock
from r21_reader import Reader

from rua.harness.clock_gate import BLIND, EPS, WIDTH, ClockGate, Credential, Tick, dual_age, step
from rua.harness.continuous import LIMIT_NS

LIBC = c.CDLL(None, use_errno=True)
TOLERANCE = 500 * 65536
KERNEL_AGE_US = 12_000  # 24s since PHC update at 500ppm
POLL = 0.005


def generation(service, run):
    """Read once before entering any watch loop. No setns or clock writes."""
    if platform.machine() != "x86_64" or struct.calcsize("l") != 8:
        raise RuntimeError("unsupported timex ABI")
    for line in Path("/proc/self/timens_offsets").read_text().splitlines():
        _, s, ns = line.split()
        if int(s) or int(ns):
            raise RuntimeError("clock domain translated")
    return Credential(
        Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        os.readlink("/proc/self/ns/time"),
        service,
        run,
    )


def timer():
    fd = LIBC.timerfd_create(time.CLOCK_REALTIME, os.O_CLOEXEC | os.O_NONBLOCK)
    if fd < 0:
        raise OSError(c.get_errno(), "timerfd_create")
    try:
        # Absolute CLOCK_REALTIME, abortable on discontinuous time changes.
        spec = (c.c_long * 4)(0, 0, time.time_ns() // 10**9 + 86400, 0)
        if LIBC.timerfd_settime(fd, 3, c.byref(spec), None) != 0:
            raise OSError(c.get_errno(), "timerfd_settime")
        fields = dict(
            s.split(":", 1) for s in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
        )
        if int(fields["clockid"]) != 0 or int(fields["settime flags"], 16) != 3:
            raise RuntimeError("missing CANCEL_ON_SET")
        return fd, fields
    except BaseException:
        os.close(fd)
        raise


def unbroken(fd, read=os.read):
    try:
        read(fd, 8)
    except OSError as e:
        # A cancellation, expiry, short read, EINTR or any other error vetoes.
        return e.errno == errno.EAGAIN
    return False


def discipline():
    # Linux x86_64 timex starts with zeroed modes. Never set an adjustment bit.
    buf = c.create_string_buffer(256)
    state = LIBC.adjtimex(c.byref(buf))
    freq, maximum, error, status = struct.unpack_from("<qqqi", buf, 16)
    precision, tolerance = struct.unpack_from("<qq", buf, 56)
    return state, status, freq, maximum, error, precision, tolerance


def healthy(values):
    state, status, freq, maximum, error, precision, tolerance = values
    return (
        state == 0
        and not status & 0x40
        and tolerance == TOLERANCE
        and abs(freq) <= tolerance
        and 0 <= maximum <= KERNEL_AGE_US
        and 0 <= error <= 1_000
        and precision == 1
    )


class Meter:
    """A mapped pulse is advisory. Kernel samples and notifications are local."""

    def __init__(self, path, identity, notify):
        if identity != generation(identity.service, identity.run):
            raise RuntimeError("different boot or domain")
        self.gate = ClockGate(identity)
        self.lock = threading.Lock()
        self.notify = notify
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.observe, daemon=True)
        self.rows = []
        with Path(path).open("rb") as f:
            self.pulse = mmap.mmap(f.fileno(), 4096, access=mmap.ACCESS_READ)
        if self.pulse[8:264].rstrip(b"\x00").decode() != "|".join(
            [identity.boot, identity.domain, identity.service, identity.run]
        ):
            self.pulse.close()
            raise RuntimeError("pulse not bound to this run")
        self.fd, self.info = timer()

    def start(self):
        if self.capture("WARM") is None:
            raise RuntimeError(self.gate.fault)
        self.thread.start()

    def capture(self, kind):
        with self.lock:
            if self.gate.fault:
                return None
            try:
                pulse = struct.unpack_from("<Q", self.pulse)[0]
                values = discipline()
                lo = clock()
                real = time.time_ns()
                bt = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
                hi = clock()
                t = Tick(
                    self.gate.credential,
                    lo,
                    real,
                    bt,
                    hi,
                    pulse,
                    healthy(values),
                    unbroken(self.fd),
                )
                prev = self.gate.last
                ok = self.gate.accept(t)
                self.rows.append(
                    dict(
                        event=kind,
                        lo=lo,
                        hi=hi,
                        real=real,
                        bt=bt,
                        pulse=pulse,
                        continuous=t.continuous,
                        kernel=values,
                        delta=step(prev, t) if prev else None,
                        fault=self.gate.fault,
                    )
                )
                return (t, len(self.rows) - 1) if ok else None
            except BaseException as error:
                self.gate.deny("read exception")
                self.rows.append(dict(event=kind, error=repr(error), at=clock()))
                return None

    def observe(self):
        while not self.done.wait(POLL):
            if self.capture("POLL") is None:
                self.notify(self.gate.fault)
                return

    def close(self):
        self.done.set()
        if self.thread.ident:
            self.thread.join(2)
        if self.thread.is_alive():
            raise RuntimeError("clock observer not joined")
        self.capture("END")
        os.close(self.fd)
        self.pulse.close()


class CheckedGuard(Guard):
    """Serialize additive reads with the original reads. Never override a denial."""

    def __init__(self, epoch, stop, alive, meter):
        super().__init__(epoch, stop, alive)
        self.lock = threading.RLock()
        self.meter = meter
        self.dual = []
        self.last_watch = None

    def read(self, kind):
        with self.lock:
            was = self.active
            pos = len(self.rows)
            original = super().read(kind)
            if not original or not was or not self.active:
                return original
            reading = next(r for r in self.rows[pos:] if r["event"] == kind and "real_ages" in r)
            pair = self.meter.capture(kind)
            if pair is None:
                self.trip("clock " + self.meter.gate.fault)
                return False
            now, index = pair
            first = self.meter.gate.first
            record = dict(event=kind, ns=reading["ns"], index=index, seq=reading["seq"])
            ok = True
            if kind in ("FIRST", "WATCH"):
                if self.last_watch is not None and now.hi - self.last_watch > BLIND:
                    ok = False
                self.last_watch = now.lo
            for key in ("ac", "bc"):
                source = self.latest[key]
                stamp = source["header"] or source["dds"]
                lo, hi, utc = dual_age(first, now, stamp)
                record[key] = (stamp, lo, hi, utc)
                # The original read preceded this secondary read. Check the
                # earlier endpoint as well so apparent recovery cannot admit it.
                ok = ok and reading["ns"] - stamp + first.real - first.hi >= EPS
                ok = ok and not self.meter.gate.fault and 0 <= lo <= utc <= hi <= LIMIT_NS
                ok = ok and stamp - first.real + first.lo - EPS >= first.hi
                ok = ok and source["hi"] - source["lo"] <= WIDTH
            record["accepted"] = ok
            self.dual.append(record)
            if not ok:
                self.trip("unproved dual age or watch gap")
            return ok


class ClockReader(Reader):
    """R21 supervisor with the same single stop callback and one executor."""

    def __init__(self, *args, pulse, identity, **kwargs):
        super().__init__(*args, **kwargs)
        if identity.run != self.boot:
            raise RuntimeError("wrong run")
        self.meter = Meter(pulse, identity, self.trip)
        self.watch = CheckedGuard(self.boot, self.stop, self.watch.alive, self.meter)

    def start(self):
        self.meter.start()
        super().start()

    def verify(self, event):
        if (
            self.error
            or self.watch.failure
            or not self.meter.thread.is_alive()
            or not self.thread.is_alive()
            or self.meter.capture(event) is None
        ):
            self.trip("clock prerequisite")
            raise RuntimeError("clock prerequisite unavailable")

    def enter(self, stamp):
        self.verify("ENTER")
        super().enter(stamp)

    def close(self):
        try:
            super().close()
        finally:
            self.meter.close()
