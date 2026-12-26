"""Reconcile the first physical control cycle and build a read-only evidence pack."""

import csv
import sys
import tempfile
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, WS, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r8_trace import decode
from r10_campaign import FROZEN, SRC, index
from r11_handoff import ROOT, RUNS, analyze, mm
from r11_life import ARMS, BASE, assess
from review_sys0 import hand

from rua.evaluation.r2 import table

H = ROOT / "handoff"
R = ROOT / "review"


def join(doc):
    run = doc["run"]
    (folder,) = R6.glob("runs/*" + run)
    require(sha(folder / "hashes.json") == doc["source"], "cohort")
    for name in ("sim2.bin", "update.bin", "rx.bin"):
        require(sha(folder / name) == read(folder / "hashes.json")[name], "stream hash")
    h = hand(folder)
    b = table(folder, "bridge")
    s = table(folder, "sim2")
    log = lines(folder / "ros.jsonl")
    origin = next(t for t, k, v in log if k == "mode" and v == "WBC")
    (window,) = [v for t, k, v in log if k == "policy_window"]
    (target,) = window[1]
    require(
        len(target) == 7
        and (b[:, 74:76] == window[0][0]).all()
        and np.all(b[:, 76:83] == target)
        and (b[:, 83] == 1).all(),
        "single point",
    )

    def unique(data):
        result = {row[4]: row for row in data}
        require(len(result) == len(data), "non-unique")
        return result

    rx = unique(table(folder, "rx"))
    swapped = unique(table(folder, "update"))
    require(all(rx[v[6]][1] <= swapped[v[6]][1] <= v[1] for v in b), "MRT order")
    commands = s[s[:, 3] == 10]
    np.testing.assert_array_equal(commands[:, 4], h[:, 1])
    np.testing.assert_array_equal(commands[:, 20:26], h[:, 35:41])
    i = int(np.flatnonzero(commands[:, 5] > 0)[0])
    c = commands[i]
    use = s[(s[:, 3] == 9) & (s[:, 4] == 1)][0]
    got = unique(s[s[:, 3] == 8])[use[5]]
    (selected,) = [v for v in b if v[1] <= got[1] and np.array_equal(v[56:62], got[8:14])]
    require(
        selected[1] <= got[1] <= use[1] <= c[1]
        and c[86] == use[86]
        and c[5] == use[6] == 1
        and np.array_equal(selected[56:68], c[8:20]),
        "uncertain arm association",
    )
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    d = mj.MjData(model)

    def physical(j):
        d.qpos[:] = h[j, 16:43]
        mj.mj_forward(model, d)
        actual = d.site("x5_ee").xpos.copy()
        return mm(actual, target), 1000 * (actual[2] - target[2])

    j0 = int(np.searchsorted(h[:, 0], origin))
    early = [(j, *physical(j)) for j in range(j0, i + 50)]
    crossing = next(v for v in early if v[1] > 10)

    def ms(row):
        return (row[1] - origin) * 1000

    return dict(
        run=run,
        policy_rows=len(b),
        policy_ids=len(set(b[:, 6])),
        target_knots=1,
        observed_dim=len(target),
        rx_ms=ms(rx[selected[6]]),
        swap_ms=ms(swapped[selected[6]]),
        selected_bridge=int(selected[0]),
        emit_ms=ms(selected),
        received_n=int(got[4]),
        received_ms=ms(got),
        use_ms=ms(use),
        command_ms=ms(c),
        sim_s=c[4],
        cycle=int(c[86]),
        max_q_dq_copy_error=float(np.max(np.abs(c[8:20] - selected[56:68]))),
        prior_mm=physical(i - 1)[0],
        at_command_mm=physical(i)[0],
        at_command_z_mm=physical(i)[1],
        first_out_cycle=int(commands[crossing[0], 86]),
        first_out_minus_command_cycles=crossing[0] - i,
        first_out_sim_ms=(h[crossing[0], 1] - h[i, 1]) * 1000,
        first_out_mm=crossing[1],
        first_out_z_mm=crossing[2],
    )


def series(file):
    with (H / file).open() as f:
        return list(csv.DictReader(f))


def studio(data, lives):
    result = {}
    for d in data:
        run = d["run"]
        actual = series(run + "-actual.csv")
        alt = series(run + "-counterfactual.csv")
        for name, subset in [
            ("H1", [x for x in actual if float(x["ms"]) <= 500]),
            ("H2", actual[::10] + [actual[-1]]),
        ]:
            points = []
            for x in subset:
                t = float(x["ms"])
                stage = (
                    "站立检查"
                    if x["B"] == "True"
                    else "策略已可见"
                    if x["visible"] == "True"
                    else "回查首帧锚点"
                )
                if not x["fk_mm"]:
                    stage += " · FK 超时"
                points.append([round(t, 2), float(x["dz_mm"]), float(x["error_mm"]), 10.0, stage])
            result[name + " · " + run] = dict(
                heading=("接管后前 500 ms" if name == "H1" else "接管至准入检查")
                + f"    /    {run}    ·    R6 原生记录",
                about="世界系实测减固定策略锚点。仅三维距离与 10 mm 比较。横轴按样本排列，时间从收到 WBC 状态起算。橙线仅作距离标尺。",
                axis="到达 ms",
                cols=["Z 差 mm", "三维距离 mm", "上限 mm"],
                data=points,
                limit=True,
            )
        result["H3 · " + run] = dict(
            heading="双参考续装与切换    /    " + run + "    ·    离线候选",
            about="固定初始 FK 和底座，按原接收器数值绑定。沿用原记录测量，未派发。横轴为 50 ms 原子序号。检查后部分含原记录的夹爪活动。",
            axis="原子",
            cols=["首点偏差 mm", "末点偏差 mm", "上限 mm"],
            limit=True,
            data=[
                [
                    int(v["atom"]),
                    float(v["first_mm"]),
                    float(v["last_mm"]),
                    10.0,
                    (
                        "切换到 7 维"
                        if v["dim"] == "7"
                        else "14 维续装"
                        if v["renew"] == "True"
                        else "保持"
                    )
                    + (" · 检查后" if v["after_precheck"] == "True" else ""),
                ]
                for v in alt
            ],
        )
    for v in lives:
        seq = [(0.0, "主管发出 SIGINT")]
        for k, name in [
            ("last_take", "最后取消息"),
            ("last_callback", "最后回调"),
            ("spin", "退出循环"),
            ("executor", "执行器关闭"),
            ("destroy", "节点销毁"),
            ("shutdown", "上下文关闭"),
            ("end", "监听程序收尾"),
        ]:
            if v[k + "_ms"] is not None:
                seq.append((v[k + "_ms"], name))
        result["L · " + v["slot"]] = dict(
            heading="原节点隔离观测    /    " + v["slot"] + f"    ·    回调 {v['callbacks']} 次",
            about="以主管发送 SIGINT 为 0 ms。横轴按观测事件顺序排列。缺测事件不插值。控制输出为零。未测试 EE 或控制图退出。",
            axis="顺序",
            cols=["相对时间 ms"],
            limit=False,
            data=[[i, ms, name] for i, (ms, name) in enumerate(sorted(seq))],
        )
    return result


def gather():
    data = read(H / "summary.json")
    require([v["run"] for v in data] == list(RUNS), "IDs")
    lives = []
    for name in ARMS:
        slot = ROOT / name
        require(
            read(ROOT / (name + ".seal")) == index(slot)
            and decode(slot) == read(slot / "ctf.json"),
            "capture",
        )
        result = assess(slot)
        require(
            result
            == read(
                (slot / "result.json")
                if (slot / "result.json").exists()
                else ROOT / (name + ".review.json")
            ),
            "analysis",
        )
        result["initial_parser_error"] = (slot / "failure.json").exists()
        lives.append(result)
    return data, lives


def build():
    data, lives = gather()
    chain = [join(d) for d in data]
    for row in chain:
        print(
            row["run"],
            row["selected_bridge"],
            row["prior_mm"],
            row["at_command_mm"],
            row["first_out_minus_command_cycles"],
        )
    R.mkdir()
    rows(R / "consumption.csv", chain)
    rows(R / "lifecycle.csv", lives)
    write(R / "review.json", studio(data, lives))
    write(
        R / "gate.json",
        dict(
            native_launches=0,
            commands=0,
            online="BLOCKED",
            root_cause="UNKNOWN",
            a995d665="SAFETY_STOP",
            real_node_observation_only=len(lives),
            ee_activity="UNTESTED",
            supported_full_exit="UNPROVEN",
            X2="NOT_RUN",
            reach="BLOCKED",
            grasp="NOT_RUN",
            contacts="NOT_SCORED",
            missing_handler_clock=[v["slot"] for v in lives if v["request_ms"] is None],
            precheck_denials=[v["run"] for v in data if v["pre_window_violation"]],
        ),
    )
    write(
        R / "manifest.json",
        dict(
            base=BASE,
            head=git("rev-parse", "HEAD"),
            status=git("status", "--porcelain"),
            handoff=index(H),
            acquisitions={slot: read(ROOT / slot / "reservation.json") for slot in ARMS},
            protocol=sha(Path("docs/protocols/SYS0_R11.md")),
            historical=index(ROOT / "source"),
            seed=None,
        ),
    )


def verify():
    data, lives = gather()
    require(
        studio(data, lives) == read(R / "review.json")
        and not ownership()["processes"]
        and not git("diff", BASE, "--", *FROZEN),
        "replay or freeze",
    )
    sources = read(SRC / "SOURCE_FILES.json")["source_files"]
    for filename, value in index(ROOT / "source").items():
        require([v for k, v in sources.items() if k.endswith("/" + filename)] == [value], filename)
    provider = read(R6 / "provider.json")
    for k, value in provider["inputs"].items():
        require(sha(WS / k) == value, k)
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        write(out / "summary.json", analyze(out))
        require(index(out) == index(H) == read(R / "manifest.json")["handoff"], "handoff")
        rows(out / "consumption.csv", [join(d) for d in data])
        rows(out / "lifecycle.csv", lives)
        for key in ("consumption.csv", "lifecycle.csv"):
            require(sha(out / key) == sha(R / key), key)
    require(
        len(read(R / "gate.json")["precheck_denials"]) == 4 and all(not v["online"] for v in lives),
        "gate",
    )
    print(
        "Verified",
        len(provider["inputs"]),
        "provider inputs, 4 WBC histories, 4 real ROS islands, 0 online trials.",
    )


if __name__ == "__main__":
    {"build": build, "verify": verify}[sys.argv[1]]()
