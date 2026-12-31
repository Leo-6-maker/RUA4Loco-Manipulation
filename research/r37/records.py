"""Small lossless evidence helpers. No process or authorization side effects."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
J1 = ROOT / "reports/r36_joint/results/evidence"
REPORT = ROOT / "reports/r37"


def check(ok, label):
    if not ok:
        raise ValueError(label)


def data(path):
    with Path(path).open(encoding="utf-8") as stream:
        return json.load(stream)


def rows(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(obj):
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def create(path, content, mode=0o600):
    """No replacing an existing output. Sync both data and the new directory entry."""
    path = Path(path)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(content)
        f.flush()
        os.fsync(f.fileno())
    d = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


def save(path, obj):
    create(
        path,
        (
            json.dumps(obj, allow_nan=False, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode(),
    )


def csvfile(path, entries, columns=None):
    import io

    s = io.StringIO()
    columns = columns or list(dict.fromkeys(k for row in entries for k in row))
    check(columns, "empty export without schema")
    w = csv.DictWriter(s, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    for rec in entries:
        w.writerow(
            {
                k: (
                    "NA"
                    if v is None
                    else int(v)
                    if isinstance(v, bool)
                    else canonical(v).decode()
                    if isinstance(v, (list, tuple, dict))
                    else v
                )
                for k in columns
                for v in [rec.get(k)]
            }
        )
    create(path, s.getvalue().encode())
