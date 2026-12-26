"""Post-exit qualification. No publishers. Original H0 and finger scoring are prerequisites."""

import re

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, lines, read, require, sha, write
from r7_history import independent
from r13_registry import LIFE, NODE
from r14_ready import message
from review_sys0 import hand, review
from wbc_cache import cache_check, stable

from rua.evaluation.r1 import restarts
from rua.evaluation.r2 import table
from rua.evaluation.r3 import qualified


def runpath(slot):
    (path,) = (slot / "runs").glob("*")
    return path


def clean(path):
    log = (path / "logs/latest/launch.log").read_text()
    m = read(path / "managed.json")
    require(m["entry"] == LIFE and m["node"] == NODE and not m["context"], "manager")
    ends = [e[2] for e in m["events"] if e[3] == "return"]
    require(
        ends[-5:] == ["spin_until_stopped", "shutdown", "remove_node", "destroy_node", "shutdown"],
        "teardown",
    )
    children = {}
    for name in ("mobile_manipulator_mpc_node", "ee_trajectory_node", "go2_x5_ocs2_node"):
        (pid,) = re.findall(name + r"-\d+\]: process started with pid \[(\d+)\]", log)
        require(
            log.count(f"process has finished cleanly [pid {pid}]") == 1
            and log.count("sending signal 'SIGINT' to process[" + name) == 1,
            "leaf " + name,
        )
        children[name] = int(pid)
    logs = "\n".join(
        (path / name).read_text(errors="replace")
        for name in ("wbc.log", "sim.log", "sim.stderr", "probe.log")
    )
    check = read(path / "exit.json")["returncode"]
    require(
        check == 0
        and children["ee_trajectory_node"] == m["pid"]
        and "RL_Sim exit" in logs
        and not any(
            x in log + logs
            for x in (
                "process has died",
                "Traceback (most recent",
                "SIGKILL",
                "SIGTERM to process",
                "failed to take message",
            )
        ),
        "abnormal exit",
    )
    return dict(
        clean=children,
        probe=check,
        ee=ends.count("on_ee_state"),
        obs=ends.count("on_observation"),
        sent=ends.count("_send"),
        order=ends[-5:],
    )


def startup(path, ev):
    all_events = lines(path / "startup.jsonl")
    actual = [v for line in (path / "sim.log").read_bytes().split(b"\n") if (v := message(line))]
    require(
        actual == ["PASSIVE", "TO_GETUP", "GETUP", "PRE_DONE", "DONE", "TO_RL", "LOADED", "RL"],
        "no fallback",
    )
    journal = [x["event"] for x in all_events]
    require(
        [v for v in journal if v in actual] == actual
        and journal.count("CONSUME") == 1
        and "RL_OBSERVED" in journal,
        "startup",
    )
    require(
        len({x["source"] for x in all_events}) == 1
        and all(x["seq"] == i for i, x in enumerate(all_events, 1))
        and all_events[0]["source"] == (path / "rl.intent").read_text(),
        "session",
    )
    done = next(x for x in all_events if x["event"] == "DONE")
    issued = [t for t, k, v in ev if k == "key" and v == "1"]
    check = [x["facts"] for x in all_events if x["event"] == "CHECK"]
    a = table(path, "sim2")
    rows = a[a[:, 3] == 3]
    one = rows[rows[:, 4] == 28]
    active = rows[rows[:, 7] == 1]
    require(
        len(issued) == len(one) == 1
        and len(active)
        and (rows[rows[:, 86] >= active[0, 86], 7] == 1).all(),
        "one key and active",
    )
    require(
        len(check) == 3
        and done["receipt"]
        <= check[0]["times"][0]
        <= check[-1]["times"][0]
        <= issued[0]
        < one[0, 1]
        < active[0, 1],
        "no early release",
    )
    require(
        all(
            x["support"] == 15
            and x["protected"]
            and x["exclusive"]
            and x["mode"] == "DAMPING"
            and x["idle"]
            for x in check
        ),
        "start prerequisites",
    )
    c = np.fromfile(path / "sim.bin", dtype="<f8").reshape(-1, 32)
    limit = next(t for t, k, v in ev if k == "key" and v == "3")
    executing = c[(c[:, 0] < limit) & (c[:, 2] > 0)]
    require(
        len(executing)
        and executing[-1, 2] > executing[0, 2]
        and not np.any(c[c[:, 0] <= issued[0], 2]),
        "inference",
    )
    return dict(
        receipt=done["receipt"],
        origin_lower=done["lower"],
        last_check=check[-1]["cycle"],
        published=issued[0],
        read=one[0, 1],
        cycle=int(one[0, 86]),
        read_sim=one[0, 6],
        active_cycle=int(active[0, 86]),
        active=active[0, 1],
        inference_first=executing[0, 0],
        inferences_before_home=int(executing[-1, 2]),
        dispatch_ms=1000 * (issued[0] - done["receipt"]),
    )


def qualify(slot, *, observation_anchor=None):
    path = runpath(slot)
    name = slot.name
    result = read(path / "metrics.json")
    require(
        result["status"] == "PASS"
        and result["ready"]
        and result["hold"]["strict"] == "PASS"
        and result["exits"] == [0, 0],
        "original H0",
    )
    for k, h in read(path / "hashes.json").items():
        require(sha(path / k) == h, k)
    require(
        not read(slot / "after.json")["processes"] and not list(slot.glob("interruption-*")),
        "residual",
    )
    libs = read(slot / "libraries.json")
    require(stable(libs) == stable(read(R6 / "slots/W0-01/active.json")), "runtime libraries")
    require(
        cache_check(libs, path, slot / "codegen") == read(R6 / "cache-review.json")["output"],
        "codegen",
    )
    loaded = read(path / "loaded.json")
    prior = read(next(R6.glob("runs/*83e643a0/loaded.json")))
    require(
        all(
            (loaded[k] == v if k == "libmujoco" else loaded[k]["sha"] == v["sha"])
            for k, v in prior.items()
        ),
        "mapping",
    )
    ev = lines(path / "ros.jsonl")
    exit_info = clean(path)
    require(exit_info["obs"] and exit_info["ee"] and exit_info["sent"], "manager coverage")
    start = startup(path, ev)
    qualified(path, "fixed")
    modes = [v for t, k, v in ev if k == "mode"]
    require(modes == ["DAMPING", "HOME", "WBC", "HOLD"], "modes")
    calls = lines(path / "receiver.jsonl")
    require(calls[0]["kind"] == "OPEN" and calls[-1]["kind"] == "CLOSE", "observer scope")
    methods = [x for x in calls if x["kind"] == "call"]
    receipt = [x for x in methods if x["method"] == "exercise"]
    actions = [x["seq"] for x in methods if x["method"] == "action"]
    # R15 has no per-arm expected outcome. Score only the independently recorded entry.
    if observation_anchor is not None:
        require(all(e["stage"] == "fingers" for e in methods), "wrong macro")
        name = "Q-A" if receipt else "Q-D"
    require(
        len(receipt) == int(name != "Q-D") and actions == ([1, 2, 3] if name == "Q-A" else []),
        "actual invocation",
    )
    require(
        all(v["mode"] == "WBC" for v in methods)
        and len([x for x in calls if x["kind"] == "return"]) == len(methods),
        "call scope",
    )
    q = name.startswith("Q-")
    if q:
        ledger = lines(path / "caller.jsonl")
        expected = ["INTENT", "OPPORTUNITY"] + (
            ["REVOKE", "FINAL_CHECK", "DENY"]
            if name == "Q-D"
            else ["FINAL_CHECK", "CONSUME", "SUBMIT_INTENT", "RETURN"]
        )
        if observation_anchor is not None and name == "Q-D":
            expected = ["INTENT", "OPPORTUNITY"]
            if ledger[2]["kind"] == "REJECT":
                expected.append("REJECT")
            expected.extend(["FINAL_CHECK", "DENY"])
        require(
            [r["kind"] for r in ledger] == expected
            and ledger[0]["run"] == read(slot / "admission.json")["run_id"],
            "opportunity",
        )
        require(
            ledger[len(expected) - 1 if name == "Q-D" else 4]["mono_ns"] * 1e-9
            < ledger[1]["deadline"]
            and (
                not receipt or ledger[4]["mono_ns"] <= receipt[0]["mono_ns"] < ledger[5]["mono_ns"]
            ),
            "decision timeline",
        )
    h = hand(path)
    samples = np.fromfile(path / "sim.bin", dtype="<f8").reshape(-1, 32)
    require(
        np.array_equal(h[:, 16:41], samples[:, 7:])
        and np.array_equal(h[:, 1], samples[:, 1])
        and np.isfinite(h).all()
        and np.all(np.diff(h[:, 0]) > 0)
        and np.all(np.diff(h[:, 1]) >= 0)
        and np.all(h[:, 14] == 27)
        and np.all(h[:, 87:89] == h[:, 6:7])
        and np.array_equal(h[:, 8:10], h[:, 179:181]),
        "physical projection",
    )
    phases = {v: t for t, k, v in ev if k == "phase"}
    active = h[(h[:, 0] >= phases["B_hold"]) & (h[:, 0] < phases["E_cancel"])]
    require(
        np.all(active[:, 10] == 15)
        and not active[:, 11].any()
        and np.max(abs(active[:, 8] - active[:, 9])) < 0.001
        and np.max(np.diff(active[:, 0])) < 0.1,
        "continuous support",
    )
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    view = mj.MjData(model)
    tcp = []
    gap = []
    for row in active:
        view.qpos[:] = row[16:43]
        mj.mj_fwdPosition(model, view)
        tcp.append(view.site("x5_ee").xpos.copy())
        gap.append(
            float(np.linalg.norm(view.site("left_inner").xpos - view.site("right_inner").xpos))
            * 1000
        )
    drift = float(np.max(np.linalg.norm(np.array(tcp) - tcp[0], axis=1)) * 1000)
    require(drift <= 30, "TCP drift")
    if name != "Q-A":
        require(
            not h[:, 2:7].any()
            and not any(k.startswith("hand_") for t, k, v in ev)
            and np.ptp(gap) <= 2
            and np.max(np.ptp(active[:, 41:43], axis=0)) <= 0.002,
            "unrequested effect",
        )
    out = slot / "review"
    out.mkdir()
    if name != "Q-D":
        folder = path
        if name == "Q-A":
            pair = out / "pair"
            pair.mkdir()
            for p in [runpath(observation_anchor or slot.parent / "X1"), path]:
                (pair / p.name).symlink_to(p.resolve(), target_is_directory=True)
            folder = pair / path.name
        report = review(folder, out)
        require(report["unloaded_pass"], "original hand score")
    effects = []
    if name == "Q-A":
        req = [v for t, k, v in ev if k == "hand_sent"]
        require([r["travel"] for r in req] == [0.040, 0.003, 0.040], "targets")
        for i, (r, original) in enumerate(zip(req, report["hand"], strict=True)):
            lo = int(h[:, 0].searchsorted(r["issued"])) - 1
            stop = min(
                r["issued"] + 2.2,
                phases["E_cancel"],
                req[i + 1]["issued"] if i < 2 else float("inf"),
            )
            hi = int(h[:, 0].searchsorted(stop))
            require(0 <= lo < hi, "window")
            score = independent(out / f"physical-{i + 1}", h, lo, hi, r["travel"])
            duration = float(np.max(score["sampled_ms"]))
            k = int(np.argmax(score["sampled_ms"]))
            effect = dict(
                **original,
                physical_ms=duration,
                fk_mm=float(score["gap_mm"][k]),
                min_finger_change_mm=float(score["min_side_mm"][k]),
                shadow200="PASS"
                if duration >= 200 - 1e-6
                else (
                    "CENSORED_NEXT"
                    if i < 2 and score["valid"][-1] and stop == req[i + 1]["issued"]
                    else "UNVERIFIED"
                ),
            )
            effects.append(effect)
        write(out / "independent.json", effects)
        require(all(e["physical_ms"] >= 150 - 1e-6 for e in effects), "independent 150 ms")
    repeat = []
    if observation_anchor is None and name in ("X2", "Q-A"):
        other = slot.parent / ("X1" if name == "X2" else "Q-D")
        repeat = restarts([read(runpath(other) / "metrics.json"), result])
        write(out / "restart.json", repeat)
        require(repeat[0]["status"] == "PASS", "restart")
    return dict(
        qualified=True,
        slot=slot.name,
        run=path.name,
        exit=exit_info,
        startup=start,
        standing_samples=len(active),
        tcp_mm=drift,
        gap_mm=[min(gap), max(gap)],
        modes=modes,
        opportunity=int(q),
        actual_macro=len(receipt) if q else 0,
        actions=actions,
        effects=effects,
        pairs=repeat,
        stop_ms=result["chain"]["ms"]["ack"],
        hold=result["hold"]["strict"],
    )
