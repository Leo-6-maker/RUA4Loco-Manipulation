"""Isolated target-production experiment. No controller, simulator or subscriber to live state."""

import fcntl
import sys
import traceback
from pathlib import Path

from r7_common import R6, git, lines, read, require, sha, write
from r7_exit import ownership
from r8_trace import decode
from r10_campaign import index
from r12_life import PRIVATE
from r13_environment import SRC, island
from r13_registry import LIFE, NODE, PHASES, ROOT, reserve

PINS = {
    "a995d665": "fd3898c0d52e987affa43d19fdba83fc276408c10d17c01aa532f7848dbbeee9",
    "83e643a0": "0176f1d2f180ed434813cc705e0cd0af053ad563bb5efb16b87db23331b1185e",
}


def segment(run):
    (p,) = R6.glob("runs/*" + run + "/ros.jsonl")
    require(sha(p) == PINS[run], "replay hash")
    log = lines(p)
    (hold,) = [t for t, k, v in log if k == "mode" and v == "HOLD"]
    stream = [[t, int(k == "obs"), *v] for t, k, v in log if k in ("ee", "obs") and t > hold - 1]
    origin = stream[0][0]
    for row in stream:
        row[0] = round(1e9 * (row[0] - origin))
    require(
        all(a[0] <= b[0] for a, b in zip(stream, stream[1:], strict=False)), "nonmonotone arrivals"
    )
    require(
        stream[0][0] == 0
        and any(j == 0 and m == 1 for _, j, _, _, m in stream)
        and stream[-1][1::3] == [0, 0],
        "HOLD missing",
    )
    return stream


def inspect(out, *, report_missing=False):
    r = read(out / "reservation.json")
    entry, phase, run = PHASES[out.name]
    account = read(out / "account.json")
    require(account["status"] == "CLEAN" and not ownership()["processes"], "leaves")
    ident = read(out / "identity.json")
    require(
        NODE in ident["binaries"].values()
        and all(sha(Path(p)) == v for p, v in ident["binaries"].items()),
        "provider",
    )
    require(
        not any(str(pid) in account["after"] for pid in [*account["pids"].values(), ident["pid"]]),
        "residual",
    )
    prefix = "/" + r["namespace"] + "/"
    target = prefix + "target"
    ee, obs = prefix + "ee_state", prefix + "observation"
    ctf = read(out / "ctf.json")
    pubs = ctf["rmw_publish"]
    takes = ctf["rmw_take"]
    require(
        ctf["counts"]["ros2:rcl_node_init"] == 3
        and ctf["discard_zero"]
        and not ctf["remaining"]
        and set(pubs) <= {ee, obs, target, "/rosout", "/parameter_events", "NON_RCL"}
        and set(takes) <= {ee, obs, target, "NON_RCL"}
        and all(k.startswith(prefix) for k in ctf["subscriptions"]),
        "graph/trace",
    )
    checks = lines(out / "graph.jsonl")
    messages = lines(out / "listener.jsonl")
    ack = lines(out / "received.jsonl")
    trace = read(out / "lifetime.json")
    logged = lines(out / "source.jsonl")
    samples = segment(run)
    require(
        read(out / "samples.json") == samples
        and len(logged) == len(samples) + 2
        and logged[-1]["kind"] == "END",
        "samples",
    )
    tx = [m for m in messages if m["kind"] == "SEND"]
    rx = [m for m in messages if m["kind"] == "CALLBACK"]
    stop = account["closure"]["sent_ns"][0]
    require(
        any(g["full"] and g["ns"] < account["origin"] for g in checks)
        and any(g["full"] and account["origin"] < g["ns"] < stop for g in checks),
        "graph coverage",
    )
    require(len(tx) == len(ack) == pubs[target] == takes[target] > 0, "HOLD delivery")
    for x, y in zip(tx, ack, strict=True):
        require(
            x["ns"] <= y["ns"]
            and all(x[k] == y[k] for k in ("times", "states", "inputs"))
            and len(y["times"]) == len(y["states"]) == 1
            and y["inputs"] == [[0.0] * 12],
            "target shape or payload",
        )
        last = next(m for m in reversed(rx) if m["topic"] == ee and m["ns"] <= x["ns"])
        require(
            last["mode"] == 0 and [last["stamp"]] == y["times"] and [last["state"]] == y["states"],
            "unmatched HOLD",
        )
    for j, topic in enumerate((ee, obs)):
        actual = [m for m in rx if m["topic"] == topic]
        sent = [s[2:] for s in samples if s[1] == j]
        require(
            len(actual) == takes[topic] > 0
            and len(sent) == pubs[topic]
            and [s for s in sent[: len(actual)]]
            == [[v["stamp"], v["state"], v["mode"]] for v in actual]
            and all(v["stored"] and v["idle"] for v in actual),
            "stream coverage",
        )
    require(any(v["mode"] == 1 for v in rx if v["topic"] == ee), "no enabled")
    require(
        (
            stop < logged[-1]["ns"]
            if phase == "active"
            else stop > logged[-1]["ns"] and len(rx) == len(samples)
        ),
        "phase",
    )

    def delta(n):
        return (n - stop) / 1e6

    def event(name, module=None, kind="return"):
        return next(
            (
                delta(x["ns"])
                for x in trace
                if x["name"] == name
                and x["kind"] == kind
                and (module is None or x["module"] == module)
            ),
            None,
        )

    spin = event("spin_until_stopped" if entry == "managed" else "spin")
    destroy = event("destroy_node")
    shutdown = event("shutdown", "rclpy")
    executor = event("shutdown", "rclpy.executors")
    handler = event("request_stop", kind="call")
    require(
        messages[-1]["kind"] == "END"
        and not messages[-1]["ok"]
        and account["closure"]["signals"] == ["SIGINT"]
        and ((spin is not None and destroy is not None) or (report_missing and out.name == "A1-3")),
        "cleanup",
    )
    if entry == "managed":
        require(
            0 <= spin <= executor <= destroy <= shutdown and messages[-1]["restored"],
            "managed order",
        )
    return dict(
        slot=out.name,
        entry=entry,
        phase=phase,
        history=run,
        sha=sha(out / "samples.json"),
        sent=len(samples),
        ee=takes[ee],
        obs=takes[obs],
        disabled=sum(m["topic"] == ee and m["mode"] == 0 for m in rx),
        targets=len(tx),
        matched=len(ack),
        actuator_consumers=0,
        last_callback_ms=delta(rx[-1]["ns"]),
        last_target_ms=delta(ack[-1]["ns"]),
        last_publish_ms=delta(logged[-2]["ns"]),
        stop_request_ms=delta(account["request"]),
        signal_ns=stop,
        handler_ms=handler,
        spin_return_ms=spin,
        executor_ms=executor,
        destroy_ms=destroy,
        shutdown_ms=shutdown,
        end_ms=delta(messages[-1]["ns"]),
        graph_checks=len(checks),
        delayed_ms_max=max((x["ns"] - x["due"]) / 1e6 for x in logged[1:-1]),
        status="MISSING_INTERNAL_ORDER" if spin is None or destroy is None else account["status"],
    )


def discovery_regression():
    from r13_graph import decode as endpoints

    d = ROOT / "A1-1"
    r = read(d / "reservation.json")
    raw = decode(d)
    topology = endpoints(d)
    prefix = "/" + r["namespace"] + "/"
    require(
        index(d) == read(ROOT / "A1-1.seal")
        and not (d / "ready").exists()
        and "_NODE_NAME_UNKNOWN_" in (d / "record.log").read_text()
        and "already called" in (d / "source.log").read_text()
        and raw["discard_zero"]
        and set(raw["rmw_publish"]) == {"/parameter_events", "/rosout", "NON_RCL"}
        and topology == read(ROOT / "A1-1.endpoints.json")
        and {x["node"] for x in topology}
        == {"go2_x5_ee_trajectory_manager", "r13_recorder", "r13_source"}
        and [
            x["node"]
            for x in topology
            if x["topic"] == prefix + "ee_state" and x["direction"] == "pub"
        ]
        == ["r13_source"]
        and [
            x["node"]
            for x in topology
            if x["topic"] == prefix + "target" and x["direction"] == "sub"
        ]
        == ["r13_recorder"]
        and read(d / "account.json")["codes"] == dict(launch=0, manager=0, record=1, source=1),
        "unexpected first interruption",
    )


def run(slot):
    entry, phase, run_id = PHASES[slot]
    require(
        read(ROOT / "A0/counterexamples.json")
        == [dict(leaf=i, parent=0, result=k) for i, k in enumerate(("CLEAN", "FAILED"))],
        "A0",
    )
    require(
        sha(SRC / "receiver_lifecycle.py") == LIFE
        and read(ROOT / "A0/import.json")["graph"] is False,
        "A0 files",
    )
    with (ROOT / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for key in list(PHASES)[: list(PHASES).index(slot)]:
            if key == "A1-1":
                discovery_regression()
                continue
            p = ROOT / key
            if key == "A1-3":
                require(
                    read(p / "failure.json")["reason"].endswith("ValueError: cleanup\n")
                    and index(p) == read(ROOT / "A1-3.seal")
                    and read(ROOT / "A1-3.review.json") == inspect(p, report_missing=True)
                    and read(p / "account.json")["status"] == "CLEAN",
                    "preserve incomplete trace",
                )
                continue
            require(
                index(p) == read(ROOT / (key + ".seal"))
                and read(p / "result.json") == inspect(p)
                and not git(
                    "diff",
                    read(p / "reservation.json")["revision"],
                    "--",
                    "scripts/r13_stream.py",
                    "scripts/r13_receiver.launch.py",
                    "scripts/r13_environment.py",
                ),
                "prior",
            )
        samples = segment(run_id)
        out = reserve(
            slot,
            "isolated",
            [
                entry + " " + phase + " WBC to HOLD on " + run_id,
                "zero-output-only coverage"
                if phase == "active"
                else "pending state input at close",
                "audit distinct exit after matched deliveries, stop on any failure",
            ],
        )
        try:
            write(out / "samples.json", samples)
            env = dict(
                R13_ENTRY=entry,
                R13_PHASE=phase,
                R13_NAME=read(out / "reservation.json")["namespace"],
                R13_ARM=slot,
                R13_LIFE=str((SRC / "receiver_lifecycle.py").resolve()),
                R13_SHA=sha(out / "samples.json"),
            )
            island(out, Path(__file__).with_name("r13_stream.py"), slot, PRIVATE, env)
            write(out / "ctf.json", decode(out))
            result = inspect(out)
            write(out / "result.json", result)
            print(result)
        except BaseException:
            write(out / "failure.json", dict(reason=traceback.format_exc()))
            raise
        finally:
            write(ROOT / (slot + ".seal"), index(out))


if __name__ == "__main__":
    run(sys.argv[1])
