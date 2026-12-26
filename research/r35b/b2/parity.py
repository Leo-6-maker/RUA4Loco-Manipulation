"""Compare same-route R34 records from origin, then compare only matched A/B slices."""

import csv
import hashlib
import math
import struct
from itertools import zip_longest

from .intake import ORIGIN, SLICES, allocation, digest, require

BINARY = {
    "states.bin": struct.Struct("<64d"),
    "ticks.bin": struct.Struct("<24d"),
    "feed.bin": struct.Struct("<52dQ"),
    "policy.bin": struct.Struct("<12d"),
}
MASKED = allocation()["masked"]
HEADER = {
    "events.csv": "tick step sim_time mono_ns event id epoch dx dy dz dur grip".split(),
    "decisions.csv": "tick arrival_ns decision_ns phase".split(),
    "markers.csv": "step cycle event".split(),
}


def records(folder, name):
    """Yield absolute sample step and original column labels with exact canonical bytes."""
    if name in BINARY:
        fmt = BINARY[name]
        indices = tuple(i for i in range(fmt.size // 8) if i not in MASKED[name])
        with (folder / name).open("rb") as stream:
            for index, data in enumerate(iter(lambda: stream.read(fmt.size), b"")):
                require(len(data) == fmt.size, "partial binary record")
                values = fmt.unpack(data)
                require(all(map(math.isfinite, values)), "invalid numeric record")
                if name == "states.bin":
                    step = index
                    require(values[0] == step, "missing physical step")
                elif name == "ticks.bin":
                    step = index * 5 // 2
                    require(values[0] == step and values[1] == index, "missing control step")
                else:
                    step = ORIGIN + 5 * index
                    if name == "policy.bin":
                        require(values[8] == 0, "policy payload contains a credential")
                    else:
                        require(values[0] == index, "missing observation")
                if step >= ORIGIN:
                    yield step, indices, b"".join(data[8 * i : 8 * i + 8] for i in indices)
        return
    with (folder / name).open(newline="", encoding="utf8") as f:
        reader = csv.DictReader(f)
        require(reader.fieldnames == HEADER[name], "invalid timeline header")
        labels = tuple(k for k in HEADER[name] if k not in MASKED.get(name, ()))
        for index, row in enumerate(reader):
            require(None not in row and None not in row.values(), "partial text record")
            if name == "decisions.csv":
                require(int(row["tick"]) == index, "missing phase")
                step = ORIGIN + 5 * index
            elif row["step"] == "END" and name == "markers.csv":
                step = int(row["cycle"]) * 5 // 2
            else:
                step = int(row["step"])
            if step >= ORIGIN:
                yield step, labels, tuple(row[k] for k in labels)


def canonical(record):
    if isinstance(record, bytes):
        return record
    # NUL-free CSV fields, record separators and fixed column order are part of the schema.
    require(not any("\0" in v or "\n" in v or "\r" in v for v in record), "bad field")
    return ("\0".join(record) + "\n").encode()


def segment_hashes(folder):
    hashes = {}
    for label, (stream, start, end, _, length) in SLICES.items():
        acc = hashlib.sha256()
        n = 0
        for step, _, value in records(folder, stream + ".bin"):
            if start <= step < end:
                acc.update(value)
                n += 1
        require(n == length, "missing matched segment")
        hashes[label] = acc.hexdigest()
    return hashes


def difference(left, right, name):
    counts = [0, 0]
    hashes = [hashlib.sha256(), hashlib.sha256()]
    first = None
    max_abs = None
    mismatches = 0
    for index, (a, b) in enumerate(zip_longest(records(left, name), records(right, name))):
        for side, item in enumerate((a, b)):
            if item is not None:
                hashes[side].update(canonical(item[2]))
                counts[side] += 1
        if a == b:
            continue
        mismatches += 1
        if a is None or b is None:
            if first is None:
                first = dict(step=(a or b)[0], row=index, column="length")
            continue
        for j, label in enumerate(a[1]):
            if name in BINARY:
                x, y = (item[2][8 * j : 8 * j + 8] for item in (a, b))
                if x == y:
                    continue
                x, y = (struct.unpack("<d", v)[0] for v in (x, y))
            else:
                x, y = a[2][j], b[2][j]
                if x == y:
                    continue
            if first is None:
                first = dict(step=min(a[0], b[0]), row=index, column=label)
            try:
                delta = abs(float(x) - float(y))
            except ValueError:
                continue
            require(math.isfinite(delta), "invalid delta")
            max_abs = max(max_abs or 0, delta)
    return dict(
        equal=not mismatches and all(counts),
        first=first,
        mismatches=mismatches,
        max_abs=max_abs if mismatches else 0,
        counts=counts,
        raw_sha256=[digest(d / name) for d in (left, right)],
        normalized_sha256=[h.hexdigest() for h in hashes],
    )


def compare(left, right):
    streams = {name: difference(left, right, name) for name in (*BINARY, *HEADER)}
    return dict(equal=all(item["equal"] for item in streams.values()), streams=streams)
