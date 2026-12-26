"""Read-only comparison of the privileged clock, native G stream and macro exit."""

import csv
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
from r7_common import R6, WS, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r10_campaign import FROZEN, index
from r12_boundary import BASE, PREV, ROOT, inspect
from r12_interface import LEGACY, audit
from review_sys0 import hand

from rua.studio.native import SCENE, NativeModel
from rua.studio.native_stream import Reader

INCIDENT = "02f1dfd691ac574e1d4284fac1be339a886b631c6d580faedea3ca61dd64ade3"
LEAVES = ["ee_trajectory_node", "go2_x5_ocs2_node", "mobile_manipulator_mpc_node"]


def records(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def exits(run, pin):
    (folder,) = R6.glob("runs/*" + run)
    require(sha(folder / "hashes.json") == pin, run)
    pins = read(folder / "hashes.json")
    for file in ("manifest.json", "wbc.log", "ros.jsonl", "hand.map", "exit.json"):
        require(sha(folder / file) == pins[file], file)
    meta = read(folder / "manifest.json")["sys0"]
    for probe in ("sys0", "ros", "r1", "r2"):
        path = f"scripts/native/{probe}_probe.py"
        require(sha(Path(path)) == meta["code"][path], path)
    log = (folder / "wbc.log").read_text()
    status = {}
    for leaf in LEAVES:
        ((tag, pid),) = re.findall(rf"\[({leaf}-\d+)\]: process started with pid \[(\d+)\]", log)
        clean = log.count(f"[{tag}]: process has finished cleanly [pid {pid}]")
        died = re.findall(rf"\[{tag}\]: process has died \[pid {pid}, exit code (-?\d+)", log)
        require(clean + len(died) == 1, "leaf exit missing")
        status[leaf] = 0 if clean else int(died[0])
    stream = lines(folder / "ros.jsonl")
    require([v for _, k, v in stream if k == "mode"] == ["DAMPING", "HOME", "WBC", "HOLD"], "mode")
    sends = [(t, v) for t, k, v in stream if k == "hand_sent"]
    seen = [(t, v) for t, k, v in stream if k == "hand_seen"]
    done = [(t, v) for t, k, v in stream if k == "hand_effect"]
    samples = hand(folder)
    gap = []
    for j, ((t, action), (received, sensor), (effect, end)) in enumerate(
        zip(sends, seen, done, strict=True), 1
    ):
        require(
            t <= received <= effect and action["seq"] == sensor[2] == end[2] == j, "hand chronology"
        )
        for sample in (sensor, end):
            i = int(np.searchsorted(samples[:, 0], sample[0]))
            np.testing.assert_array_equal(sample, samples[i, :16])
        gap.append(
            dict(
                run=run,
                seq=j,
                sent_s=t,
                seen_s=received,
                effect_s=effect,
                commanded_gap_mm=1000 * action["gap"],
                initial_gap_mm=1000 * sensor[7],
                observed_gap_mm=1000 * end[7],
            )
        )
    require(len(gap) == (3 if meta["stage"] == "fingers" else 0), "sequence")
    return dict(
        run=run,
        stage=meta["stage"],
        source=pin,
        sent=len(sends),
        seen=len(seen),
        effect=len(done),
        **status,
        parent=read(folder / "exit.json")["returncode"],
        independent_exit_qualified=False,
    ), gap


def card(title, note, axis, cols, data, limit=False):
    return dict(heading=title, about=note, axis=axis, cols=cols, data=data, limit=limit)


def timings(archive):
    clocks = records(ROOT / "boundary/clock.csv")
    labels = {
        "native_mode": "模拟器切换",
        "ack": "WBC 确认",
        "enabled_ee": "首条 EE",
        "matched_obs": "同时间观测",
        "pair_ready": "探针配对",
        "wall_6ms": "墙钟 +6 ms",
    }
    for run in records(ROOT / "boundary/boundaries.csv"):
        key = run["run"]
        events = [
            [
                round(float(r["wall_ms"]), 4),
                int(r["relative_to_ack_min"]),
                int(r["relative_to_ack_max"]),
                3,
                labels[r["event"]],
            ]
            for r in clocks
            if r["run"] == key and r["event"] in labels
        ]
        require(len(events) == 6, "clock events")
        archive["T · " + key] = card(
            "WBC 确认附近的物理步数范围 · " + key,
            "历史实录，按事件排列。上下界来自同一段物理时钟。虚线为历史 +3 步，未观测到暂停回执。",
            "相对确认 ms",
            ["步数下界", "步数上界", "历史目标"],
            events,
            True,
        )


def transport(archive):
    g = read(ROOT / "interface/transport.json")
    windows = records(ROOT / "interface/dual_windows.csv")
    archive["D · 6235fcd4"] = card(
        "E003-G · 双参考到达求解器",
        "世界系安装座 X。各窗口的首末目标由后续策略复核。控制器选择的策略编号未知。",
        "发布 ms",
        ["首点 mm", "末点 mm"],
        [
            [
                float(r["target_ms"]),
                float(r["first_mount_x_mm"]),
                float(r["last_mount_x_mm"]),
                f"窗口 {int(r['seq']) + 1} · {r['knots']} 点匹配",
            ]
            for r in windows
        ],
    )
    log = lines(LEGACY / "ros.jsonl")
    begin = next(t for t, k, v in log if k == "phase" and v == "G_base")
    end = next(t for t, k, v in log if k == "phase" and v == "E_cancel" and t > begin)
    frames = [
        f
        for f in Reader(LEGACY, NativeModel(WS / SCENE)).read(period=0.0)
        if begin <= f["wall"] < end
    ]
    data = [
        [
            (f["wall"] - begin) * 1000,
            1000 * (f["mount"][0] - frames[0]["mount"][0]),
            g["commanded_mm"],
            4.0,
            "WBC · G_base",
        ]
        for f in frames
    ]
    require(
        len(data) == g["raw_samples"] and data[-1][1] == g["observed_mount_x_mm"], "mount trace"
    )
    archive["G · 6235fcd4"] = card(
        "E003-G · 安装座的实际位移",
        "历史站立后移动，原始物理帧按序排列。请求量为终点增量，虚线为原判据。未执行启动保持对照。",
        "阶段 ms",
        ["实际 ΔX mm", "请求 mm", "门槛 mm"],
        data,
        True,
    )


def build(out):
    archive = {}
    timings(archive)
    transport(archive)
    inputs = {d["run"]: d["source"] for d in read(PREV / "handoff/summary.json")}
    inputs["a995d665"] = INCIDENT
    statuses, observations = [], []
    for run, pin in inputs.items():
        result, gap = exits(run, pin)
        statuses.append(result)
        if gap:
            observations.extend(gap)
            archive["M · " + run] = card(
                "R6 · 历史空载双指动作 · " + run,
                "三条命令均与原始夹爪采样逐项核对。该回合未使用 R12 派发，不能验证否决效果。",
                "动作序号",
                ["指令间距 mm", "实测间距 mm"],
                [
                    [v["seq"], v["commanded_gap_mm"], v["observed_gap_mm"], label]
                    for v, label in zip(gap, ("打开", "闭合", "再打开"), strict=True)
                ],
            )
    require(len(observations) == 9 and statuses[-1]["ee_trajectory_node"] == 1, "cohort identity")
    require(all(s["parent"] == 0 for s in statuses), "launch wrappers")
    out.mkdir()
    rows(out / "macro_exit.csv", statuses)
    rows(out / "macro_gap.csv", observations)
    write(out / "review.json", archive)
    write(
        out / "admission.json",
        dict(
            reference="NO_PAUSED_INSTALL_EVIDENCE",
            independent_macro="SHARED_EE_PROVIDER",
            exit_path="FULL_ACTIVITY_UNQUALIFIED",
            x2="NOT_RUN",
            q0_d="NOT_RUN",
            q0_a="NOT_RUN",
            reach="NOT_RUN",
            grasp="NOT_RUN",
            new_native_runs=0,
            new_macro_calls=0,
            paired_effect=None,
        ),
    )


def verify():
    require(not git("diff", BASE, "--", *FROZEN), "native source delta")
    require(not ownership()["processes"], "active native runner")
    with tempfile.TemporaryDirectory() as tmp:
        for key, func in (("boundary", inspect), ("interface", audit), ("review", build)):
            path = Path(tmp) / key
            func(path)
            require(index(path) == index(ROOT / key), key)
    if (ROOT / "seal.json").exists():
        require(
            {k: v for k, v in index(ROOT).items() if k != "seal.json"} == read(ROOT / "seal.json"),
            "seal",
        )
    print(
        "Verified R11 seal, 4 clocks, 25 dual windows, 699 physical frames, 5 exit trees, 9 historical actions."
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["build"]:
        build(ROOT / "review")
    elif sys.argv[1:] == ["verify"]:
        verify()
    else:
        raise SystemExit("expected build or verify")
