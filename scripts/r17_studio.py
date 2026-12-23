"""Export physical frames and the actual local supervisor decisions, including the abort."""

import sys
from pathlib import Path

import numpy as np
from r7_common import lines, read, require, rows, sha, write
from r14_export import render
from r14_score import runpath
from r16_effects import local_position
from r16_studio import aligned
from r17_batch import OUT

from rua.evaluation.r2 import table


def project(slot, dest):
    name = slot.name
    p = runpath(slot)
    ev = lines(p / "ros.jsonl")
    sup = lines(p / "supervision.jsonl")
    folder = dest / name
    _, summary = render(slot, folder)
    meta = read(folder / "viewer.json")
    frames = lines(folder / "frames.jsonl")
    times = [f["wall"] for f in frames]

    def get(k, v=None):
        return next(t for t, x, y in ev if x == k and (v is None or v == y))

    start = get("phase", "B_hold")
    check = get("precheck")
    first = next((t, v) for t, k, v in ev if k == "ee" and v[2])
    endpoint = first[1][1][:3]
    enabled = first[0]
    anchors = {
        "启用 EE": enabled,
        "首策略携带初始化目标": get("policy_window"),
        "旧端点首次超过 10 mm": next(
            t
            for t, k, v in ev
            if k == "ee" and v[2] and np.linalg.norm(np.subtract(v[1][:3], endpoint)) > 0.01
        ),
        "原站立开始 · 无外部租约": start,
        "实际保护读取与预检记录": check,
        "原预览记录": get("sys0_preview"),
        "键 2 停止": get("key", "2"),
        "HOLD 回执 · 按最近帧": get("mode", "HOLD"),
    }
    active = [f for f in frames if start <= f["wall"] < start + 4]
    f0 = active[0]

    def points(key):
        return np.asarray([f[key][:3] for f in active])

    def mm(key):
        return round(1000 * (points(key)[-1] - points(key)[0])[2], 5)

    drift = 1000 * np.max(np.linalg.norm(points("tcp") - points("tcp")[0], axis=1))
    summary.update(
        world_z_mm=mm("tcp"),
        mount_z_mm=mm("mount"),
        local_tcp_z_mm=1000 * (local_position(active[-1]) - local_position(f0))[2],
        drift_mm=drift,
        imu_span_mm=1000 * float(np.ptp(points("imu")[:, 2])),
        imu_min_m=float(min(points("imu")[:, 2])),
        imu_max_m=float(max(points("imu")[:, 2])),
        four_support=all(f["foot"] == 15 for f in active),
        samples=len(active),
        measured_end=active[-1]["wall"],
        no_reach=True,
        c_progress_mm="NA",
        rms_mm="NA",
        peak_mm="NA",
        preview_interval_ms=1000 * (get("sys0_preview") - check),
    )
    common = read(p / "metrics.json")["chain"]
    summary.update(
        stop_ack_ms=common["ms"]["ack"],
        late_apply=common["late_apply"],
        last_apply=common["last_apply"],
        stop_key_count=sum(k == "key" and v == "2" for _, k, v in ev),
    )
    trip = next((e for e in sup if e["event"] == "TRIP"), None)
    if trip:
        anchors["独立监督锁止"] = trip["ns"] / 1e9
        summary.update(
            due=trip["due"] / 1e9,
            trip=trip["ns"] / 1e9,
            overdue_ms=(trip["ns"] - trip["due"]) / 1e6,
        )
    review = []
    for ch in ("ac", "bc"):
        commits = {r["seq"]: r for r in sup if r["event"] == "COMMIT" and r["key"] == ch}
        reads = [r for r in sup if "ages" in r]
        peak = max(reads, key=lambda r: r["ages"][ch])
        key = peak["seq"][ch]
        r = commits[key]
        anchors[ch + " 峰值前的最后提交"] = r["ns"] / 1e9
        lo = r["source"] / 1e9
        hi = peak["ns"] / 1e9
        bridge = table(p, "bridge")
        sim2 = table(p, "sim2")
        block = bridge[(bridge[:, 1] > lo) & (bridge[:, 1] < hi)]
        rx = sim2[(sim2[:, 3] == 8) & (sim2[:, 1] > lo) & (sim2[:, 1] < hi)]
        summary.update(
            {
                ch + "_age_ms": peak["ages"][ch] / 1e6,
                ch + "_seq": key,
                ch + "_dds_ms": (r["received"] - r["dds"]) / 1e6,
                ch + "_source": lo,
                ch + "_last_commit": r["ns"] / 1e9,
                ch + "_delivery_ms": (r["ns"] - r["source"]) / 1e6,
                ch + "_bridge_rows": len(block),
                ch + "_arm_receipts": len(rx),
                ch + "_next_seq": next((v for v in commits if v > key), None),
                ch + "_missing_seq": max(commits) - min(commits) + 1 - len(commits),
            }
        )
        for x in reads:
            s = commits[x["seq"][ch]]
            review.append(
                dict(
                    slot=name,
                    channel=ch,
                    kind=x["event"],
                    read_ns=x["ns"],
                    age_ms=x["ages"][ch] / 1e6,
                    host_age_ms=x["real_ages"][ch] / 1e6,
                    seq=s["seq"],
                    graph_gid=s["gid"],
                    writer_ns=s["dds"],
                    dds_received_ns=s["received"],
                    take_ns=s["take"],
                    callback_ns=s["callback"],
                    commit_ns=s["ns"],
                    header_ns=s["header"],
                    source_lower_mono_ns=s["source"],
                    clock_bracket_ns=s["hi"] - s["lo"],
                )
            )
    require(not any(k in ("send", "hand_sent") for _, k, v in ev), "stand only")
    meta["markers"].update(aligned(times, anchors))
    meta.update(
        title="SYS0-R17.1 / 原生 " + name + " · " + p.name[-8:],
        initial=meta["markers"]["独立监督锁止" if trip else "旧端点首次超过 10 mm"],
        summary=("G2 保护中断 · 原生 HOLD 已确认" if trip else "G1 站立资格通过")
        + "    未获得新参考写权，运动与活动取消未运行",
    )
    write(folder / "info.json", meta)
    write(folder / "anchors.json", anchors)
    write(folder / "physical.json", summary)
    return summary, review, dict(hash=sha(folder / "info.json"), name=meta["title"])


def main(dest):
    dest.mkdir()
    index = {}
    results = []
    logs = []
    for k in ("G1", "G2"):
        result, review, index[k] = project(OUT / k, dest)
        results.append(result)
        logs.extend(review)
        print(k, result["drift_mm"], result["ac_age_ms"], result["bc_age_ms"])
    rows(dest / "feedback_age.csv", sorted(logs, key=lambda x: x["read_ns"]))
    rows(dest / "physics.csv", results)
    write(dest / "sessions.json", index)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
