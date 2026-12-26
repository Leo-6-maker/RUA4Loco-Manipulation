"""Identify the external call site and account for every required child."""

import subprocess
from pathlib import Path

from r7_common import R6, lines, read, require, rows, sha
from r8_campaign import LAUNCH, ROOT, anchor, save, stage

CONFIG = Path("configs/experiments/SYS0_R8.json")


def boundary(*, whole, single=False, wait=False, automatic=False):
    if single and wait and not automatic:
        return "STEP"
    return "MACRO" if whole else "READ_ONLY"


def freeze():
    card = read(CONFIG)
    with stage("B0", ["A0"], sha(CONFIG)) as (out, res):
        require(
            sha(LAUNCH)
            == sha(Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/launch" / LAUNCH.name),
            "overlay",
        )
        links = {
            "scripts/run_wbc_harness.py": 'spec["sys0"]["stage"] = role["task"]',
            "scripts/run_sys0.py": "scripts/native/sys0_probe.py",
            "scripts/native/sys0_probe.py": "self.action(seq, value)",
            "scripts/native/sys0_hand.hpp": "rx.step(d->time)",
            "scripts/native/sys0_receiver.hpp": "target = travel",
        }
        require(all(s in Path(p).read_text() for p, s in links.items()), "audit changed")
        for n in (2, 3, 4):
            spec = read(R6 / f"slots/W0-0{n}/intent.json")
            require(
                spec["role"]["task"] == "fingers"
                and spec["provider"] == card["native"]["provider"],
                "provider",
            )
        require(boundary(whole=True) == card["native"]["boundary"], "macro")
        save(
            out / "contract.json",
            dict(
                **card, source={p: sha(Path(p)) for p in links}, frozen=anchor()["frozen_identity"]
            ),
        )
        res.append("MACRO at batch boundary only. No independent successor or live permission.")


def history():
    with stage("X0a", ["A0"]) as (out, res):
        chain = []
        for item in read(ROOT / "A0/exits.json"):
            run = R6 / "runs" / item["run"]
            raw = lines(run / "ros.jsonl")
            log = next((run / "logs").glob("20*/launch.log"))
            start = {v["role"]: v["wall"] for _, k, v in raw if k == "child"}
            end = {
                name: entry
                for name, entry in zip(["sim", "wbc"], item["wrapper_exits"], strict=True)
            }
            roots = item["roots"]
            probe = next(
                p.name.split("_")[1]
                for p in (run / "logs").glob("python3*.log")
                if p.name.split("_")[1] != str(item["processes"]["ee_trajectory_node"]["pid"])
            )
            offset = next(
                (v["unix_ns"] - v["mono_ns"]) * 1e-9 for t, k, v in reversed(raw) if k == "clock"
            )
            for name in ["probe", "sim", "wbc", *item["processes"]]:
                leaf = item["processes"].get(name)
                if leaf:
                    stamp = next(
                        float(line.split()[0]) - offset
                        for line in log.read_text().splitlines()
                        if f"started with pid [{leaf['pid']}]" in line
                    )
                    pid, parent, group = leaf["pid"], roots["wbc"], "UNKNOWN"
                    finished, code = leaf["finished"], leaf["exit"]
                elif name == "probe":
                    pid, parent, group = probe, "xvfb-run", "UNKNOWN"
                    stamp = next(t for t, k, v in raw if k == "clock")
                    finished, code = item["final"], item["aggregate"]["launcher"]
                else:
                    pid, parent, group = roots[name], probe, roots[name]
                    stamp = start[name]
                    finished, code = end[name]
                chain.append(
                    dict(
                        slot=item["slot"],
                        episode=item["run"],
                        role=name,
                        pid=pid,
                        parent_by_source=parent,
                        session_by_source=group,
                        os_parent_and_group="UNKNOWN",
                        start_marker_s=stamp,
                        clock="mono",
                        start_source="launch.log"
                        if leaf
                        else ("first clock" if name == "probe" else "child event"),
                        signal_s=leaf["signal"][0]
                        if leaf
                        else (item["receipt_signals"][0] if name == "wbc" else "UNKNOWN"),
                        finish_marker_s=finished,
                        exit_code=code,
                        scope="wrapper for probe" if name == "probe" else "process",
                        stdout_stderr=(
                            "sim.log"
                            if name == "sim"
                            else "probe.log"
                            if name == "probe"
                            else "wbc.log"
                        ),
                        hold_ack=item["ack_s"],
                        tail_rad=item["tail_rad"],
                        pending=item["aggregate"]["pending"],
                        stopped=item["aggregate"]["ack"] and item["aggregate"]["late"] == 0,
                        historical=item["status"],
                        classification=item["classification"],
                        callback_queue="UNKNOWN",
                        flush_time="UNKNOWN",
                    )
                )
            text = (run / "wbc.log").read_text(errors="replace")
            if "Traceback" in text:
                save(out / "traceback.txt", text[text.index("Traceback") :])
        rows(out / "exit_chain.csv", chain)
        save(
            out / "packages.txt",
            subprocess.check_output(
                [
                    "dpkg-query",
                    "-W",
                    "python3.12",
                    "ros-jazzy-rclpy",
                    "ros-jazzy-launch",
                    "ros-jazzy-launch-ros",
                    "ros-jazzy-rmw-fastrtps-cpp",
                    "ros-jazzy-tracetools",
                ],
                text=True,
            ),
        )
        res.append("R0-08 required manager failed during shutdown. Retain SAFETY_STOP.")


if __name__ == "__main__":
    freeze()
    history()
