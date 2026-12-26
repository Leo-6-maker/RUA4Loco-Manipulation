"""B-side CPU intake for review, with no simulation, control or transport imports."""

import csv
import hashlib
import itertools
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MATRIX = HERE / "matrix.json"
MANIFEST = ROOT / "reports/r35b/b2/manifest.json"
CASES = {"F1": "delivery", "F2": "delivery", "F8": "floor_refusal", "F7": "time_refusal"}
ROUTES = ("reference", "direct", "xr")
GOAL = (0.425, 0.9)
ORIGIN = 5750
FORK = 21435
HOLD_END = FORK + 120
A_FILES = ("contract.json", "inputs.json", "judge.json", "trace_hashes.csv")
F7_REASON = "unrecoverable_time_infeasible_b"
F8_REASON = "unrecoverable_midgap_floor_drop"
# testbed34 only. F7 is the original dev_calibrate34 family selected by
# run_confirm34 at index 0. Never derive inputs from an agent result.
INIT = "CUBE_INIT 0.435 0.000 0.522"
NUDGE = "ON_EVENT release_b 460 64 WRENCH target_cube 0.0 1.32 0.0 0 0 0"
SCRIPTS = {
    "F1": [INIT],
    "F2": ["CUBE_INIT 0.435 -0.112 0.522", NUDGE],
    "F8": [INIT, "ON_EVENT carry_walk_start 1250 300 GRIP_SLIP 0.044"],
    "F7": [
        INIT,
        "ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044",
        "ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0.0 -1.20 0.0 0 0 0",
        NUDGE,
    ],
}
# Cross-tree comparison never treats the retained R34 solver targets during
# HOLD as actual latch angles. Segment ends are exclusive absolute steps.
SLICES = {
    "states_pre": ("states", ORIGIN, FORK, "0:63", FORK - ORIGIN),
    "states_hold": ("states", FORK, HOLD_END, "0:63", 120),
    "ticks_pre": ("ticks", ORIGIN, FORK, "0:3+4:24", (FORK - ORIGIN) * 2 // 5),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink(), f"missing or linked {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    out = {}
    for k, v in pairs:
        require(k not in out, "duplicate key")
        out[k] = v
    return out


def load(path):
    require(path.is_file() and not path.is_symlink(), f"missing or linked {path.name}")
    data = json.loads(path.read_bytes().decode("utf-8"), object_pairs_hook=unique)
    json.dumps(data, allow_nan=False)
    return data


def same(x, y):
    """No bool/int coercion, no silent float rounding."""
    return json.dumps(x, sort_keys=True, allow_nan=False) == json.dumps(
        y, sort_keys=True, allow_nan=False
    )


def settings():
    return dict(
        plant="testbed34",
        skill="G1",
        arm="H1",
        scheduler="R0",
        layout="parallel",
        obs_mode="oracle",
        seed=0,
        phase=0,
        shift=0,
        init_grip=0.044,
        async_rt=False,
        delay_ms=0,
        deadline_ticks=4200,
        goal_xy=list(GOAL),
        max_retries=3,
        origin_step=ORIGIN,
        physical_window=[20900, 21000],
        claim_window="[5*t-100,5*t)",
        max_xy_m=0.015,
        max_speed_exclusive_m_s=0.015,
        max_capture_age_ms=25,
        hold_steps=120,
        stance_steps=55,
    )


def allocation():
    cells = []
    pairs = []
    for family, category in CASES.items():
        ids = []
        for route in ROUTES:
            identity = sha(f"r35b-g3:{family}:{route}:0".encode())[:24]
            ids.append(identity)
            cells.append(
                dict(
                    run_id=identity,
                    family=family,
                    transport=route,
                    condition=category,
                    script_sha256=sha(("\n".join(SCRIPTS[family]) + "\n").encode()),
                )
            )
        pairs.extend([list(pair) for pair in itertools.combinations(ids, 2)])
    return dict(
        schema="r35b-g3-v1",
        fixed=settings(),
        cells=cells,
        pairs=pairs,
        masked={
            "feed.bin": [3, 52],
            "policy.bin": [8],
            "events.csv": ["mono_ns"],
            "decisions.csv": ["arrival_ns", "decision_ns"],
            "ticks.bin": [3],
            "states.bin": [63],
        },
        reference_slices={k: list(v) for k, v in SLICES.items()},
    )


def preflight():
    registration = load(MANIFEST)
    require(
        registration["approval"] is None and registration["physical_runs"] == 0,
        "preparation cannot grant launch authority",
    )
    require(same(load(MATRIX), allocation()), "matrix differs from frozen design")
    # Keep the G2 follow-up manifest immutable. Verify its identity and
    # overlay only explicitly superseded B1.3 implementation pins.
    require(
        digest(MANIFEST) == "6b14017dc53762930e031366bed5c31d3538a93f95a2b4bd8345dd6ed5542256",
        "old B2 manifest",
    )
    changes = load(ROOT / "reports/r35b/b13/compat.json")
    files = {**registration["sha256"], **changes["sha256"]}
    for required in (
        "research/r35b/b2/matrix.json",
        "research/r34/policies34.py",
        "research/r34/common34.py",
        "research/r34/scenes/scene_two_station.xml",
        "research/r34/results/build_sha.json",
        "research/r35b/judge.py",
        "research/r35b/payload.py",
        "src/rua/backends/admission.py",
        "src/rua/backends/system0.py",
        "src/rua/harness/receipts.py",
        "src/rua/harness/mobile.py",
        "research/r35b/xr.py",
        "research/r35b/settle.py",
    ):
        require(required in files, "unlocked dependency")
    for relative, expected in files.items():
        path = ROOT / relative
        require(
            path.resolve().is_relative_to(ROOT) and digest(path) == expected,
            f"dependency mismatch {relative}",
        )
    return registration


def select(document, path):
    """A reviewer-provided path is a sequence of dictionary keys and array indices."""
    require(isinstance(path, list) and path, "empty selector")
    for part in path:
        require(
            (isinstance(document, dict) and isinstance(part, str) and part in document)
            or (isinstance(document, list) and type(part) is int and 0 <= part < len(document)),
            "selector outside input",
        )
        document = document[part]
    return document


def inspect_bundle(directory, review):
    """Compare approved bytes against a B-side map. This never approves the map.

    The A exporter has no reviewed wire schema yet. Paths and CSV column names
    are supplied in a separate map. No Python modules are loaded from A.
    """
    require(directory.is_dir() and not directory.is_symlink(), "v2 directory required")
    require(set(review["files"]) == set(A_FILES), "v2 requires exactly four pinned files")
    for key in ("a_sha", "b_sha", "integration_sha"):
        require(re.fullmatch("[0-9a-f]{40}", review[key]) and int(review[key], 16), "full SHA")
    require(review["matrix_sha256"] == digest(MATRIX), "wrong matrix")
    for name in A_FILES:
        require(digest(directory / name) == review["files"][name], f"v2 digest {name}")
    contract, inputs, judge = (load(directory / name) for name in A_FILES[:3])
    selectors = review["selectors"]

    def value(doc, key):
        return select(doc, selectors[key])

    require(same(value(contract, "version"), 2), "v1 or unsupported contract")
    task = value(inputs, "opaque_id")
    require(
        isinstance(task, str)
        and re.fullmatch(r"[a-z0-9_-]{8,96}", task)
        and not re.search("f[1278]|c34|refus|hold|arm|base|success|abort|oracle", task),
        "nonopaque input",
    )
    require(value(judge, "judge_id") == task, "wrong reference")
    require(same(value(inputs, "script"), SCRIPTS["F7"]), "unreviewed simulator script")
    for key, expected in (
        ("goal_xy", list(GOAL)),
        ("phase", 0),
        ("shift", 0),
        ("seed", 0),
        ("layout", "parallel"),
        ("obs_mode", "oracle"),
        ("arm", "H1"),
        ("scene_sha256", digest(ROOT / "research/r34/scenes/scene_two_station.xml")),
    ):
        require(same(value(inputs, key), expected), f"invalid {key}")
    for key, expected in (
        ("reason", F7_REASON),
        ("origin_step", ORIGIN),
        ("tick", 3137),
        ("step", FORK),
        ("hold_steps", 120),
        ("remaining", 10.63),
        ("estimate", 10.8),
    ):
        require(same(value(judge, key), expected), f"invalid judge {key}")
    fields = review["trace_columns"]
    require(
        set(fields) == {"id", "stream", "start", "end", "columns", "count", "order", "sha256"}
        and len(set(fields.values())) == len(fields),
        "ambiguous trace schema",
    )
    hashes = {}
    with (directory / A_FILES[3]).open(newline="", encoding="utf8") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        require(
            len(set(header)) == len(header) and set(fields.values()) <= set(header), "trace header"
        )
        for original in reader:
            require(None not in original and None not in original.values(), "short trace row")
            row = {k: original[v] for k, v in fields.items()}
            if row["id"] != task:
                continue
            for label, (stream, start, end, cols, n) in SLICES.items():
                if (row["stream"], row["start"], row["end"]) != (stream, str(start), str(end)):
                    continue
                require(
                    label not in hashes
                    and row["columns"] == cols
                    and row["count"] == str(n)
                    and row["order"] == "<f8"
                    and re.fullmatch("[a-f0-9]{64}", row["sha256"]),
                    "ambiguous or truncated reference",
                )
                hashes[label] = row["sha256"]
    require(set(hashes) == set(SLICES), "missing F7 matched segment")
    # Neither selectors, incoming task metadata nor reference hashes are policy inputs.
    return hashes
