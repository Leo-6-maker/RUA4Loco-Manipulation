"""One private graph per attempt. No production node or production topic."""

import os
import subprocess
import sys
from pathlib import Path

from r7_common import lines, rows
from r8_diagnostics import ISLAND
from r8_trace import decode
from r10_campaign import OLD, PLANNER, ROOT, WS, index_py, read, require, save, stage

DIAGNOSTICS = ("client-A", "client-B")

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
    require(slot in DIAGNOSTICS, "only non-control diagnostics")
    env = dict(
        R10_ARM=slot,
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
    with stage(slot) as (out, res):
        island = ISLAND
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
            str(Path(__file__).with_name("r10_stream.py").resolve()),
            slot,
        ]
        with (out / "island.log").open("xb") as log:
            subprocess.run(cmd, env=env, stdout=log, stderr=log, timeout=60, check=True)
        save(out / "trace_summary.json", decode(out))
        result = measure(out)
        save(out / "coverage.json", result)
        res.append(
            f"{result['result']} {result['callbacks']} measurement callbacks. Receiver only."
        )


def measure(out):
    v = summary(out)
    seq = lines(out / "listener.jsonl")
    end = next(x for x in seq if x["kind"] == "END")
    sent = read(out / "account.json")["closure"]["sent_ns"][0]
    origin = next(x["ns"] for x in lines(out / "source.jsonl") if x["kind"] == "PUBLISH")
    trace = read(out / "lifetime.json")
    installed = read(OLD / "D2-A/identity.json")["binaries"]
    actual = read(out / "identity.json")["binaries"]
    require(actual == installed, "runtime libraries")

    def instant(name, kind="return"):
        return next(
            ((e["ns"] - sent) / 1e6 for e in trace if e["name"] == name and e["kind"] == kind), None
        )

    v.update(
        rcl_take=read(out / "trace_summary.json")["counts"].get("ros2:rcl_take"),
        phase_ms=(sent - origin) / 1e6,
        stop_seen_ms=instant("request_stop", "call"),
        spin_return_ms=instant("spin_until_stopped") if out.name == "client-B" else instant("spin"),
        destroy_return_ms=instant("destroy_node"),
        end_ms=(end["ns"] - sent) / 1e6,
        context_ok_end=end["ok"],
        interrupt_ok=next((e["ok"] for e in seq if e["kind"] == "INTERRUPT"), None),
        handlers_restored=end["restored"],
        traffic_only=True,
        control_outputs=0,
    )
    return v


def lock():
    with stage("L0") as (out, res):
        code = (PLANNER / "ee_trajectory_node.py").read_text()
        require(
            "not self.reference_enabled:" in code
            and "self._send(self._message([self.ee_time]" in code,
            "review installed disabled mode",
        )
        save(
            out / "contract.json",
            dict(
                clients=DIAGNOSTICS,
                samples=300,
                topic=TOPIC,
                period_ms=5,
                depth=10,
                shutdown_after_first_publish_ms=1300,
                normal_timeout_s=10,
                stop="single launch SIGINT",
                same_node_safe_mode=False,
                planner=index_py(),
                native_authorization=False,
                freeze="R9",
            ),
        )
        save(
            out / "lifetime_map.md",
            """# L0 · 关闭顺序

A 沿用安装版入口与 R9 只收程序的默认初始化、单线程 spin、捕获键盘中断、销毁节点、按上下文状态关闭。轨迹节点 330–339。R9 额外观测各进程退出码。原 a995d665 在订阅取消息转换时异常，保留 SAFETY_STOP。

B 只加载 receiver_lifecycle.run。独占子进程记录 SIGINT/SIGTERM 停止请求，禁用该进程 rclpy 自动信号处理，显式单线程 spin_once 每次至多等待 50 ms。退出循环后依次 shutdown executor、remove_node、destroy_node、shutdown 上下文、恢复原信号处理。50 ms 小于原主管 10 s 等待限，回调耗时仍需实测。未调用旧 native_receiver.main。

两臂均用同一只收客户端、单调时钟、MpcObservation 深度 10、SHM、300 条 200 Hz，第一条发布后 1.3 s 请求退出。记录 Python 函数进出和系统追踪，未代理 take。原节点第 74、93、311–315 行构造控制发布器和定时器，参考未启用也可能发送位姿保持。没有经核验的无输出模式。禁止四个原节点槽，不以替身代填。
""",
        )
        res.append("Frozen active subscriber A/B. No supported output-free original-node mode.")


def decide():
    with stage("L1") as (out, res):
        full = []
        for slot in DIAGNOSTICS:
            p = ROOT / slot / "coverage.json"
            full.append(
                read(p)
                if p.exists()
                else dict(slot=slot, result="INTERRUPTED" if p.parent.exists() else "NOT_STARTED")
            )
        full.extend(
            dict(slot=k, result="BLOCKED_NO_OUTPUT_FREE_MODE")
            for k in ("node-A", "node-B", "drain-B", "active-B")
        )
        rows(out / "exit_coverage.csv", full)
        save(
            out / "gate.json",
            dict(
                ROOT_CAUSE="UNKNOWN",
                PATH_EVIDENCE="INSUFFICIENT",
                ONLINE_GATE="BLOCKED",
                historical="a995d665 SAFETY_STOP",
                original_node_tests=0,
                corrected_caller=False,
                same_provider_supported_exit=False,
                mechanism_only=True,
                shared_safety_qualified=False,
                reason="The installed timer can emit an MPC hold even when disabled. No supported control-free mode or qualified same-provider management record.",
            ),
        )
        res.append("BLOCKED. Only mechanism evidence, no supported same-provider qualification.")


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "L0":
        lock()
    elif action == "L1":
        decide()
    else:
        run(action)
