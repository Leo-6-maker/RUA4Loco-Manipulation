"""Prefix replay through the real class dispatch. No rclpy.init or trial constructor."""

import json
import os
import sqlite3
import struct
import subprocess
from collections import Counter
from pathlib import Path

from r7_common import lines, rows
from r9_audit import folder
from r9_campaign import ROOT, WS, read, require, save, sha, stage

from rua.harness.evidence import canonical, digest


def prefix():
    run = folder("W0-02")
    spec = read(run / "manifest.json")
    counts = Counter()
    mode = None
    start = None
    with (run / "ros.jsonl").open() as stream:
        for line in stream:
            stamp, k, v = json.loads(line)
            require(k not in ("abort_cause", "error", "hand_sent", "send"), "prefix contaminated")
            if k == "phase" and v == "B_hold":
                start = stamp
            if k == "mode":
                mode = v
            if k == "precheck":
                break
            if start:
                counts[k] += 1
        else:
            raise RuntimeError("no original guard")
    require(
        mode == "WBC"
        and start
        and stamp - start >= spec["config"]["hold_s"]
        and min(counts[k] for k in ("ee", "ac", "bc", "policy")) >= 5,
        "B incomplete",
    )
    # Never read the end-of-episode mailbox header as a real-time flag.
    h = []
    with (run / "hand.map").open("rb") as hand:
        hand.seek(224 * 8)
        while True:
            row = hand.read(224 * 8)
            if struct.unpack_from("<d", row)[0] > stamp:
                break
            h.append(list(struct.unpack_from("<16d", row)))
    relevant = [r for r in h if r[0] >= start]
    require(
        relevant and all(r[2:5] == [0, 0, 0] and r[10] == 15 and not r[11] for r in relevant),
        "nonempty prefix",
    )
    require(mode == "WBC" and 0 <= stamp - v["sim"][0] <= 0.1 and v["sim"][6] == 0, "bad precheck")
    references = {}
    for key, delay in dict(fresh=0, aging=0.070, old=0.200, less_old=0.130).items():
        seq, r = next((i, r) for i, r in reversed(list(enumerate(h, 1))) if r[0] <= stamp - delay)
        require(r[0] >= start, "outside B")
        references[key] = dict(seq=seq, stamp=r[0])
    return dict(
        episode=run.name,
        start=start,
        counts=dict(counts),
        last=dict(mode=mode),
        spec={k: spec[k] for k in ("config", "condition", "trial", "domain", "runner_mode")}
        | dict(sys0=dict(stage=spec["sys0"]["stage"])),
        references=references,
        reading=dict(
            stamp=stamp,
            age=v["age"],
            hand=h[-1],
            exclusive=True,
            fault=bool(v["sim"][6]),
            protected_clear=True,
        ),
        basis="The frozen precheck log follows graph, mode and guard checks. No post-prefix state or terminal hand header. Offline guard provenance, not live ownership.",
    )


def receipt(complete, number):
    if not complete:
        return "UNKNOWN"
    return "UNDELIVERED" if number == 0 else "RECEIVED" if number == 1 else "DUPLICATE"


def reconcile(path):
    status = read(path / "status.json")
    with sqlite3.connect(f"file:{path / 'book.sqlite'}?mode=ro&immutable=1", uri=True) as db:
        events = [
            dict(kind=k, at=at, **json.loads(payload))
            for at, k, payload in db.execute("select at,kind,record from events order by id")
        ]
        (state,) = db.execute("select state from permits").fetchone()
    sent = lines(path / "caller.jsonl")
    raw = lines(path / "receiver.jsonl")
    complete = (
        status["receiver"] == 0
        and raw[0]["kind"] == "WINDOW_OPEN"
        and raw[-1]["kind"] == "WINDOW_CLOSED"
    )
    full = sorted([*sent, *raw, *events], key=lambda v: v["mono_ns"])
    granted = [v for v in events if v["kind"] == "PERMIT"]
    intent = [v for v in events if v["kind"] == "INTENT"]
    submits = [v for v in sent if v["kind"] == "SUBMIT"]
    got = [v for v in raw if v["kind"] == "RECEIVED"]
    confirmed = receipt(complete, len(got))

    def aligned(v):
        if len(submits) != 1 or len(intent) != 1 or len(granted) != 1:
            return False
        grant, claim, call = granted[0], intent[0], submits[0]
        return (
            grant["request"] == claim["request"] == call["request"] == v["request"]
            and grant["token"] == claim["token"] == call["token"] == v["token"]
            and grant["at"] <= call["at"] < grant["expires"]
            and grant["mono_ns"] <= claim["mono_ns"] <= call["mono_ns"] <= v["mono_ns"]
        )

    unauthorized = sum(not aligned(v) for v in got)
    denial = [v["reason"] for v in events if v["kind"] == "DENY"]
    require(len(submits) <= 1 and len(got) <= 1 and complete, "call window")
    item = dict(
        slot=path.name,
        source="M1_INERT",
        opportunity=sum(v["kind"] == "OPPORTUNITY" for v in sent),
        permit=len(granted),
        reread=sum(v["kind"] == "REREAD" for v in events),
        reason=" ".join(denial) or state,
        consumed=len(intent),
        caller=len(submits),
        received=len(got),
        receipt=confirmed,
        returns=sum(v["kind"] == "RETURN" for v in sent),
        ack=sum(v["kind"] == "ACK" for v in events),
        unpermitted=unauthorized,
        normal_return=any(v["kind"] == "MARK_RETURN" and v["released"] for v in sent),
        caller_exit=status["caller"],
        receiver_exit=status["receiver"],
        final_state=state,
        investigation_only=state == "INTENT",
        physical_effect="NA",
        native_exit="NA",
        task_success="NA",
    )
    return item, [dict(slot=path.name, **v) for v in full]


PAIR = r"""
ulimit -c 0
test "$$" = 1
for p in /dev/shm /tmp /run; do mount -t tmpfs tmpfs "$p"; done
ip link set lo up
test -z "$(ip route list)"
source "$WBC_ROOT_R8/local_mujoco/env-local.sh"
cd "$1"
export HOME=/tmp ROS_LOG_DIR=/tmp/logs ROS_HOME=/tmp/ros
cat /proc/net/dev
/usr/bin/python3 -Bu "$2"
"""


def execute(out):
    env = dict(
        HOME=str(Path.home()),
        PATH="/usr/sbin:/usr/bin:/bin",
        LANG="C.UTF-8",
        WBC_ROS_DOMAIN_ID="168",
        WBC_ROOT_R8=str(WS.resolve()),
        MAPPED_USER=str(os.getuid()),
        PYTHONDONTWRITEBYTECODE="1",
    )
    for ns in ("pid", "net", "ipc", "mnt"):
        env["OUTER_" + ns] = os.readlink("/proc/self/ns/" + ns)
    cmd = [
        "unshare",
        "-Urnimpf",
        "--kill-child",
        "--mount-proc",
        "bash",
        "-ec",
        PAIR,
        "slot",
        str(out.resolve()),
        str(Path(__file__).with_name("r9_pair.py").resolve()),
    ]
    with (out / "pair.log").open("xb") as log:
        subprocess.run(cmd, env=env, stdout=log, stderr=log, timeout=75, check=True)


def run():
    path = ROOT / "M0/contract.json"
    card = read(path)
    from r9_contract import contract

    require(
        read(ROOT / "state.json")["results"]["M1"].startswith("INTERRUPTED"),
        "development repair only",
    )
    previous = card
    card = contract()
    updated = card["scoring_files"]["scripts/r9_macro.py"]
    require(
        card
        == dict(
            previous, scoring_files={**previous["scoring_files"], "scripts/r9_macro.py": updated}
        ),
        "only caller may change",
    )
    require(
        "0.501631167 <= 0.5" in (ROOT / "tests/budget-red.log").read_text(),
        "missing failure regression",
    )
    require(
        all(sha(Path(k)) == v for k, v in (card["scoring_files"] | card["sources"]).items()),
        "frozen files",
    )
    projection = prefix()
    with stage("M1-f1", ["M0"], digest(card)) as (out, res):
        save(out / "contract.json", card)
        save(out / "prefix.json", projection)
        execute(out)
        instances, trail = [], []
        for k in card["M1"]:
            item, events = reconcile(out / k)
            instances.append(item)
            trail.extend(events)
        rows(out / "dispatch.csv", instances)
        save(out / "dispatch_chain.jsonl", "".join(canonical(v) + "\n" for v in trail))
        for v in instances:
            case = v["slot"]
            require(
                v["opportunity"] == 1
                and v["caller"] == int(case in ("admit", "race", "no-ack"))
                and v["normal_return"] == (case != "crash")
                and v["receiver_exit"] == 0
                and v["investigation_only"] == (case in ("crash", "no-ack"))
                and v["received"] == v["caller"] + int(case == "exit-attempt")
                and v["unpermitted"] == int(case == "exit-attempt")
                and v["reread"] == int(case == "stale-again"),
                case,
            )
        res.append(
            "Eight bounded outer entry checks. Two synthetic unresolved intents and one deliberately injected late receipt retained."
        )


if __name__ == "__main__":
    run()
