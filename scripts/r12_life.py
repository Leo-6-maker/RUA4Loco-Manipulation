"""Isolated enabled-state replay only, with original marker wait and no goals."""

import fcntl
import os
import subprocess
import sys
import traceback
from pathlib import Path

from r7_common import WS, git, lines, read, require, sha, write
from r7_exit import ownership
from r8_diagnostics import ISLAND
from r8_trace import decode
from r10_campaign import FROZEN, OLD, SRC, index
from r10_review import timestamps
from r11_life import LOG
from r12_registry import BASE, PLAN, stream, verify_inputs
from r12_registry import HOME as ROOT
from r12_stream import ARMS, LIFE, NODE, PHASE, TOPICS

DEVICES = """
exec 91<>/dev/null 92</dev/zero 93</dev/random 94</dev/urandom
mount -n -t tmpfs tmpfs /dev
mkdir /dev/shm
ln -s /proc/1/fd/91 /dev/null
ln -s /proc/1/fd/92 /dev/zero
ln -s /proc/1/fd/93 /dev/random
ln -s /proc/1/fd/94 /dev/urandom
ln -s /proc/self/fd /dev/fd
ln -s /proc/self/fd/0 /dev/stdin
ln -s /proc/self/fd/1 /dev/stdout
ln -s /proc/self/fd/2 /dev/stderr
echo ok >/dev/null
head -c 1 /dev/urandom >/dev/null
"""
PRIVATE = ISLAND.replace("for p in /dev/shm", DEVICES + "\nfor p in /dev/shm").replace(
    "do mount -t", "do mount -n -t"
)


def silent(ctf):
    control = {"/r12/" + key for key in ("target", "planned_path", "base_planned_path")}
    allowed = {*TOPICS, "/parameter_events", "/rosout"}
    # Jazzy rosout can publish through a copied rcl handle. Require all unknown
    # handles to match message pointers on the rosout RMW publisher exactly.
    counts = ctf["rcl_publishes"].copy()
    joined = ctf["unmatched_rcl_join_by_message"]
    if joined:
        require(
            set(joined) == {"/rosout"} and counts.pop("UNKNOWN", 0) == joined["/rosout"] > 0,
            "ambiguous RCL publication",
        )
        counts["/rosout"] = counts.get("/rosout", 0) + joined["/rosout"]
    require(
        ctf["discard_zero"]
        and not ctf["remaining"]
        and counts == {k: v for k, v in ctf["rmw_publish"].items() if k != "NON_RCL"}
        and ctf["counts"]["ros2:rcl_node_init"] == 2
        and control <= set(ctf["publishers"]) <= allowed | control
        and set(counts) <= allowed
        and set(ctf["rmw_publish"]) <= allowed | {"NON_RCL"}
        and all(k.startswith("/r12/") for k in ctf["subscriptions"])
        and set(ctf["rmw_take"]) <= {*TOPICS, "NON_RCL"},
        "unverified graph or output",
    )


def prove_interval(out, acct, trace, spin):
    """Bound a missed profiler event using the sole possible normal loop exit.

    Never impute a handler timestamp. This is a read-only explanation for the
    sealed B captures and cannot grant online permission.
    """
    require(out.name in ARMS[1:] and sha(SRC / "receiver_lifecycle.py") == LIFE, "unregistered")
    log = (out / "logs/latest/launch.log").read_text()
    require(
        log.count("sending signal 'SIGINT'") == 1
        and "SIGTERM" not in log
        and acct["closure"]["signals"] == ["SIGINT"]
        and acct["publisher"]["signals"] == []
        and acct["request_ns"] <= acct["closure"]["sent_ns"][0]
        and "process has finished cleanly" in log
        and acct["leaf"] == 0,
        "signal ownership",
    )

    # A successful run with an explicit rclpy.shutdown() call in the pinned
    # finally means ok() was still true. No path reinitializes the context.
    # The only other break is the handler's stop flag. The target receives its
    # signal from launch, after the owned supervisor trigger and before return.
    def event(module, name, kind):
        (item,) = [
            e["ns"]
            for e in trace
            if e["module"] == module and e["name"] == name and e["kind"] == kind
        ]
        return item

    require(
        event("history_life", "spin_until_stopped", "call")
        < acct["closure"]["sent_ns"][0]
        <= event("history_life", "spin_until_stopped", "return")
        <= event("rclpy.executors", "shutdown", "return")
        <= event("rclpy.executors", "remove_node", "return")
        <= event("rclpy.node", "destroy_node", "return")
        <= event("rclpy", "shutdown", "call")
        <= event("rclpy", "shutdown", "return")
        <= event("history_life", "run", "return")
        and spin >= 0,
        "cannot establish ordered exit",
    )
    return [0.0, spin]


def assess(out):
    acct = read(out / "account.json")
    trace = read(out / "lifetime.json")
    identity = read(out / "identity.json")
    before = read(OLD / "D2-A/identity.json")["binaries"]
    require(
        identity["rmw"] == "rmw_fastrtps_cpp"
        and all(identity["binaries"].get(k) == v for k, v in before.items())
        and NODE in identity["binaries"].values(),
        "runtime",
    )
    ctf = read(out / "ctf.json")
    silent(ctf)
    require(
        not any(
            e["name"].startswith("on_")
            and e["name"] not in ("on_observation", "on_ee_state")
            or e["name"] in ("_send", "publish_goal", "publish_trajectory", "publish_planned_path")
            for e in trace
        ),
        "callbacks",
    )
    notes = lines(out / "listener.jsonl")
    sent = [e for e in lines(out / "source.jsonl") if e["kind"] == "PUBLISH"]
    calls = [e for e in notes if e["kind"] == "CALLBACK"]
    take = timestamps(out)
    require(
        len(take) == len(calls)
        and all(
            a <= b["ns"] and b["stored"] and b["idle"] for a, b in zip(take, calls, strict=True)
        ),
        "take/join",
    )
    channels = {}
    t = acct["closure"]["sent_ns"][0]
    for j, topic in enumerate(TOPICS):
        tx = [e for e in sent if e["topic"] == topic]
        rx = [(a, b) for a, b in zip(take, calls, strict=True) if b["topic"] == topic]
        require(
            [e["stamp"] for e in tx] == [p[j][0] for p in stream()]
            and ctf["rmw_publish"][topic] == len(tx)
            and len(rx) == ctf["rmw_take"][topic] > 0
            and [b["stamp"] for _, b in rx] == [a["stamp"] for a in tx[: len(rx)]]
            and all(b["dim"] == (7, 12)[j] and b["mode"] == (1, 0)[j] for _, b in rx),
            topic,
        )
        key = topic.rsplit("/", 1)[1]
        channels.update(
            {
                key + "_callbacks": len(rx),
                key + "_last_take_ms": (rx[-1][0] - t) * 1e-6,
                key + "_last_callback_ms": (rx[-1][1]["ns"] - t) * 1e-6,
                key + "_post_trigger": sum(b["ns"] > t for _, b in rx),
            }
        )

    def at(key, op="return", module=None):
        return next(
            (
                (e["ns"] - t) * 1e-6
                for e in trace
                if e["name"] == key
                and e["kind"] == op
                and (module is None or module == e["module"])
            ),
            None,
        )

    managed = out.name != "L1"
    end = notes[-1]
    require(
        acct["result"] == "CLEAN"
        and end["kind"] == "END"
        and not end["ok"]
        and not any(
            str(pid) in acct["after"]
            for pid in [identity["pid"], acct["source_pid"], acct["launch_pid"]]
        )
        and not ownership()["processes"],
        "process outcome",
    )
    shutdown = at("shutdown", module="rclpy")
    marker = at("request_stop", "call")
    spin = at("spin_until_stopped" if managed else "spin")
    executor = at("shutdown", module="rclpy.executors")
    destroy = at("destroy_node")
    interval = None
    if managed:
        if marker is None:
            interval = prove_interval(out, acct, trace, spin)
        else:
            interval = [marker, marker]
        require(
            end["restored"]
            and 0 <= interval[0] <= interval[1] <= spin <= executor <= destroy <= shutdown,
            "shutdown ordering",
        )
    require(
        (len(calls) == len(sent) and sent[-1]["ns"] < t)
        if out.name == "L3"
        else sent[0]["ns"] < t < sent[-1]["ns"],
        "phase",
    )
    result = dict(
        slot=out.name,
        sent=len(sent),
        take=len(take),
        callbacks=len(calls),
        last_take_ms=(take[-1] - t) * 1e-6,
        last_callback_ms=(calls[-1]["ns"] - t) * 1e-6,
        last_send_ms=(sent[-1]["ns"] - t) * 1e-6,
        after_trigger=sum(e["ns"] > t for e in calls),
        request_ms=marker,
        spin_ms=spin,
        executor_ms=executor,
        destroy_ms=destroy,
        shutdown_ms=shutdown,
        end_ms=(end["ns"] - t) * 1e-6,
        handlers_restored=end["restored"],
        timers=sum(e["name"] == "publish" for e in trace),
        control_publishes=0,
        parent=acct["closure"]["code"],
        receiver=acct["leaf"],
        source=acct["publisher"]["code"],
        status=acct["result"],
        ee_input=True,
        **channels,
        supervisor_request_ms=(acct["request_ns"] - t) * 1e-6,
        trigger_ns=t,
        online=False,
    )

    if interval is not None:
        result.update(stop_bounds_ms=interval, handler_measured=marker is not None)
    return result


def run(slot):
    require(slot in ARMS and sha(ROOT / "plan.md") == PLAN, "registration")
    verify_inputs()
    require(not git("status", "--porcelain") and not git("diff", BASE, "--", *FROZEN), "frozen")
    require(PHASE == read(ROOT / "contract.json")["phase_ms"], "phase")
    samples = stream()
    with (ROOT / "lab.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not ownership()["processes"], "busy")
        for earlier in ARMS[: ARMS.index(slot)]:
            d = ROOT / earlier
            if earlier == "L1":
                require(
                    index(d) == read(ROOT / "L1.seal")
                    and read(d / "reservation.json")["commit"]
                    == "1d5c34e0b4b5a3a53670803b8f4e084eafb562a6"
                    and set(index(d))
                    == {"reservation.json", "island.log", "samples.json", "failure.json"}
                    and "local_setup.bash: line 8: /dev/null: Permission denied"
                    in (d / "island.log").read_text()
                    and not git(
                        "diff",
                        read(d / "reservation.json")["commit"],
                        "--",
                        "scripts/r12_stream.py",
                        "scripts/r12_registry.py",
                        "scripts/r12_receiver.launch.py",
                    ),
                    "L1 unclassified",
                )
                continue
            require(
                index(d) == read(ROOT / (earlier + ".seal"))
                and not git(
                    "diff",
                    read(d / "reservation.json")["commit"],
                    "--",
                    "scripts/r12_stream.py",
                    "scripts/r12_receiver.launch.py",
                    "scripts/r12_life.py",
                    "scripts/r12_registry.py",
                )
                and read(d / "result.json") == assess(d)
                and assess(d)["status"] == "CLEAN",
                "previous slot",
            )
        if slot == "L4":
            require(
                any(not read(ROOT / k / "result.json")["handler_measured"] for k in ("L2", "L3")),
                "no missing phase",
            )
        out = ROOT / slot
        out.mkdir()
        write(
            out / "reservation.json",
            dict(
                slot=slot,
                commit=git("rev-parse", "HEAD"),
                obs=LOG,
                node=NODE,
                life=LIFE,
                manifest=sha(ROOT / "manifest.json"),
                contract=sha(ROOT / "contract.json"),
                phase=PHASE[slot],
            ),
        )
        try:
            write(out / "samples.json", samples)
            env = dict(
                R12_ARM=slot,
                R12_LIFE=str((SRC / "receiver_lifecycle.py").resolve()),
                R12_STREAM=sha(out / "samples.json"),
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
                PRIVATE,
                "slot",
                str(out.resolve()),
                str(Path(__file__).with_name("r12_stream.py").resolve()),
                slot,
            ]
            with (out / "island.log").open("xb") as log:
                proc = subprocess.run(cmd, env=env, stdout=log, stderr=log, timeout=60)
            proc.check_returncode()
            write(out / "ctf.json", decode(out))
            result = assess(out)
            write(out / "result.json", result)
            print(result, flush=True)
        except BaseException:
            write(out / "failure.json", dict(error=traceback.format_exc()))
            raise
        finally:
            write(ROOT / (slot + ".seal"), index(out))


if __name__ == "__main__":
    run(sys.argv[1])
