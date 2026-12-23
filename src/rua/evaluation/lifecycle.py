"""Account for parents and required leaves independently. Never signal by name."""

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass


def outcome(parent, leaves, required, *, traceback=False, complete=True, forced=False):
    codes = [parent, *(leaves.get(name) for name in required)]
    if traceback or forced or any(code not in (None, 0) for code in codes):
        return "FAILED"
    if not complete or None in codes or not required:
        return "UNKNOWN"
    return "CLEAN"


@dataclass(frozen=True)
class Closure:
    code: int
    signals: tuple[str, ...]
    sent_ns: tuple[int, ...]


class Owned:
    """One cleanup request per direct child, with bounded group escalation."""

    def __init__(self):
        self.children = {}
        self.lock = threading.RLock()

    def start(self, args, **kw):
        with self.lock:
            proc = subprocess.Popen(args, start_new_session=True, **kw)
            self.children[proc] = None
            return proc

    def close(self, proc, timeout=10):
        with self.lock:
            if proc not in self.children:
                raise ValueError("unowned process")
            if self.children[proc] is not None:
                return self.children[proc]
            sent, when = [], []
            for sig, limit in ((signal.SIGINT, timeout), (signal.SIGTERM, 3), (signal.SIGKILL, 3)):
                if proc.poll() is not None:
                    break
                if os.getpgid(proc.pid) != proc.pid:
                    raise RuntimeError("lost session")
                when.append(time.monotonic_ns())
                sent.append(sig.name)
                if sig == signal.SIGINT:
                    proc.send_signal(sig)
                else:
                    os.killpg(proc.pid, sig)
                try:
                    proc.wait(timeout=limit)
                except subprocess.TimeoutExpired:
                    continue
            if proc.poll() is None:
                raise RuntimeError("unreaped child")
            self.children[proc] = Closure(proc.returncode, tuple(sent), tuple(when))
            return self.children[proc]
