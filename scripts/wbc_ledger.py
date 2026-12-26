"""Campaign authority: offline admission and append-only slot accounting."""

import os
import random
import shlex
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import run_sys0 as native
from check_e005 import lines, need, read, sha
from run_handoff import clear

from rua.evaluation.record import revision, write_json
from rua.harness.evidence import SCHEMA, canonical, digest
from rua.studio.feed import atomic

PIN = Path("configs/experiments/SYS0_R6_WBC.json")
CFG = read(PIN)
PLAN = CFG["full_plan_sha"]
ROOT = Path("outputs/SYS0-R6-WBC-HARNESS") / CFG["campaign_id"]
AUTH = ROOT / "authority"
OLD = Path("../rua-native-sys0/outputs/SYS0")
HISTORY = [OLD / "runs" / f for f in CFG["history"]]
BENCH = OLD / "bench" / CFG["bench"]
BIN = native.CACHE / CFG["build"] / "fixed"
WS = native.WS
LEDGER = ROOT / "events.jsonl"
STATE = ROOT / "state.json"
PINS = ROOT / "provider.json"
KEY = dict(schema=SCHEMA, full_plan_sha=PLAN, campaign_id=CFG["campaign_id"])
APP = "uv run --locked python scripts/run_wbc_harness.py"
GATES = ["S0", "P0", "H0", "H1", "W0", "H2", "H3", "W1", "G0", "D0", "K0", "F0", "V0", "R0", "Z0"]


def authority():
    need(
        CFG["schema"] == SCHEMA and PLAN == "b21125647d82e976e6f7f520c1a357fb7697f699", "authority"
    )

    def git(*args):
        return subprocess.check_output(["git", *args]).decode().strip()

    need(
        git("rev-parse", "research/sys0-r5-native-grasp-first")
        == CFG["baseline"]
        == git("rev-parse", "fdd0b60^{commit}"),
        "R5",
    )
    need(git("merge-base", CFG["baseline"], "HEAD") == CFG["baseline"], "ancestor")
    files = [
        "docs/plans/SYS0_R6_QUEUE.json",
        "docs/plans/SYS0_R6_NATIVE_CLOSED_LOOP.md",
        "docs/protocols/SYS0_R6_VALIDATION.md",
        "docs/plans/SYS0_R6_CASES.json",
    ]
    hashes = {}
    for name in files:
        p = AUTH / Path(name).name
        need(git("hash-object", str(p)) == git("rev-parse", f"{PLAN}:{name}"), "export")
        hashes[name] = sha(p)
    q = read(AUTH / "SYS0_R6_QUEUE.json")
    need(
        q["schema"] == read(AUTH / "SYS0_R6_CASES.json")["schema"] == SCHEMA
        and not q["resume"]["allow_v1"]
        and git("branch", "--show-current") == q["local_work_branch"],
        "v2 only",
    )
    need(sum(t["max_native_starts"] for t in q["tasks"]) == 44, "limits")
    return hashes


def provider(*, reconcile=None):
    docs = authority()
    need(
        not any(
            os.environ.get(k)
            for k in [
                "LD_PRELOAD",
                "RUA_PRIVATE_CACHE",
                "RUA_OVERLAY",
                "SYS0_SCENE",
                "RUA_TRACE",
                "ROS_DOMAIN_ID",
                "WBC_ROS_DOMAIN_ID",
            ]
        ),
        "foreign env",
    )
    need(
        "microsoft" in os.uname().release.lower() and shutil.disk_usage(ROOT).free > 4 * 1024**3,
        "host",
    )
    spec = clear()
    a, b = [read(p / "manifest.json") for p in HISTORY]
    for tag in (
        "pair",
        "trace_build",
        "inputs",
        "config",
        "protocol",
        "policy",
        "domain",
        "timestep",
        "layout2",
    ):
        need(spec[tag] == a[tag] == b[tag], tag)
    need(
        len(spec["inputs"]) == 17 and spec["domain"] == 72 and spec["timestep"] == 0.002,
        "installation",
    )
    build = read(OLD / "build" / CFG["build"] / "build.json")
    need(
        build["original"] == spec["pair"]["products"]["fixed"]
        and sha(BIN)
        == build["native"]
        == CFG["binary"]
        == a["sys0"]["binary"]
        == b["sys0"]["binary"],
        "sim",
    )
    need(all(sha(k) == build["headers"][str(k)] for k in native.HEADERS), "hand")
    receiver = BIN.parent / "receiver_test"
    need(sha(receiver) == build["test"], "receiver")
    subprocess.run([receiver], check=True)
    local = Path("outputs/SYS0/bench") / BENCH.name
    if not local.exists():
        local.parent.mkdir(parents=True, exist_ok=True)
        local.symlink_to(BENCH.resolve(), target_is_directory=True)
    need(local.resolve() == BENCH.resolve(), "model mapping")
    info = read(BENCH / "result.json")
    need(
        sha(BENCH / "go2_x5.xml")
        == info["model"]["xml"]
        == a["sys0"]["model"]
        == b["sys0"]["model"]
        and info["model"]["assets"] == native.asset_hashes(),
        "model",
    )
    need(
        sha(BENCH / "scene.xml") == sha(WS / native.r3.SCENE)
        and len(info["tests"]) == 9
        and all(t["passed"] for t in info["tests"]),
        "fixture",
    )
    need(
        sha(OLD / "plan.md") == native.CONFIG["plan_sha256"]
        and sha(Path("configs/experiments/E003.json")) == native.CONFIG["limits_sha256"],
        "inherited",
    )
    probes = ["scripts/native/" + v + "_probe.py" for v in ("sys0", "r2", "r1", "ros")] + [
        "src/rua/evaluation/r1_request.py"
    ]
    need(all(sha(Path(k)) == a["code"][k] == b["code"][k] for k in probes), "probe")
    libs = {str(p.relative_to(WS)): sha(p) for p in (WS / ".cache/ocs2").rglob("*.so")}
    need(len(libs) == 3, "cache")
    frozen = dict(
        **KEY,
        plan=docs,
        settings=sha(PIN),
        inputs=spec["inputs"],
        trace=spec["trace_build"]["products"],
        build=build,
        cache=libs,
        scene=sha(BENCH / "scene.xml"),
        model=info["model"],
        probe={k: sha(Path(k)) for k in probes},
        interface=sha(Path("scripts/run_sys0.py")),
        limits={k: sha(PIN.with_name(k + ".json")) for k in CFG["qualification"]},
    )
    if PINS.exists():
        pins = read(PINS)
        if reconcile is None and any(
            e["kind"] == "repair" and e["issue"] == "generated-artifact-accounting" for e in log()
        ):
            reconcile = read(ROOT / "cache-review.json")
        if reconcile is not None:
            from wbc_cache import collect

            need(
                reconcile["original"] == sha(PINS)
                and collect(WS / ".cache/ocs2") == reconcile["output"],
                "cache proof",
            )
            pins["cache"] = reconcile["cache"]
        need(digest(frozen) == digest(pins), "frozen area")
    spec.update(
        experiment_id=str(ROOT.relative_to("outputs")),
        build_id=CFG["binary"][:12],
        sys0=dict(a["sys0"], code=frozen["probe"]),
        harness=dict(**KEY, provider=digest(frozen)),
    )
    return frozen, spec


def schedule():
    rows = []

    def add(group, task, condition="nominal", arm="A", pair=None):
        i = 1 + sum(x["phase"] == group for x in rows)
        rows.append(
            dict(
                phase=group,
                slot=f"{group}-{i:02d}",
                idx=i,
                task=task,
                condition=condition,
                arm=arm,
                pair=pair,
                deadline=0.5,
            )
        )

    for task in CFG["W0"]:
        add("W0", task)
    for _ in range(10):
        add("F0", "stand")
    rng = random.Random(CFG["seed"])
    for pair in range(1, 7):
        for arm in rng.sample(["A", "B"], 2):
            add("R0", "stand", "nominal" if pair <= 3 else "stale", arm, pair)
    return rows


def log():
    history = lines(LEDGER) if LEDGER.exists() else []
    last = None
    for i, e in enumerate(history):
        need(
            all(e[k] == v for k, v in KEY.items()) and e["index"] == i and e["previous"] == last,
            "ledger",
        )
        last = digest(e)
    return history


def state():
    history = log()
    allocated = {}
    finished = {}
    gates = {}
    for e in history:
        if e["kind"] == "reserve":
            k = e["slot"]
            need(
                k not in allocated and e["role"] in schedule() and k == e["role"]["slot"], "unique"
            )
            allocated[k] = e
        if e["kind"] == "finish":
            k = e["slot"]
            need(k in allocated and k not in finished, "outcome")
            finished[k] = e
        if e["kind"] == "gate":
            gates[e["stage"]] = e
    return dict(
        **KEY,
        ledger_digest=digest(history),
        frozen_manifest=sha(PINS) if PINS.exists() else None,
        approved_phase_build={k: v["git_commit"] for k, v in gates.items()},
        allocated=list(allocated),
        pending=sorted(set(allocated) - set(finished)),
        gates={k: v["status"] for k, v in gates.items()},
        last_run=next((e.get("run") for e in reversed(history) if e.get("run")), None),
        remaining=44 - len(allocated),
    )


def checkpoint():
    s = state()
    atomic(STATE, s)
    todo = next((e["next"] for e in reversed(log()) if e.get("next")), APP + " resume")
    if s["pending"]:
        todo = APP + " resume"
    text = [
        "# SYS0-R6 v2 · c02",
        "",
        s["last_run"] or "No run",
        f"{len(s['allocated'])}/44 · 余量不转让",
        str(s["gates"]),
        str(s["pending"]),
        f"下一条命令 `{todo}`",
    ]
    tmp = ROOT / "NEXT.tmp"
    tmp.write_text("\n\n".join(text) + "\n")
    tmp.replace(ROOT / "NEXT.md")


def check():
    s = state()
    if LEDGER.exists():
        need(
            read(STATE) == s and not s["pending"], "identity or pending, reconcile without dispatch"
        )
        need(log()[0]["frozen"] == sha(PINS), "pin")
    for e in log():
        for file, h in e.get("proof", {}).items():
            need(sha(ROOT / file) == h, file)
    return s


def record(kind, files=(), **data):
    history = log()
    obj = dict(
        **KEY,
        kind=kind,
        previous=digest(history[-1]) if history else None,
        index=len(history),
        utc=datetime.now(UTC).isoformat(),
        **revision(),
        command=shlex.join(["uv", "run", "--locked", "python", *sys.argv]),
        proof={str(f.relative_to(ROOT)): sha(f) for f in files},
        **data,
    )
    with LEDGER.open("ab", buffering=0) as f:
        row = (canonical(obj) + "\n").encode()
        need(f.write(row) == len(row), "ledger")
        os.fsync(f.fileno())
    checkpoint()


def bootstrap():
    need(not LEDGER.exists() and not PINS.exists(), "existing ledger")
    frozen, _ = provider()
    for p in HISTORY:
        for k, v in read(p / "hashes.json").items():
            need(sha(p / k) == v, k)
        native.r3.qualified(p, "fixed")
    write_json(PINS, frozen)
    write_json(ROOT / "slots.json", dict(**KEY, order=schedule(), no_replacement=True))
    record(
        "gate",
        [PINS, ROOT / "slots.json"],
        stage="S0",
        frozen=sha(PINS),
        status="PASS",
        next=APP + " replay",
    )
    record(
        "gate", stage="P0", status="PASS", scope="existing SYS0 unloaded only", next=APP + " replay"
    )
