"""Crash-evident single-writer journal. This module cannot authorize or launch actions."""

import fcntl
import hashlib
import json
import os
import time
from pathlib import Path


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _encode(row):
    return (json.dumps(row, allow_nan=False, sort_keys=True) + "\n").encode()


def _write_once(path, raw):
    with path.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Journal:
    """Validate the entire prefix under flock. Never auto-complete a damaged tail.

    An immutable copy of the proposed prefix must reach disk before the live
    line. A surviving intent without a complete active line forces reconciliation.
    Consumers may only proceed after append returns and all live guards pass.
    """

    def __init__(self, path, check):
        self.path = Path(path)
        self.root = self.path.parent.resolve()
        self.check = check

    def _pair(self, n):
        return self.root / f"event.{n:03}.json", self.root / f"prefix.{n:03}.jsonl"

    def _digest(self, relative):
        path = (self.root / relative).resolve(strict=True)
        if Path(relative).is_absolute() or not path.is_relative_to(self.root):
            raise ValueError("evidence outside archive")
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def _load(self, stream):
        stream.seek(0)
        raw = stream.read()
        try:
            if not raw.endswith(b"\n"):
                raise ValueError("partial append")
            chunks = raw.splitlines(keepends=True)
            rows = [json.loads(x) for x in chunks]
        except ValueError:
            torn = self.root / ("torn." + _hash(raw))
            if not torn.exists():
                _write_once(torn, raw)
            raise
        status = self.check(rows)
        prefix = chunks[0]
        for n, row in enumerate(rows[1:], 1):
            audit, snap = self._pair(n)
            if row["seq"] != n or row["previous"] != _hash(prefix):
                raise ValueError("chain mismatch")
            if row["evidence"] != audit.name or row["digest"] != self._digest(audit.name):
                raise ValueError("receipt changed")
            files = json.loads(audit.read_bytes())["files"]
            if not files or any(self._digest(p) != h for p, h in files.items()):
                raise ValueError("source changed")
            prefix += chunks[n]
            if snap.read_bytes() != prefix:
                raise ValueError("prefix mismatch")
        if any(p.exists() for p in self._pair(len(rows))):
            raise ValueError("unreconciled intent")
        return rows, status, raw

    def read(self):
        with self.path.open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            return self._load(f)[:2]

    def append(self, entry, inputs):
        with self.path.open("r+b", buffering=0) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            rows, _, prior = self._load(f)
            n = len(rows)
            audit, snap = self._pair(n)
            if not inputs:
                raise ValueError("no evidence")
            files = {p: self._digest(p) for p in inputs}
            receipt = _encode(dict(seq=n, files=files, record=entry))
            row = {
                **entry,
                "seq": n,
                "ns": time.monotonic_ns(),
                "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                "clock": "monotonic_ns",
                "previous": _hash(prior),
                "evidence": audit.name,
                "digest": _hash(receipt),
            }
            self.check([*rows, row])
            payload = _encode(row)
            _write_once(audit, receipt)
            _write_once(snap, prior + payload)
            f.seek(0, os.SEEK_END)
            if f.write(payload) != len(payload):
                raise OSError("short append")
            os.fsync(f.fileno())
            _, status, raw = self._load(f)
            if raw != prior + payload:
                raise ValueError("unconfirmed append")
            return status
