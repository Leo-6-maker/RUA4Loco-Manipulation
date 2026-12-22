"""Local R7 provenance and immutable outputs. No simulator launch or ROS imports."""

import csv
import hashlib
import json
import os
import random
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from rua.evaluation.record import revision, run_dir
from rua.harness.evidence import canonical, digest
from rua.studio.feed import atomic


def require(ok, why):
    if not ok:
        raise ValueError(str(why))


def read(path):
    return json.loads(path.read_bytes())


def lines(path):
    with path.open("rb") as stream:
        return [json.loads(row) for row in stream]


def sha(path):
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def write(path, data):
    with path.open("x", encoding="utf8") as out:
        out.write(canonical(data) + "\n")


def rows(path, data):
    data = list(data)
    with path.open("x", newline="", encoding="utf8") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=list(dict.fromkeys(k for row in data for k in row)), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(data)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


CONFIG = Path("configs/experiments/SYS0_R7.json")
CFG = read(CONFIG)
BASE = Path("../rua-r6-wbc")
R6 = BASE / "outputs/SYS0-R6-WBC-HARNESS/c02"
SPEC = read(Path("configs/experiments/SYS0_R6_WBC.json"))
BENCH = Path("../rua-native-sys0/outputs/SYS0/bench") / SPEC["bench"]
WS = Path("../wbc_mujoco_minimal").resolve()
ARCHIVE = BASE / "outputs/SYS0/archive" / CFG["r6_archive"]
ROOT = Path("outputs/SYS0-R7") / CFG["campaign"]
PLAN = ROOT / "authority/SYS0-R7-WBC-Harness-Plan.md"
LEDGER = ROOT / "ledger.jsonl"
APP = "uv run --locked python scripts/run_r7.py"
SCOPE = dict(
    schema=CFG["schema"], plan=CFG["plan_sha256"], base=CFG["r6_base"], campaign=CFG["campaign"]
)


def slots():
    n = 0
    rng = random.Random(CFG["pair_seed"])
    order = rng.sample(["AB", "BA"], 2) + rng.sample(["AB", "BA"], 2)
    require(order == CFG["pair_order"], "order")
    for group, cap in CFG["max_starts"].items():
        for i in range(cap):
            n += 1
            role = dict(slot=f"{group}-{i + 1:02}", group=group)
            if group == "R1":
                j = i // 2
                role.update(
                    pair=j + 1,
                    arm=order[j][i % 2],
                    condition="nominal" if j < 2 else "stale",
                    order=order[j],
                )
            yield role
    require(n == 20, "budget")


def verify():
    require(git("branch", "--show-current") == "research/sys0-r7-effect-harness", "branch")
    require(
        git("rev-parse", "research/sys0-r6-wbc-harness")
        == SCOPE["base"]
        == git("merge-base", "HEAD", SCOPE["base"]),
        "base",
    )
    require(
        sha(PLAN) == SCOPE["plan"] and sha(R6 / "SHA256SUMS.txt") == CFG["r6_sha256sums"],
        "pinned evidence",
    )
    require(
        git("remote", "get-url", "origin")
        .removesuffix(".git")
        .endswith("Leo-6-maker/RUA4Loco-Manipulation"),
        "remote",
    )
    for path in (
        "docs/plans/SYS0_R6_NATIVE_CLOSED_LOOP.md",
        "docs/protocols/SYS0_R6_VALIDATION.md",
        "docs/plans/SYS0_R6_QUEUE.json",
        "docs/plans/SYS0_R6_CASES.json",
    ):
        require(
            git("rev-parse", SPEC["full_plan_sha"] + ":" + path)
            == git("hash-object", str(R6 / "authority" / Path(path).name)),
            "prior plan",
        )
    require(
        sha(R6 / "authority/SYS0_R6_CASES.json")
        == sha(Path("outputs/SYS0-R6-WBC-HARNESS/c02/authority/SYS0_R6_CASES.json")),
        "cases",
    )
    return list(slots())


def ledger():
    events = lines(LEDGER) if LEDGER.exists() else []
    previous = None
    for i, row in enumerate(events):
        require(
            all(row[k] == v for k, v in SCOPE.items())
            and row["index"] == i
            and row["previous"] == previous,
            "campaign chain",
        )
        require(row["configuration"] == sha(CONFIG), "configuration changed")
        for name, h in row["proof"].items():
            require(sha(ROOT / name) == h, name)
        previous = digest(row)
    return events


def source(stage):
    return ROOT / next(e for e in reversed(ledger()) if e["stage"] == stage)["folder"]


def stage_dir(stage):
    verify()
    done = {r["stage"] for r in ledger()}
    require("Z0" not in done, "campaign closed")
    require(stage not in done, "completed stage")
    out = run_dir(ROOT, stage)
    print(out, flush=True)
    write(
        out / "invocation.json", dict(**SCOPE, **revision(), stage=stage, configuration=sha(CONFIG))
    )
    return out


def finish(stage, folder, status, reason, then="inspect"):
    events = ledger()
    require(not any(e["stage"] == stage for e in events), "completed stage")
    files = {
        str(p.relative_to(ROOT)): sha(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }
    item = dict(
        **SCOPE,
        **revision(),
        configuration=sha(CONFIG),
        utc=datetime.now(UTC).isoformat(),
        index=len(events),
        previous=digest(events[-1]) if events else None,
        stage=stage,
        folder=str(folder.relative_to(ROOT)),
        status=status,
        reason=reason,
        proof=files,
    )
    with LEDGER.open("ab", buffering=0) as stream:
        data = (canonical(item) + "\n").encode()
        require(stream.write(data) == len(data), "ledger")
        os.fsync(stream.fileno())
    events.append(item)
    gates = {v["stage"]: v["status"] for v in events}
    state = dict(
        **SCOPE,
        gates=gates,
        remaining=CFG["max_starts"],
        pending=[],
        starts=0,
        ledger=digest(events),
        next=APP + " " + then,
    )
    atomic(ROOT / "state.json", state)
    doc = [
        "# SYS0-R7 · g01",
        "仅审计和回放。禁止恢复 R6 或在途命令。原生启动 0/20，未用槽不可转借。",
        *(f"- {v['stage']}　{v['status']}　{v['reason']}" for v in events),
        "",
        f"下一条只读命令 `{state['next']}`",
    ]
    temp = ROOT / "NEXT.tmp"
    temp.write_text("\n".join(doc) + "\n")
    temp.replace(ROOT / "NEXT.md")
    print(stage, status, reason)
