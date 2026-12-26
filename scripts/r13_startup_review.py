"""Analyze the first pre-WBC interruption, including actual key consumption and physics."""

import re
import sys
from collections import Counter

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, WS, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r10_campaign import index
from r13_batch import APPOINTED, R02, ROOT, SLOTS
from r13_registry import LIFE, NODE, freeze
from r13_wall import CORE, CPP, SRC
from review_sys0 import hand
from wbc_cache import cache_check, stable

from rua.evaluation.r1 import trace
from rua.evaluation.r2 import table
from rua.harness.evidence import canonical
from rua.studio.native import SCENE, NativeModel, fingerprint

OUT = R02 / "X1"
REVIEW = R02 / "analysis"
RUN = next((OUT / "runs").glob("*7bf8a6e5"))


def progress(duration):
    # Reproduce the original float counter including its final clamped iteration.
    n = int(np.ceil(np.float32(duration) / np.float32(0.005)))
    data = np.cumsum(np.full(n + 3, np.float32(1 / n)))
    return np.minimum(data[: int(np.flatnonzero(data >= 1)[0]) + 1], 1)


def timing(folder):
    a = table(folder, "sim2")
    stage = a[a[:, 3] == 3]
    r = stage[stage[:, 4] > 0][:2]
    require(r[:, 4].tolist() == [27, 28], "key reads")
    n0, n1 = map(int, r[:, 86])
    require(np.array_equal(stage[:, 86], np.arange(1, len(stage) + 1)), "cycle continuity")
    pre, up = progress(1), progress(2)
    counts = [
        x.count(b"\r") for x in (folder / "sim.log").read_bytes().split(b"Pre Getting up completed")
    ]
    require(counts[0] == len(pre) and counts[1] >= len(up), "progress log")
    # Mode change runs GetUp on the next cycle. The last pre and first up share one Run.
    first = n0 + len(pre)
    ready = first + len(up) - 1
    require(ready <= len(stage), "incomplete")
    at_key = float(up[min(n1, ready) - first])
    return dict(
        run=folder.name,
        key0=n0,
        key1=n1,
        interval=n1 - n0,
        pre_frames=len(pre),
        up_frames=len(up),
        first_ready_cycle=ready,
        progress_at_key=at_key,
        cycles_short=ready - n1,
        key1_sim_s=float(r[1, 6]),
        completed_sim_s=float(stage[ready - 1, 6]),
        key0_wall=float(r[0, 1]),
        key1_wall=float(r[1, 1]),
        delta_ms=(stage[ready - 1, 1] - r[1, 1]) * 1000,
        advisory="WITHHOLD" if n1 < ready else "READY_AT_ORIGINAL_KEY",
    ), a


def check_termination(folder, events):
    m = read(folder / "managed.json")
    detail = m["events"]
    ends = [u[2] for u in detail if u[3] == "return"]
    require(
        ends[-5:] == ["spin_until_stopped", "shutdown", "remove_node", "destroy_node", "shutdown"]
        and m["entry"] == LIFE
        and m["node"] == NODE
        and not m["context"],
        "manager",
    )
    log = (folder / "logs/latest/launch.log").read_text()
    leaves = {}
    for name in ("mobile_manipulator_mpc_node", "ee_trajectory_node", "go2_x5_ocs2_node"):
        (pid,) = re.findall(name + r"-\d+\]: process started with pid \[(\d+)\]", log)
        require(
            log.count(f"process has finished cleanly [pid {pid}]") == 1
            and log.count("sending signal 'SIGINT' to process[" + name) == 1,
            "leaf " + name,
        )
        leaves[name] = dict(pid=int(pid), exit=0)
    require(
        m["pid"] == leaves["ee_trajectory_node"]["pid"] and "process has died" not in log, "exit"
    )
    keys = [v for t, k, v in events if k == "key"]
    exits = [v for t, k, v in events if k == "exit"]
    err = [v for t, k, v in events if k == "error"]
    observed = Counter(k for _, k, _ in events)
    require(
        keys == ["0", "1"]
        and exits == [0, 0]
        and len(err) == 1
        and "No evidence at A_start" in err[0]
        and not observed["send"]
        and not observed["hand_sent"]
        and [x["kind"] for x in lines(folder / "receiver.jsonl")] == ["OPEN", "CLOSE"]
        and "RL_Sim exit" in (folder / "sim.log").read_text(errors="replace")
        and not read(OUT / "after.json")["processes"],
        "classification",
    )
    return dict(
        leaf=leaves,
        sim_launch=exits,
        probe=read(folder / "exit.json")["returncode"],
        ee_callbacks=ends.count("on_ee_state"),
        observation_callbacks=ends.count("on_observation"),
        send_returns=ends.count("_send"),
        probe_targets=observed["target"],
        error=err[0],
        teardown=detail[-9:],
        modes=[v for t, k, v in events if k == "mode"],
        hold_verified=False,
        command_sequence=keys,
    )


def analyze():
    freeze()
    require(sha(ROOT / "seal.json") == APPOINTED, "r01")
    for k, v in read(RUN / "hashes.json").items():
        require(sha(RUN / k) == v, k)
    libs = read(OUT / "libraries.json")
    require(stable(libs) == stable(read(R6 / "slots/W0-01/active.json")), "stable identities")
    require(
        cache_check(libs, RUN, OUT / "codegen") == read(R6 / "cache-review.json")["output"], "cache"
    )
    baseline = next(R6.glob("runs/*83e643a0"))
    prior, _ = timing(baseline)
    timing1, a = timing(RUN)
    require(
        prior["advisory"] == "READY_AT_ORIGINAL_KEY" and timing1["advisory"] == "WITHHOLD",
        "counterexample",
    )
    require(not np.isin(a[:, 3], [15, 16]).any(), "conflict")
    for code in [1, 2, 14]:
        require(a[a[:, 3] == code, 5].tolist() == [1, 2], "unique delivery")
    cleared = a[(a[:, 3] == 7) & (a[:, 86] == timing1["key1"])]
    require(len(cleared) == 1 and cleared[0, 4] == 0, "clear")
    spec, s, events, frames = trace(RUN, NativeModel(WS / SCENE))
    h = hand(RUN)
    require(
        np.array_equal(s[:, 7:], h[:, 16:41])
        and np.array_equal(s[:, 1], h[:, 1])
        and np.array_equal(h[:, 1], a[a[:, 3] == 10, 4])
        and not np.any(h[:, 2:7]),
        "projection",
    )
    end = check_termination(RUN, events)
    times = h[:, 0]
    gaps = [
        dict(
            before=i + 1,
            after=i + 2,
            wall_ms=(times[i + 1] - times[i]) * 1000,
            sim_before=h[i, 1],
            sim_after=h[i + 1, 1],
            max_q_delta=float(abs(h[i + 1, 16:43] - h[i, 16:43]).max()),
        )
        for idx in np.flatnonzero(np.diff(times) > 0.100)
        for i in [int(idx)]
    ]
    result = dict(
        **timing1,
        exit=end,
        gaps=gaps,
        frames=len(h),
        sim_s=h[-1, 1],
        wall_s=times[-1] - times[0],
        first_positive_cycle=int(np.flatnonzero(h[:, 1] > 0)[0] + 1),
        finger_range_mm=(1000 * np.ptp(h[:, 41:43], axis=0)).tolist(),
        issued=0,
        received=0,
        wbc_reached=False,
        assigned="stand",
        qualified=False,
        status="TECHNICAL_ERROR",
        reason="A_start timeout waiting for RLLocomotion",
        codegen_match=True,
        load_match=True,
        prior=prior,
        sha={
            str(p): sha(p)
            for p in [
                CORE / "rl_sdk/rl_sdk.cpp",
                CORE / "logger/logger.hpp",
                CORE / "fsm/fsm.hpp",
                SRC / "fsm_robot/fsm_go2_x5.hpp",
                CPP,
            ]
        },
    )
    return result, spec, h, frames


def export():
    result, spec, h, frames = analyze()
    REVIEW.mkdir()
    write(REVIEW / "first_failure.json", result)
    write(
        OUT / "verdict.json",
        dict(
            qualified=False,
            reason=result["reason"],
            raw=RUN.name,
            original=read(RUN / "metrics.json")["status"],
            stop="X2 Q-D Q-A",
        ),
    )
    write(R02 / "X1.seal", index(OUT))
    rows(
        REVIEW / "comparison.csv",
        [{k: r[k] for k in result["prior"]} for r in (result["prior"], result)],
    )
    rows(REVIEW / "gaps.csv", result["gaps"])
    marks = {
        "按键 0 · 起立请求": result["key0"] - 1,
        "空档一 · 物理时间为零": result["gaps"][0]["after"] - 1,
        "空档二 · 物理时间为零": result["gaps"][-1]["after"] - 1,
        "首次正仿真时间": result["first_positive_cycle"] - 1,
        "按键 1 · 条件尚未满足": result["key1"] - 1,
        "推算起立完成 · 无新按键": result["first_ready_cycle"] - 1,
        "超时前最后一帧": len(h) - 1,
    }
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    fk = mj.MjData(model)
    series = []
    with (REVIEW / "frames.jsonl").open("x") as stream:
        for i, (x, f) in enumerate(zip(h, frames, strict=True)):
            fk.qpos[:] = x[16:43]
            mj.mj_fwdPosition(model, fk)
            require(np.max(abs(fk.site("x5_ee").xpos - f["ee"])) < 1e-6 and fk.time == 0, "TCP")
            gap = 1000 * float(
                np.linalg.norm(fk.site("left_inner").xpos - fk.site("right_inner").xpos)
            )
            f.update(
                q=x[16:43].tolist(),
                model=spec["sys0"]["model"],
                cycle=i + 1,
                gap_mm=gap,
                foot=int(x[10]),
                elapsed=x[0] - h[0, 0],
                state="failed" if i == len(h) - 1 else "replay",
            )
            stream.write(canonical(f) + "\n")
            series.append(
                dict(
                    cycle=i + 1,
                    wall_s=x[0],
                    sim_s=x[1],
                    base_z_m=x[18],
                    tcp_z_m=f["ee"][2],
                    left_m=x[41],
                    right_m=x[42],
                    gap_mm=gap,
                    support=int(x[10]),
                    applied=int(x[4]),
                )
            )
    rows(REVIEW / "samples.csv", series)
    catalogue = {RUN.name: dict(bench=BENCH.name, hand_model=spec["sys0"]["model"])}
    write(REVIEW / "index.json", catalogue)
    write(
        REVIEW / "viewer.json",
        dict(
            index=sha(REVIEW / "index.json"),
            frames=sha(REVIEW / "frames.jsonl"),
            source=fingerprint(WS / SCENE),
            scene=sha(BENCH / "scene.xml"),
            markers=marks,
            run=RUN.name,
            count=len(frames),
        ),
    )
    rows(
        R02 / "trials.csv",
        [
            dict(
                slot=k,
                attempts=int(k == "X1"),
                status=result["status"] if k == "X1" else "NOT_ADMITTED",
                reason=result["reason"] if k == "X1" else "X1 failed",
                actual_macro=0 if k == "X1" else "NA",
                role="stand" if k.startswith("X") else "fingers",
                effect="NA",
            )
            for k in SLOTS
        ],
    )
    print(result["cycles_short"], result["delta_ms"], len(frames), result["gaps"])


def verify():
    require(
        index(OUT) == read(R02 / "X1.seal") and analyze()[0] == read(REVIEW / "first_failure.json"),
        "result",
    )
    require(
        not any((R02 / k).exists() for k in SLOTS[1:]) and not ownership()["processes"], "budget"
    )
    require(sha(REVIEW / "frames.jsonl") == read(REVIEW / "viewer.json")["frames"], "replay")
    print("Verified X1 failure, no X2 or Q", git("rev-parse", "HEAD"))


if __name__ == "__main__":
    {"verify": verify, "export": export}[sys.argv[1]]()
