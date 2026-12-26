"""One private graph per attempt. No production node or production topic."""

import os
import subprocess
import sys
from pathlib import Path

from r7_common import lines
from r8_diagnostics import ISLAND
from r8_trace import decode
from r9_campaign import DIAGNOSTICS, ROOT, WS, read, require, save, sha, stage

TOPIC = "/r9_lab/measurement"


def summary(out):
    a = read(out / "account.json")
    ctf = decode(out)
    samples = [e for e in lines(out / "listener.jsonl") if e["kind"] == "CALLBACK"]
    sent = [e for e in lines(out / "source.jsonl") if e["kind"] == "PUBLISH"]
    require(
        ctf["discard_zero"]
        and ctf["subscriptions"] == [TOPIC]
        and set(ctf["publishers"]) <= {TOPIC, "/parameter_events"}
        and ctf["counts"]["ros2:rcl_node_init"] == 2,
        "unexpected graph",
    )
    require(
        sent
        and samples
        and [v["seq"] for v in samples] == list(range(1, len(samples) + 1))
        and all(v["dim"] == 7 for v in samples),
        "callback coverage",
    )
    require(
        ctf["rmw_publish"].get(TOPIC) == len(sent)
        and ctf["rmw_take"].get(TOPIC, 0) >= len(samples),
        "CTF",
    )
    target = next(e["pid"] for e in lines(out / "listener.jsonl") if e["kind"] == "INIT")
    require(
        all(str(pid) not in a["after"] for pid in (a["launch_pid"], a["source_pid"], target)),
        "residual",
    )
    signal = a["closure"]["sent_ns"][0]
    return dict(
        slot=a["slot"],
        subject="measurement-only",
        types="MpcObservation",
        test_publishers=1,
        sent=len(sent),
        rmw_takes=ctf["rmw_take"][TOPIC],
        callbacks=len(samples),
        last_callback_to_shutdown_ms=(signal - samples[-1]["ns"]) / 1e6,
        last_send_to_shutdown_ms=(signal - sent[-1]["ns"]) / 1e6,
        sends_before_request=sum(e["ns"] <= signal for e in sent),
        callbacks_after_request=sum(e["ns"] > signal for e in samples),
        trigger="supervisor SIGINT to launch",
        pending="UNKNOWN",
        parent=a["closure"]["code"],
        leaf=a["leaf"],
        source=a["publisher"]["code"],
        matched="NO",
        result=a["result"],
        pid=target,
    )


def run(slot):
    n = DIAGNOSTICS.index(slot)
    deps = ["M0", "X0"] + list(DIAGNOSTICS[:n])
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
    with stage(slot, deps, sha(ROOT / "M0/contract.json")) as (out, res):
        island = ISLAND.replace('"$2" "$3"', '"$2" supervise "$3"')
        require(island != ISLAND, "missing supervisor")
        cmd = [
            "unshare",
            "-Urnimpf",
            "--kill-child",
            "--mount-proc",
            "bash",
            "-ec",
            island,
            "slot",
            str(out.resolve()),
            str(Path(__file__).with_name("r9_stream.py").resolve()),
            slot,
        ]
        with (out / "island.log").open("xb") as log:
            subprocess.run(cmd, env=env, stdout=log, stderr=log, timeout=60, check=True)
        save(out / "trace_summary.json", decode(out))
        result = summary(out)
        save(out / "coverage.json", result)
        res.append(
            f"{result['result']} {result['callbacks']} measurement callbacks. Receiver only."
        )


if __name__ == "__main__":
    run(sys.argv[1])
