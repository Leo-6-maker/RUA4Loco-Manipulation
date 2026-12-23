"""Report evidence by scope. Calling this file cannot launch ROS or grant a slot."""

import json
import sys
from pathlib import Path

from r7_common import WS, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r10_campaign import index
from r16_baseline import BASE, PLAN, ROOT, records
from r16_reference import results

from rua.harness.continuous import reconcile


def gates():
    entries = [
        (
            "docs/protocols/E003_NATIVE.md",
            20,
            "C/E",
            "R_end to S0",
            "world XYZ",
            "controller",
            "preflight",
            "0 m",
            "equal",
            "reject",
            "solver endpoint",
        ),
        (
            "configs/experiments/E003.json",
            10,
            "move_m",
            "D minus M",
            "world Z",
            "controller",
            "C/E",
            "0.01 m",
            "signed increment",
            "reject",
            "nominal",
        ),
        (
            "scripts/native/ros_probe.py",
            174,
            "Trial.request",
            "anchor orientation and position",
            "world xyzw",
            "last policy",
            "bind",
            "previous endpoint",
            "exact",
            "reject",
            "E003 wire",
        ),
        (
            "scripts/native/r1_probe.py",
            164,
            "Trial.exercise",
            "bound vs M",
            "world",
            "2 s MPC windows",
            "preflight",
            "move_m+1e-9 m",
            ">",
            "reject",
            "R1 preview",
        ),
        (
            "scripts/native/r1_probe.py",
            165,
            "Trial.exercise",
            "first jump",
            "world XYZ",
            "MPC",
            "preflight",
            "20 mm",
            ">",
            "reject",
            "R1 peak reuse",
        ),
        (
            "scripts/run_reach.py",
            155,
            "gate",
            "R_end vs M",
            "world XYZ",
            "precheck",
            "preflight",
            "0.01 m",
            ">",
            "reject",
            "SYS0 R3 / W1",
        ),
        (
            "scripts/run_reach.py",
            156,
            "gate",
            "max W vs M",
            "world XYZ",
            "full window",
            "preflight",
            "0.01 m",
            ">",
            "reject",
            "SYS0 R3 / W1",
        ),
        (
            "scripts/wbc_prefix.py",
            53,
            "preview",
            "R/first/second/full vs M",
            "world XYZ",
            "controller",
            "preflight",
            "26 windows",
            "all",
            "retain bias",
            "R6",
        ),
        (
            "configs/experiments/SYS0_R3.json",
            5,
            "native_orientation_bound",
            "rotation equivalence",
            "world xyzw",
            "controller",
            "preflight",
            "UNKNOWN",
            "no invented bound",
            "reject",
            "R3",
        ),
        (
            "configs/experiments/SYS0_R3.json",
            7,
            "synthetic",
            "speed acceleration",
            "world",
            "synthetic",
            "preflight",
            "not transferable",
            "N/A",
            "no grant",
            "synthetic only",
        ),
        (
            "scripts/native/r1_probe.py",
            87,
            "Trial.feedback",
            "feedback age",
            "receiver",
            "monotonic",
            "supervision",
            "0.1 s; policy 0.25 s",
            ">",
            "abort",
            "WBC",
        ),
        (
            "scripts/native/r1_probe.py",
            97,
            "Trial.feedback",
            "sole publishers and receivers",
            "ROS graph",
            "live",
            "preflight",
            "exact topology",
            "equal",
            "abort",
            "WBC",
        ),
        (
            "scripts/native/ros_probe.py",
            229,
            "Trial.run",
            "hold before motion",
            "world",
            "wall",
            "B",
            "4 s; IMU (0.15,0.50) m; spans 0.03 m",
            "required",
            "abort",
            "continuous",
        ),
        (
            "scripts/r14_score.py",
            190,
            "qualify",
            "startup modes",
            "episode",
            "wall",
            "qualification",
            "DAMPING HOME WBC HOLD",
            "exact",
            "exclude",
            "R14.2",
        ),
        (
            "scripts/r14_score.py",
            255,
            "qualify",
            "support",
            "feet",
            "sample",
            "standing",
            "all feet",
            "continuous",
            "exclude",
            "R14.2",
        ),
        (
            "src/rua/evaluation/r1.py",
            491,
            "restarts",
            "base imu TCP and arm",
            "world",
            "B end",
            "F",
            "0.02 m; 0.05 rad",
            "<=",
            "no reuse",
            "restart",
        ),
        (
            "src/rua/evaluation/r1.py",
            391,
            "motion",
            "absolute RMS",
            "world TCP",
            "solver coverage",
            "C",
            "0.01 m",
            "<=",
            "fail",
            "score",
        ),
        (
            "src/rua/evaluation/r1.py",
            392,
            "motion",
            "absolute peak",
            "world TCP",
            "solver coverage",
            "C",
            "0.02 m",
            "<=",
            "fail",
            "score",
        ),
        (
            "src/rua/evaluation/r1.py",
            400,
            "motion",
            "signed progress",
            "world Z",
            "valid and whole",
            "C",
            "0.004 m",
            ">=",
            "fail",
            "score",
        ),
        (
            "src/rua/evaluation/r1.py",
            398,
            "motion",
            "ramp and settle",
            "world",
            "controller",
            "C",
            "2.5+1 s",
            ">=",
            "fail",
            "score",
        ),
        (
            "scripts/native/r1_probe.py",
            178,
            "Trial.exercise",
            "active cancel",
            "controller",
            "controller",
            "E",
            "1 s",
            "active required",
            "abort",
            "E2",
        ),
        (
            "src/rua/evaluation/r1.py",
            258,
            "hold",
            "arm drift",
            "joint",
            "last wall second",
            "E",
            "0.05 rad",
            "<=",
            "fail",
            "no world lock",
        ),
        (
            "scripts/r13_reference.py",
            20,
            "LocalReceiver",
            "initialize",
            "EE + mount",
            "passive clock",
            "INIT",
            "offline only",
            "no live authority",
            "reject",
            "14 to 7",
        ),
        (
            "scripts/r15_online.py",
            113,
            "gate",
            "upper snapshot and permit",
            "business",
            "monotonic",
            "R15",
            "0.5/0.05 s",
            "strict expiry",
            "deny",
            "not native TTL",
        ),
    ]
    for f, n, fn, metric, frame, clock, phase, limit, comp, action, scope in entries:
        rev = git("blame", "--porcelain", "-L", f"{n},{n}", BASE, "--", f).split()[0]
        yield dict(
            file=f,
            line=n,
            function=fn,
            revision=rev,
            metric=metric,
            frame=frame,
            time_domain=clock,
            phase=phase,
            limit=limit,
            comparison=comp,
            failure_action=action,
            scope=scope,
        )
    for f, n, fn, metric, limit, scope in [
        (
            "docs/protocols/SYS0_R6_VALIDATION.md",
            45,
            "W1",
            "old target plus full reference",
            "frozen envelope",
            "W1",
        ),
        (
            "docs/protocols/SYS0_R6_VALIDATION.md",
            45,
            "W1",
            "joint margin and clearance",
            "require verified values",
            "no R5 IK limit transfer",
        ),
        (
            "docs/protocols/SYS0_R16_VALIDATION.md",
            39,
            "R0",
            "speed acceleration orientation time margin TTL",
            "UNKNOWN without contract",
            "native",
        ),
    ]:
        rev = git("blame", "--porcelain", "-L", f"{n},{n}", PLAN, "--", f).split()[0]
        yield dict(
            file=f,
            line=n,
            function=fn,
            revision=rev,
            metric=metric,
            frame="world and joint",
            time_domain="entry clock",
            phase="preflight",
            limit=limit,
            comparison="required",
            failure_action="reject",
            scope=scope,
        )
    for f, line, name, metric, limit in [
        (
            "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory_node.py",
            286,
            "publish_trajectory",
            "real bind",
            "full windows on timer",
        ),
        (
            "src/ctrl/rl_sar/src/rl_sar/src/rl_sim_mujoco.cpp",
            465,
            "CheckRosArmCommandWatchdog",
            "valid target age",
            "0.5 s",
        ),
    ]:
        yield dict(
            file=f,
            line=line,
            function=name,
            revision=sha(WS / f),
            metric=metric,
            frame="EE or arm",
            time_domain="steady" if line == 465 else "controller",
            phase="runtime",
            limit=limit,
            comparison=">" if line == 465 else "verified",
            failure_action="HOLD" if line == 465 else "no attribution",
            scope="installed/local source",
        )


def feedback():
    case = ROOT / "feedback-dev02"
    events = lines(case / "events.jsonl")
    for r in lines(case / "runs.jsonl"):
        for key in ("ac", "bc"):
            es = [e for e in events if e["case"] == r["case"] and e["split"] == r["split"]]
            rx = [e for e in es if e["kind"] == "callback" and e["key"] == key]
            pub = [e for e in es if e["kind"] == "publish" and e["key"] == key]
            require(
                all(t["source"] <= t["callback"] <= t["visible"] <= t["mono"] for t in rx), "clock"
            )
            if r["split"] and r["case"] != "busy":
                require(
                    r["due"] <= r["detected"] <= r["ban"] <= r["stop_request"] <= r["stop_ack"],
                    "stop order",
                )
                require(
                    not any(
                        e["new_valid"] for e in es if e["kind"] == "check" and e["mono"] > r["ban"]
                    ),
                    "stop latch",
                )
            yield dict(
                **r,
                channel=key,
                publications=len(pub),
                callbacks=len(rx),
                accepted=sum(e["accepted"] for e in rx),
                max_visible_age_ms=max(e["visible"] - e["source"] for e in rx) / 1e6,
                lock_wait_peak_us=max(e["lock_wait_ns"] for e in rx) / 1e3,
                callback_peak_us=max(e["mono"] - e["callback"] for e in rx) / 1e3,
                max_dds_delivery_ms=max(e["dds_received"] - e["dds_source"] for e in rx) / 1e6,
                max_inter_callback_ms=max(
                    y["callback"] - x["callback"] for x, y in zip(rx, rx[1:], strict=False)
                )
                / 1e6,
                callback_thread=rx[0]["thread"],
                max_pending=max(
                    sum(s["begin"] <= e["callback"] for s in pub) - i for i, e in enumerate(rx, 1)
                ),
            )


def chains():
    yield from results()
    fixture = ROOT / "receiver-dev01"
    ev = lines(fixture / "events.jsonl")

    def one(event):
        return next(x for x in ev if x["event"] == event)

    keys = {x["window"] for x in ev if x["event"] == "binding_checked"}
    record = one("registered")
    scope = record["key"][1]
    sent = one("sent")
    require(
        sent["sha256"] == record["key"][-1] and len(keys) == 2 and one("armed")["started"] is None,
        "binding",
    )
    stop = one("cancel_local")["ns"]
    off = next(e["ns"] for e in ev if e["event"] == "state_received" and e["ns"] > stop)
    evidence = [
        (
            x["ns"],
            "published" if len(x["times"]) > 1 else "disabled_hold",
            scope,
            x["sha256"],
            x["dimensions"][0],
        )
        for x in ev
        if x["event"] == "output" and x["ns"] >= sent["ns"]
    ]
    receipts = reconcile(
        evidence, start=sent["ns"], stop=stop, hold=off, epoch=scope, expected=keys, exclusive=True
    )
    require(receipts["published"] == "VERIFIED" and receipts["drain"] == "UNKNOWN", "scope")
    yield dict(
        scope="PRIVATE_NO_ACTUATOR",
        registration=record,
        send=sent,
        armed=one("armed"),
        windows=sorted(keys),
        release=one("no_reactivation"),
        stages=receipts,
        input="synthetic",
        native_execution=False,
        mode_hold="UNOBSERVED",
        physical="NA",
    )


def trials():
    queue = read(ROOT / "plan/SYS0_R16_QUEUE.json")
    reasons = {
        "G": "no qualified live source/stop monitor; no admissible reference route",
        "I": "G blocked; DIRECT endpoint fails and no authorized pre-B INIT",
        "H": "no qualified installation",
        "CE": "no qualified C window or reverse cancellation",
        "V": "no complete CE",
    }
    for stage in queue["stages"]:
        for slot in stage["slots"]:
            yield dict(
                stage=stage["id"],
                slot=slot,
                requires=stage["requires"],
                scope="NATIVE_R16",
                attempted=0,
                rejected=0,
                accepted="NA",
                applied="NA",
                physically_verified="NA",
                clean_exit="NA",
                status="NOT_ADMITTED",
                reason=reasons[stage["id"]],
            )


def emit():
    refs = list(chains())
    fb = list(feedback())
    table = list(gates())
    ledger = list(trials())
    require(len(ledger) == 7 and len(fb) == 32, "ledger coverage")
    rows(ROOT / "gate_map.csv", table)
    rows(ROOT / "feedback_matrix.csv", fb)
    rows(ROOT / "trials.csv", ledger)
    rows(
        ROOT / "effects.csv",
        [
            dict(
                scope="R16_NATIVE",
                phase=phase,
                status="NO_VALID_WINDOW",
                signed_tcp_mm="NA",
                rms_mm="NA",
                peak_mm="NA",
                old_commands_stopped="UNKNOWN",
                reason="NOT_DISPATCHED",
            )
            for phase in ["C", "E"]
        ],
    )
    with (ROOT / "reference_chain.jsonl").open("x") as f:
        for r in refs:
            f.write(json.dumps(r, allow_nan=False) + "\n")
    cases = read(ROOT / "plan/SYS0_R16_CASES.json")["cases"]
    units = (
        ["f01_f02_thresholds"] * 2
        + ["f03_f04_f05"] * 3
        + ["r01_r02_r03_r04"] * 4
        + [
            "r05_r12",
            "r06_r07",
            "r06_r07",
            "r08_late_ack_and_old_flow",
            "r09_r10_r11",
            "r09_r10_r11",
            "r09_r10_r11",
            "r05_r12",
        ]
    )
    rows(
        ROOT / "cases.csv",
        [
            dict(id=e["id"], scope="synthetic only", test="test_" + s, expected=e["expected"])
            for e, s in zip(cases, units, strict=True)
        ],
    )
    require(not git("status", "--porcelain"), "commit before ledger")
    write(
        ROOT / "build_manifest.json",
        dict(
            PLAN_SHA=PLAN,
            base=BASE,
            revision=git("rev-parse", "HEAD"),
            plan_files=index(ROOT / "plan"),
            builds={
                "feedback-dev01": "aa4678e",
                "feedback-dev02": "50533e0",
                "receiver-dev01": "aa4678e",
            },
            native_launches=0,
            slots_used=[],
            frozen=read(ROOT / "baseline.json")["binary"],
            mode="private ROS fixtures / read-only history",
            external_control=False,
            ownership=ownership(),
            sources={
                p: sha(Path(p)) for p in git("diff", "--name-only", BASE, "HEAD").splitlines()
            },
        ),
    )
    print(len(refs), "reference checks", len(fb), "feedback paths", len(table), "gates")


def verify():
    data = index(ROOT)
    require(data.pop("seal.json") and data == read(ROOT / "seal.json"), "seal")
    m = read(ROOT / "build_manifest.json")
    require(all(sha(Path(k)) == v for k, v in m["sources"].items()), "code versions")
    require(lines(ROOT / "reference_chain.jsonl") == list(chains()), "reference")
    for p, measure in [
        ("trials", trials()),
        ("feedback_matrix", feedback()),
        ("gate_map", gates()),
    ]:
        require(
            records(ROOT / (p + ".csv"))
            == [{k: "" if v is None else str(v) for k, v in r.items()} for r in measure],
            p,
        )
    print("verified", len(data), sha(ROOT / "seal.json"))


if __name__ == "__main__":
    if sys.argv[1] == "emit":
        emit()
    elif sys.argv[1] == "seal":
        write(ROOT / "seal.json", index(ROOT))
    elif sys.argv[1] == "verify":
        verify()
    else:
        raise ValueError("offline subcommand required")
