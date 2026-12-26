"""Index sealed native samples and time-stamped events for read-only Studio."""

import re
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, WS, lines, read, require, rows, sha, write
from r10_campaign import index
from r14_score import runpath
from review_sys0 import hand
from wbc_cache import cache_check, stable

from rua.evaluation.r1 import trace
from rua.evaluation.r2 import table
from rua.harness.evidence import canonical
from rua.studio.native import SCENE, NativeModel, fingerprint

NA = "UNKNOWN"


def render(slot, target):
    name = slot.name
    require(index(slot) == read(slot.parent / (name + ".seal")), "slot changed")
    path = runpath(slot)
    spec, sim, ev, frames = trace(path, NativeModel(WS / SCENE))
    grant = read(slot / "admission.json")
    h = hand(path)
    a = table(path, "sim2")
    controls = a[a[:, 3] == 3]
    journal = lines(path / "startup.jsonl")
    require(
        np.array_equal(sim[:, 7:], h[:, 16:41])
        and np.array_equal(sim[:, 1], h[:, 1])
        and len(controls) == len(h),
        "samples",
    )
    verdict = read(slot / "verdict.json")
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    data = mj.MjData(model)
    target.mkdir()
    samples = []
    with (target / "frames.jsonl").open("x") as stream:
        for i, (x, f) in enumerate(zip(h, frames, strict=True), 1):
            data.qpos[:] = x[16:43]
            mj.mj_fwdPosition(model, data)
            require(np.max(abs(data.site("x5_ee").xpos - f["ee"])) < 1e-6 and data.time == 0, "EEF")
            gap = float(
                np.linalg.norm(data.site("left_inner").xpos - data.site("right_inner").xpos) * 1000
            )
            f.update(
                q=x[16:43].tolist(),
                model=spec["sys0"]["model"],
                cycle=i,
                gap_mm=gap,
                foot=int(x[10]),
                elapsed=x[0] - h[0, 0],
                state="replay" if i < len(h) else ("done" if verdict["qualified"] else "failed"),
            )
            stream.write(canonical(f) + "\n")
            samples.append(
                dict(
                    cycle=i,
                    wall_s=x[0],
                    sim_s=x[1],
                    physical_step=round(x[1] / 0.002),
                    base_z_m=x[18],
                    tcp_z_m=f["ee"][2],
                    left_m=x[41],
                    right_m=x[42],
                    gap_mm=gap,
                    support=int(x[10]),
                    applied=int(x[4]),
                    rl=int(controls[i - 1, 7]),
                    inference=int(sim[i - 1, 2]),
                )
            )
    rows(target / "samples.csv", samples)
    entries = []
    markers = {}

    def put(
        label,
        t,
        src,
        level,
        *,
        cycle=None,
        request=NA,
        state=NA,
        progress=NA,
        reason="",
        marker="",
        lower=NA,
        srcstamp=None,
    ):
        idx = (
            max(0, min(int(np.searchsorted(h[:, 0], t)), len(h) - 1))
            if cycle is None
            else cycle - 1
        )
        if marker:
            markers[marker] = idx
        entries.append(
            dict(
                slot=name,
                run=path.name,
                run_id=grant["run_id"],
                generation=journal[0]["source"],
                event=label,
                source=src,
                cycle=cycle or NA,
                physical_step=round(h[idx, 1] / 0.002) if cycle else NA,
                sim_s=h[idx, 1] if cycle else NA,
                mono_s=t,
                source_mono_s=t if srcstamp is None else srcstamp,
                lower=lower,
                aligned_cycle=idx + 1,
                fsm=state,
                progress=progress,
                evidence=level,
                request=request,
                failure=reason or "NONE",
            )
        )

    first = int(controls[controls[:, 4] == 27, 86][0])
    raw = (path / "sim.log").read_bytes()
    if raw.count(b"\r") >= 602 and b"100.00% - Getting up\r" in raw:
        for k, title in [
            (first + 201, "预起立完成"),
            (616, "历史早发检查点"),
            (first + 600, "进度显示 100.00%"),
            (first + 601, "内部完成条件"),
        ]:
            if k <= len(h):
                put(
                    title,
                    h[k - 1, 0],
                    "redraw + interpolation",
                    "DERIVED",
                    cycle=k,
                    marker="推算 · " + title,
                )
    for item in journal:
        key = item["event"]
        f = item.get("facts", {})
        t = item.get("receipt", item["mono"])
        label = {
            "GETUP": "FSM 已进入 GetUp",
            "DONE": "正式完成行接收",
            "RL": "FSM 已进入 RL",
            "CONSUME": "消费单次许可",
        }.get(key, "")
        if f:
            label = f"检查 {item['seq']} · 臂反馈 {(t - f['times'][4]) * 1000:.2f} ms"
        put(
            key,
            t,
            "sim.stdout" if "receipt" in item else "supervisor",
            "RECEIVED" if "receipt" in item else "MEASURED",
            marker="实测 · " + label if label else "",
            cycle=f.get("cycle", item.get("cycle")),
            request="1" if key in ("CHECK", "CONSUME", "RL_OBSERVED") else NA,
            state=item["state"],
            lower=item.get("lower", NA),
            srcstamp=NA if "receipt" in item else t,
        )
    for row in a:
        code = int(row[3])
        if code in (1, 2, 14) or (code == 3 and row[4]):
            num = int(row[5]) if code != 3 else 1 + list("01352").index(str(int(row[4]) - 27))
            key = "01352"[num - 1]
            k = {1: "callback", 2: "inbox", 14: "take", 3: "read"}[code]
            put(
                k,
                row[1],
                "sim2.bin",
                "MEASURED",
                cycle=int(row[7]) if code == 14 else (int(row[86]) if code == 3 else None),
                request=key,
                marker="实测 · 读取键 " + key if code == 3 else "",
            )
    if len(controls[controls[:, 7] == 1]):
        active = controls[controls[:, 7] == 1][0]
        put(
            "RL control flag",
            active[1],
            "sim2.bin",
            "MEASURED",
            cycle=int(active[86]),
            state="RL",
            marker="实测 · 首个 RL 控制周期",
        )
    if np.any(sim[:, 2]):
        first_forward = int(np.flatnonzero(sim[:, 2])[0])
        put(
            "first inference counter",
            sim[first_forward, 0],
            "sim.bin",
            "MEASURED",
            cycle=first_forward + 1,
            state="RL",
            marker="实测 · 首个推理计数",
        )
    for t, k, v in ev:
        if k in (
            "mode",
            "key",
            "published",
            "abort_cause",
            "error",
            "exit",
            "phase",
            "hand_sent",
            "hand_effect",
            "hand_seen",
        ) or (k == "create" and v["value"] == "1"):
            value = v.get("value", "") if isinstance(v, dict) else v
            title = "实测 · " + str(v) if k == "mode" else ""
            if k == "abort_cause":
                title = "实测 · 发前拒绝" if v == "stale state" else "实测 · 中断"
            if k == "hand_effect":
                title = f"实测 · 动作 {int(v[4])} 指距到位"
            put(
                k + " " + str(value)[:64],
                t,
                "ros.jsonl",
                "MEASURED",
                request=str(value) if k in ("key", "published", "create") else NA,
                reason=v if k in ("abort_cause", "error") else "",
                marker=title,
            )
    for log in ("caller.jsonl", "receiver.jsonl"):
        if (path / log).exists():
            for item in lines(path / log):
                put(
                    item["kind"] + " " + item.get("method", ""),
                    item["mono_ns"] / 1e9,
                    log,
                    "MEASURED",
                    marker="实测 · " + item["kind"]
                    if item["kind"] in ("DENY", "SUBMIT_INTENT")
                    else "",
                )
    entries.sort(key=lambda x: x["mono_s"])
    for i, x in enumerate(entries, 1):
        x["seq"] = i
    rows(target / "startup_events.csv", entries)
    write(
        target / "index.json", {path.name: dict(bench=BENCH.name, hand_model=spec["sys0"]["model"])}
    )
    failures = [v for t, k, v in ev if k == "abort_cause"]
    reason = failures[0] if failures else verdict.get("error", "")
    brief = "站立、HOLD 与退出通过" if verdict["qualified"] else "未通过 · " + reason
    if reason.startswith("Stale feedback"):
        brief = (
            "已进入 WBC。反馈过期触发中止，原生 HOLD 已确认。"
            if "HOLD" in [v for _, k, v in ev if k == "mode"]
            else "WBC 反馈过期。"
        )
    elif reason == "stale state":
        brief = "GetUp 已完成。发令前机械臂反馈超过 100 ms，未发布键 1。"
    elif name == "Q-D" and verdict["qualified"]:
        brief = "真实宏机会已撤销，原入口零调用，无手指指令。"
    elif name == "Q-A" and verdict["qualified"]:
        brief = "夹爪宏一次实收，空载开、闭、再开。"
    write(
        target / "viewer.json",
        dict(
            index=sha(target / "index.json"),
            frames=sha(target / "frames.jsonl"),
            source=fingerprint(WS / SCENE),
            scene=sha(BENCH / "scene.xml"),
            markers=markers,
            run=path.name,
            count=len(h),
            title=f"{grant['version']}  /  {name}  ·  {path.name[-8:]}",
            initial=markers.get(
                "实测 · 动作 2 指距到位",
                markers.get(
                    "实测 · 发前拒绝",
                    markers.get(
                        "实测 · 中断",
                        markers.get("实测 · DENY", markers.get("实测 · 读取键 1", 615)),
                    ),
                ),
            ),
            summary=brief + "   实测事件按邻近帧显示，推算仅作定位。",
            button="逐项记录",
        ),
    )
    managed = read(path / "managed.json")
    launcher = (path / "logs/latest/launch.log").read_text()
    pids = re.findall(r"process started with pid \[(\d+)\]", launcher)
    leaves = {p: launcher.count(f"process has finished cleanly [pid {p}]") == 1 for p in pids}
    libs = read(slot / "libraries.json")
    exit_info = dict(
        probe=read(path / "exit.json")["returncode"],
        child=[v for t, k, v in ev if k == "exit"],
        clean=leaves,
        manager_closed=not managed["context"],
        order=[u[2] for u in managed["events"] if u[3] == "return"][-5:],
        after=read(slot / "after.json"),
        stable=stable(libs) == stable(read(R6 / "slots/W0-01/active.json")),
        codegen=cache_check(libs, path, slot / "codegen")
        == read(R6 / "cache-review.json")["output"],
    )
    write(target / "exit.json", exit_info)
    return entries, dict(
        slot=name,
        run=path.name,
        attempts=1,
        role="development" if name == "D0" else "confirmation",
        status=read(path / "metrics.json")["status"],
        qualified=verdict["qualified"],
        first_failure=reason,
        frames=len(h),
        sim_s=h[-1, 1],
        rl_publish=sum(k == "published" and v == "1" for t, k, v in ev),
        rl_read=int(sum(controls[:, 4] == 28)),
        active_rl=bool(controls[:, 7].any()),
        hand_requests=sum(k == "hand_sent" for t, k, v in ev),
        probe=exit_info["probe"],
        clean_leaves=sum(leaves.values()),
        hold=verdict.get("hold", "NA"),
    )


def main(root):
    dest = root / "results"
    dest.mkdir()
    trials = []
    calls = []
    events = []
    for name in ("D0", "X1", "X2", "Q-D", "Q-A"):
        slot = root / name
        if slot.exists():
            ev, r = render(slot, dest / name)
            events.extend(ev)
            trials.append(r)
            v = read(slot / "verdict.json")
            caller = runpath(slot) / "caller.jsonl"
            decisions = lines(caller) if caller.exists() else []
            received = lines(runpath(slot) / "receiver.jsonl")
            calls.append(
                dict(
                    slot=name,
                    opportunity=sum(x["kind"] == "OPPORTUNITY" for x in decisions),
                    decision="DENY"
                    if any(x["kind"] == "DENY" for x in decisions)
                    else "SUBMIT"
                    if any(x["kind"] == "SUBMIT_INTENT" for x in decisions)
                    else "NO_OPPORTUNITY",
                    received_macro=sum(
                        x["kind"] == "call"
                        and x["method"] == "exercise"
                        and x["stage"] == "fingers"
                        for x in received
                    ),
                    hand_requests=r["hand_requests"],
                    effect="NA"
                    if not name.startswith("Q")
                    else ("NO_MOTION" if name == "Q-D" else "OPEN_CLOSE_OPEN")
                    if v["qualified"]
                    else "UNQUALIFIED",
                )
            )
        else:
            trials.append(
                dict(
                    slot=name, attempts=0, status="NOT_ADMITTED", first_failure="prior slot failed"
                )
            )
            calls.append(
                dict(
                    slot=name,
                    opportunity="NA",
                    received_macro="NA",
                    hand_requests="NA",
                    effect="NA",
                )
            )
    rows(dest / "trials.csv", trials)
    rows(dest / "dispatch.csv", calls)
    rows(dest / "startup_events.csv", events)
    print(trials)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
