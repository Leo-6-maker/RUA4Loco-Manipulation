"""Single-use probes of the installed manager. No live control graph or EE input."""

import fcntl
import math
import os
import subprocess
import sys
import traceback
from pathlib import Path

from r7_common import R6, WS, git, lines, read, require, sha, write
from r7_exit import ownership
from r8_diagnostics import ISLAND
from r8_trace import decode
from r10_campaign import FROZEN, OLD, PLANNER, SRC, index
from r10_review import timestamps
from r11_stream import ARMS, LIFE, NODE, TOPIC

ROOT = Path("outputs/SYS0-R11/h01")
BASE = "809ce8d6561783ec94ab953cb1b2022f11bf7c71"
LOG = "fd3898c0d52e987affa43d19fdba83fc276408c10d17c01aa532f7848dbbeee9"


def inputs():
    (path,) = R6.glob("runs/*a995d665/ros.jsonl")
    require(
        sha(path) == LOG
        and sha(SRC / "receiver_lifecycle.py") == LIFE
        and sha(PLANNER / "ee_trajectory_node.py") == NODE,
        "identity",
    )
    samples = [v for t, k, v in lines(path) if k == "obs"][-300:]
    require(
        len(samples) == 300
        and all(
            len(state) == 12 and mode == 0 and all(map(math.isfinite, [t, *state]))
            for t, state, mode in samples
        )
        and all(a[0] < b[0] for a, b in zip(samples, samples[1:], strict=False)),
        "observations",
    )
    return samples


def silent(ctf):
    control = {"/r11/" + key for key in ("target", "planned_path", "base_planned_path")}
    allowed = {TOPIC, "/parameter_events", "/rosout"}
    # Jazzy rosout can publish through a copied rcl handle. Require all unknown
    # handles to match message pointers on the rosout RMW publisher exactly.
    counts = ctf["rcl_publishes"].copy()
    joined = ctf["unmatched_rcl_join_by_message"]
    if joined:
        require(
            set(joined) == {"/rosout"} and counts.pop("UNKNOWN", 0) == joined["/rosout"] == 2,
            "ambiguous RCL publication",
        )
        counts["/rosout"] = counts.get("/rosout", 0) + 2
    require(
        ctf["discard_zero"]
        and not ctf["remaining"]
        and counts == {k: v for k, v in ctf["rmw_publish"].items() if k != "NON_RCL"}
        and ctf["counts"]["ros2:rcl_node_init"] == 2
        and control <= set(ctf["publishers"]) <= allowed | control
        and set(counts) <= allowed
        and set(ctf["rmw_publish"]) <= allowed | {"NON_RCL"}
        and all(k.startswith("/r11/") for k in ctf["subscriptions"])
        and set(ctf["rmw_take"]) <= {TOPIC, "NON_RCL"},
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
            and e["name"] != "on_observation"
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
        [e["stamp"] for e in sent] == [s[0] for s in inputs()]
        and ctf["rmw_publish"][TOPIC] == len(sent)
        and len(take) == len(calls) == ctf["rmw_take"][TOPIC] > 0
        and all(
            a <= b["ns"] and b["stored"] and b["idle"] and b["dim"] == 12
            for a, b in zip(take, calls, strict=True)
        )
        and [e["stamp"] for e in calls] == [e["stamp"] for e in sent[: len(calls)]],
        "coverage",
    )
    t = acct["closure"]["sent_ns"][0]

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

    managed = out.name != "A-active"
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
        if out.name == "B-drain"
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
        ee_input=False,
        online=False,
    )

    if interval is not None:
        result.update(stop_bounds_ms=interval, handler_measured=marker is not None)
    return result


def run(slot):
    require(
        slot in ARMS
        and not git("status", "--porcelain")
        and not git("diff", BASE, "--", *FROZEN)
        and git("branch", "--show-current") == "research/sys0-r11-wbc-handoff",
        "freeze",
    )
    samples = inputs()
    with (ROOT / "lab.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not ownership()["processes"], "busy")
        for earlier in ARMS[: ARMS.index(slot)]:
            folder = ROOT / earlier
            freeze = read(folder / "reservation.json")["commit"]
            if earlier in ("A-active", "B-active", "B-drain"):
                require(
                    freeze
                    == {
                        "A-active": "1b4c40373b1a679bbf3f974110bb6cbfc2b76ab0",
                        "B-active": "f74710973b128e860bfa2ca7ec4ca95b55c88228",
                        "B-drain": "639bc97eea9238a717ade6c754e24fd04f8edaa1",
                    }[earlier]
                    and not git(
                        "diff",
                        freeze,
                        "--",
                        "scripts/r11_stream.py",
                        "scripts/r11_receiver.launch.py",
                        "docs/protocols/SYS0_R11.md",
                    )
                    and read(folder / "ctf.json") == decode(folder),
                    "acquisition changed",
                )
                result = read(ROOT / (earlier + ".review.json"))
            else:
                require(freeze == git("rev-parse", "HEAD"), "freeze")
                result = read(folder / "result.json")
            require(
                read(ROOT / (earlier + ".seal")) == index(folder)
                and result == assess(folder)
                and result["status"] == "CLEAN",
                "closed",
            )
        out = ROOT / slot
        out.mkdir()
        write(
            out / "reservation.json",
            dict(slot=slot, commit=git("rev-parse", "HEAD"), obs=LOG, node=NODE, life=LIFE),
        )
        try:
            write(out / "samples.json", samples)
            env = dict(
                R11_ARM=slot,
                R11_LIFE=str((SRC / "receiver_lifecycle.py").resolve()),
                R11_STREAM=sha(out / "samples.json"),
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
                ISLAND,
                "slot",
                str(out.resolve()),
                str(Path(__file__).with_name("r11_stream.py").resolve()),
                slot,
            ]
            with (out / "island.log").open("xb") as log:
                proc = subprocess.run(cmd, env=env, stdout=log, stderr=log, timeout=60)
            write(out / "ctf.json", decode(out))
            proc.check_returncode()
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
