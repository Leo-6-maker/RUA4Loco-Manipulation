"""Preserve diagnosed process status and make an independent admission decision."""

from r7_common import rows
from r8_campaign import ROOT, read, require, save, sha, stage
from r8_trace import decode


def eligible(
    clean, *, explained=False, removed=False, verified=False, safe=False, authorized=False
):
    return all(x is True for x in (clean, explained, removed, verified, safe, authorized))


def decide():
    with stage(
        "X0", ["B0", "X0a", *[f"D-{i}" for i in range(1, 5)]], sha(ROOT / "B0/contract.json")
    ) as (out, res):
        records = []
        for i in range(1, 5):
            folder = ROOT / f"D-{i}"
            trace = decode(folder)
            save(out / f"D-{i}.json", trace)
            account = read(folder / "account.json")
            wire = trace["rmw_publish"]
            require(
                trace["discard_zero"]
                and trace["remaining"] == 0
                and set(wire) <= {"NON_RCL", "/rosout", "/parameter_events"}
                and set(trace["rmw_take"]) <= {"NON_RCL"}
                and trace["counts"].get("ros2:rcl_node_init", 0) == int(i > 1),
                "unexpected graph",
            )
            if i >= 3:
                require(
                    "/mobile_manipulator_mpc_target" in trace["publishers"]
                    and len(trace["subscriptions"]) == 8,
                    "manager endpoints",
                )
            pid = account["pid"]
            leaves = [int(k) for k, v in account["during"].items() if int(v["parent"]) == pid]
            require(len(leaves) == int(i == 4), "unexpected children")
            require(
                all(str(k) not in account["after"] for k in [pid, *leaves]), "residual participant"
            )
            records.append(
                dict(
                    slot=f"D-{i}",
                    mode=["empty", "node", "installed", "launch-only"][i - 1],
                    pid=pid,
                    leaf=leaves[0] if leaves else pid,
                    signals=" ".join(account["closure"]["signals"]) or "NONE",
                    parent_exit=account["closure"]["code"],
                    required_exit=account["leaf"],
                    result=account["result"],
                    nodes=trace["counts"].get("ros2:rcl_node_init", 0),
                    target_registered=i >= 3,
                    target_publishes=wire.get("/mobile_manipulator_mpc_target", 0),
                    path_publishes=sum(v for k, v in wire.items() if k.endswith("/planned_path")),
                    input_takes=sum(v for k, v in trace["rmw_take"].items() if k != "NON_RCL"),
                    parameters=wire.get("/parameter_events", 0),
                    rosout=wire.get("/rosout", 0),
                    non_rcl=wire.get("NON_RCL", 0),
                    matched=False,
                )
            )
        rows(out / "diagnostics.csv", records)
        decision = eligible(all(x["result"] == "CLEAN" for x in records), authorized=True)
        save(
            out / "gate.json",
            dict(
                eligible_for_X1=decision,
                trigger="UNRESOLVED",
                repair="NONE",
                slots_used=4,
                unused_verification=4,
                original_result="SAFETY_STOP",
                matched=False,
            ),
        )
        res.append(
            "BLOCKED required subscription failure unresolved. No verification or full simulations."
        )


if __name__ == "__main__":
    decide()
