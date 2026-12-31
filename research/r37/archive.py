"""Verify published bytes, source/review binding and single-use launch timelines.

Standard library, no plant imports. The local raw files, Git ref and GitHub
attestations are separate trust anchors. This verifier does not replace them.
"""

import hashlib
import json
from datetime import datetime
from itertools import pairwise

from .records import REPORT, ROOT, check, data, rows, sha

MANIFEST = REPORT / "manifest.json"
GRANT = ROOT / "reports/audit_r37/CONDITIONAL.json"


def inventory():
    public = [ROOT / p for p in ("research/r37", "tests/r37", "reports/audit_r37", "reports/r37")]
    sources = [
        ROOT / n
        for n in ("docs/plans/R37_12H.md", "scripts/check_r37_plan.py", "tests/test_r37_plan.py")
    ]
    for area in public:
        sources.extend(
            p
            for p in area.rglob("*")
            if p.is_file() and p != MANIFEST and "__pycache__" not in p.parts and p.suffix != ".pyc"
        )
    check(all(x.resolve() == x for x in sources), "linked public file")
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted(sources)}


def watch(stage, header, binding):
    """Check lifecycle receipt order against published dispatch and settlement times."""
    log = REPORT / stage / "watch.jsonl"
    events = [json.loads(line) for line in log.read_bytes().splitlines()]
    cutoff = binding["hard_utc"]
    time = datetime.fromisoformat
    for a, b in pairwise(events):
        check(
            a["mono_ns"] <= b["mono_ns"] and time(a["at_utc"]) <= time(b["at_utc"]),
            "non-monotone monitor",
        )
    first, last = events[0], events[-1]
    check(
        first["stage"] == "consumed"
        and first["receipt"] == header["spent"]
        and first["cells"] == header["assigned"]
        and first["phase"] == stage,
        "wrong consumption",
    )
    check(
        time(binding["T0"]) <= time(header["consumed_utc"]) <= time(first["at_utc"])
        and time(header["consumed_utc"]).timestamp() <= header["reserved"]["latest"],
        "expired stage",
    )
    check(
        last["stage"] == "returned"
        and last["phase"] == stage
        and last["consumed"]
        and last["free"]
        and time(last["at_utc"]) < time(cutoff["exit"]),
        "monitor return",
    )
    check(sum(z["stage"] == "consumed" for z in events) == 1, "duplicate consumption")
    sequence = [
        (z["stage"], z["order"]) for z in events if z["stage"] in {"begin", "spawn", "sealed"}
    ]
    expected = [
        (action, n)
        for n in range(1, 1 + header["assigned"])
        for action in ("begin", "spawn", "sealed")
    ]
    check(sequence == expected[: len(sequence)], "gap, overlap or repeat")
    ledger = rows(log.with_name("ledger.csv"))
    for z in events:
        if z["stage"] == "spawn":
            r = ledger[z["order"] - 1]
            check(
                r["dispatched"] == "1"
                and time(r["dispatched_utc"]) <= time(z["at_utc"]) < time(cutoff["no_new"]),
                "wrong start",
            )
        if z["stage"] == "sealed":
            r = ledger[z["order"] - 1]
            check(
                r["finished"] == "1" and time(r["sealed_utc"]) <= time(z["at_utc"]), "wrong closure"
            )
    if header["complete"]:
        check(
            sequence == expected
            and len(events) == len(sequence) + 3
            and not last["stop"]
            and events[-2]["stage"] == "complete"
            and events[-2]["seal"] == header["batch"],
            "wrong completed batch",
        )
    else:
        check(last["stop"] and header.get("stop"), "unverified halt")
    return last["at_utc"]


def audit(stage):
    protocol = data(GRANT)
    spec = next(q for q in protocol["phases"] if q["stage"] == stage)
    root = REPORT / stage
    q = REPORT / "acceptance" / stage
    raw = data(root / "stage.json")
    b = data(q / "binding.json")
    exe = REPORT / f"execution-{stage}.json"
    e = data(exe)
    check(
        all(raw[k] == b[k] for k in ("M", "H", "E", "stage", "session", "execution", "grant")),
        "review points to another run",
    )
    check(
        raw["binding"] == sha(q / "binding.json")
        and raw["execution"] == sha(exe)
        and raw["grant"] == sha(GRANT),
        "review digest",
    )
    check(
        raw["assigned"] == spec["cells"]
        and raw["assignment"] == b["allocation"] == e["matrices"][stage]
        and b["matrix"] == spec["sha256"] == sha(ROOT / spec["path"]),
        "allocation",
    )
    check(
        set(b["groups"]) == {g + ".json" for g in protocol["evidence_groups"]}
        and all(sha(q / f) == h for f, h in b["groups"].items()),
        "acceptance record",
    )
    check(
        b["behavior"] == e["behavior"]
        and b["protocol"] == sha(ROOT / protocol["plan"])
        and b["endpoints"] == sha(REPORT / "ENDPOINTS.md"),
        "method drift",
    )
    source = data(q / "sources.json")["ci"]
    check(
        source["head_sha"] == raw["E"]
        and source["id"] == raw["ci"]["E"]
        and source["conclusion"] == "success",
        "unbound E build",
    )
    check(
        raw["raw_index"] == sha(root / "raw_index.csv")
        and raw["n_raw"] == len(rows(root / "raw_index.csv")),
        "raw index",
    )
    index = {z["key"]: z["file_sha256"] for z in rows(root / "raw_index.csv")}
    check(len(index) == raw["n_raw"] and index["rows.json"] == raw["rows"], "sealed rows")
    if stage == "V":
        g = REPORT / "G2.json"
        d = data(REPORT / "D/stage.json")
        prior = data(g)
        check(e["prior"] == b["G2"] == dict(prior, G2_SHA=sha(g)), "wrong predecessor")
        check(
            all(prior["D_" + k] == d[k] for k in ["batch", "spent", "rows"])
            and prior["D_execution"] == d["E"]
            and prior["D_review"] == d["Q"],
            "wrong D receipt",
        )
        check(all(sha(ROOT / k) == v for k, v in prior["reviewed"].items()), "changed D evidence")
        check(
            data(REPORT / "execution-D.json")["behavior"] == b["behavior"]
            and prior["revisions"] == 0,
            "unexpected revision",
        )
    return dict(
        stage=stage,
        batch=raw["batch"],
        spent=raw["spent"],
        E=raw["E"],
        Q=raw["Q"],
        returned=watch(stage, raw, b),
    )


def verify():
    ref = data(MANIFEST)
    files = inventory()
    check(files == ref["files"], "published file or membership changed")
    stages = [audit(phase) for phase in ("D", "V")]
    check(
        stages == ref["stages"]
        and stages[0]["returned"] < data(REPORT / "V/stage.json")["consumed_utc"],
        "stage order",
    )
    print(
        "SHA256",
        len(files),
        "public files. D and V ordered. Manifest",
        hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
    )


if __name__ == "__main__":
    verify()
