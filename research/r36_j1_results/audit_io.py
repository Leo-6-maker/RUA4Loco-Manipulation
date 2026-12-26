"""Read-only, CPU postprocessing of the spent J1 campaign. No runtime import."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path

MAIN = "34134040553ef248398bae335af6165c7078a038"
EXEC = "641cb64f34b5495aa064413d1d08fbabdb8294a4"
EVIDENCE = "686c2040e73bca95d0be435ac08a90ee9d55b1c9"
LOCK = "78d6d4687c16398d845f2b6b020cb0507bbd97def8ac41e4230b38f131d895cb"
PILOT = "41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a"
BINDING = "ada4770b58e159644df220db9a630bdd0442d1ffdde9106e84d4cce66fb925ee"
ARMS = {
    "S": ("B1", "R0"),
    "00": ("H1", "R0"),
    "10": ("H2", "R0"),
    "01": ("H1", "R1"),
    "11": ("H2", "R1"),
}
META = (
    "order",
    "block_id",
    "position",
    "arm",
    "template",
    "stratum",
    "xr_added_ms",
    "phase",
    "shift",
    "origin_step",
    "vision_seed",
    "policy",
    "scheduler",
    "run_id",
)
ROOT = Path(__file__).resolve().parents[2]


def check(test, message):
    if not test:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(path):
    check(not path.is_symlink() and path.is_file(), f"not a regular original: {path.name}")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def encode(data):
    return json.dumps(data, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def reject(token):
    raise ValueError(f"invalid constant {token}")


def unique(items):
    val = dict(items)
    check(len(val) == len(items), "duplicate key")
    return val


def parse(data):
    return json.loads(data, object_pairs_hook=unique, parse_constant=reject)


def read(path):
    check(not path.is_symlink(), "linked input")
    return parse(path.read_bytes())


def write(path, data):
    with path.open("x", encoding="utf-8", newline="") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)
        f.write("\n")


def read_csv(path):
    check(not path.is_symlink(), "linked input")
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        names = reader.fieldnames
        check(names and len(names) == len(set(names)), "invalid csv header")
        rows = list(reader)
        check(all(None not in e and None not in e.values() for e in rows), "ragged csv")
        return rows


def csv_value(value):
    if isinstance(value, (list, dict, tuple)):
        return encode(value).decode()
    if value is None:
        return "NA"
    if type(value) is bool:
        return int(value)
    if isinstance(value, float):
        check(math.isfinite(value), "nonfinite")
    return value


def table(path, rows, first=()):
    columns = list(dict.fromkeys([*first, *(k for row in rows for k in row)]))
    with path.open("x", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        for row in rows:
            w.writerow({k: csv_value(row.get(k)) for k in columns})


def design(base):
    """Expand in source order, keeping string arms, independently of the runner."""
    pilot = base / "reports/r36b/inputs/PILOT32.csv"
    check(digest(pilot) == PILOT, "pilot bytes")
    out = []
    for b in read_csv(pilot):
        for i in range(1, 6):
            order = len(out) + 1
            arm = b[f"arm_{i}"]
            kind, sched = ARMS[arm]
            phase, shift, delay = map(int, (b["phase"], b["shift"], b["xr_added_ms"]))
            out.append(
                dict(
                    order=order,
                    block_id=b["block_id"],
                    position=i,
                    arm=arm,
                    template=b["template"],
                    stratum=b["stratum"],
                    phase=phase,
                    shift=shift,
                    origin_step=(2300 + shift) * 5 // 2,
                    relative_rl_phase=(phase - 2300 - shift) % 4,
                    vision_seed=int(b["vision_seed"]),
                    policy=kind,
                    scheduler=sched,
                    xr_added_ms=delay,
                    delay_ms=delay,
                    duration_ticks=4200,
                    init_grip=0.044,
                    async_rt=True,
                    transport="xr",
                    layout="parallel",
                    obs_mode="deployable",
                    max_recoveries=3,
                    skills="G1",
                    physical_authorized=0,
                    run_id=sha(f"{PILOT}/{order}".encode())[:24],
                )
            )
    check(len(out) == 160, "assignment count")
    return out


def verify_design(base, root):
    assigned = read(root / "assigned.json")
    scripts = {}
    for expected, cell in zip(design(base), assigned, strict=True):
        lines = cell["disturbances"]
        check(scripts.setdefault(cell["template"], lines) == lines, "script changed")
        expected.update(disturbances=lines, script_sha256=sha(("\n".join(lines) + "\n").encode()))
        check(encode(cell) == encode(expected), f"foreign allocation {expected['order']}")
    check(sha(encode(assigned)) == digest(root / "assigned.json"), "allocation hash")
    return assigned


def verify_map(root, files):
    check(files, "missing seal map")
    for name, h in files.items():
        check(
            Path(name).name == name and ".." not in name and digest(root / name) == h,
            f"bad seal {root.name}/{name}",
        )


def raw_index(root):
    """Hashes only, including per-cell private cache copies. Never export bytes."""
    output = []
    for path in sorted(root.rglob("*")):
        check(not path.is_symlink(), "unexpected link")
        if path.is_dir():
            continue
        output.append(
            dict(
                path=path.relative_to(root).as_posix(),
                size=path.stat().st_size,
                sha256=digest(path),
            )
        )
    return output
