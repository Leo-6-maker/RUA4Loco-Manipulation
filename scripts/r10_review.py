"""Join recorded RCL take times with matching monotonic callback and close events."""

import ctypes as c
import sys
from itertools import groupby

from r7_common import lines, rows
from r8_campaign import table
from r10_campaign import ROOT, read, require, save


def timestamps(folder):
    ptr, text, num = c.c_void_p, c.c_char_p, c.c_uint64
    base = c.CDLL("libbabeltrace.so.1", mode=c.RTLD_GLOBAL)
    ctf = c.CDLL("libbabeltrace-ctf.so.1", mode=c.RTLD_GLOBAL)

    def fn(lib, name, ret, *args):
        f = getattr(lib, "bt_" + name)
        f.restype, f.argtypes = ret, args
        return f

    ctx = fn(base, "context_create", ptr)()
    (meta,) = folder.rglob("metadata")
    require(
        ctx
        and fn(base, "context_add_trace", c.c_int, ptr, text, text, ptr, ptr, ptr)(
            ctx, bytes(meta.parent), b"ctf", None, None, None
        )
        >= 0,
        "trace",
    )
    it = fn(ctf, "ctf_iter_create", ptr, ptr, ptr, ptr)(ctx, None, None)
    require(it, "iterator")
    read = fn(ctf, "ctf_iter_read_event", ptr, ptr)
    name = fn(ctf, "ctf_event_name", text, ptr)
    advance = fn(base, "iter_next", c.c_int, ptr)
    index = fn(ctf, "ctf_get_iter", ptr, ptr)(it)
    meta_bytes = meta.read_bytes()
    require(b'name = "monotonic"' in meta_bytes and b"freq = 1000000000" in meta_bytes, "CTF clock")
    cycles = fn(ctf, "ctf_get_cycles", num, ptr)
    ns = []
    while ev := read(it):
        if name(ev) == b"ros2:rcl_take":
            ns.append(cycles(ev))
        require(advance(index) == 0, "trace")
    fn(ctf, "ctf_iter_destroy", None, ptr)(it)
    fn(base, "context_put", None, ptr)(ctx)
    return ns


def lifetime(slot):
    directory = ROOT / slot
    a = read(directory / "account.json")
    target = a["closure"]["sent_ns"][0]
    trace = read(directory / "lifetime.json")
    samples = lines(directory / "listener.jsonl")
    take = timestamps(directory)
    calls = [e["ns"] for e in samples if e["kind"] == "CALLBACK"]
    require(
        len(take) == len(calls) == read(directory / "coverage.json")["rmw_takes"]
        and all(0 <= b - a for a, b in zip(take, calls, strict=True)),
        "take clocks",
    )
    points = [("主管请求 SIGINT", target), ("最后应用 RCL take", take[-1]), ("最后回调", calls[-1])]
    points.extend((e["kind"], e["ns"]) for e in samples if e["kind"] in ("INTERRUPT", "END"))
    points.extend(
        (e["module"] + "." + e["name"], e["ns"])
        for e in trace
        if e["kind"] == "return" and e["ns"] >= target
    )
    return [
        dict(arm=slot, event=label, ns=ns, ms=(ns - target) / 1e6, callbacks=len(calls))
        for label, ns in sorted(points, key=lambda p: p[1])
    ]


def assemble():
    result = {}

    def add(key, heading, about, axis, cols, data, limit=None):
        result[key] = dict(
            heading=heading, about=about, axis=axis, cols=cols, data=data, limit=limit
        )

    for item in lines(ROOT / "E2/proposals.jsonl"):
        d = item["projections"]["default"]["bound"]
        h = item["projections"]["legacy"]["bound"]
        data = []
        require(d["times"] == h["times"], "grid mismatch")
        for i, t in enumerate(d["times"]):
            data.append(
                [
                    round((t - item["controller_s"]) * 1000),
                    d["distance_m"][i] * 1000,
                    h["distance_m"][i] * 1000,
                    10.0,
                    "仅参考 · 未派发",
                ]
            )
        add(
            "E2 · " + item["run"][-8:],
            "距同一实测 TCP 的距离   /   mm",
            f"R6 真实前缀  ·  离线候选  ·  姿态差 {item['rotation_rad'] * 180 / 3.14159265:.3f}°  ·  两种绑定均超限。50 ms 起两条曲线重合。",
            "窗口时间  /  ms",
            ["默认绑定", "历史绑定", "位置上限"],
            data,
            10.0,
        )
    for (family, fraction), group in groupby(
        lines(ROOT / "E1/cycles.jsonl"), lambda x: (x["series"], x["follow"])
    ):
        data = [
            [
                e["query"] * 0.5,
                e["actual"][2] * 1000 - 460,
                e["reference"][2] * 1000 - 460,
                e["atoms"][0]["hand_m"] * 1000,
                e["stage"],
            ]
            for e in group
        ]
        add(
            f"E1 · {family} · {fraction:.0%}",
            "合成跟随    /    高于初始物体的 Z 与单指开度   ·   mm",
            "合成输入  ·  每次重观测后提交第 10 点。接触和物体高度为预设输入，未进行物理积分。",
            "任务时刻  /  s",
            ["合成 TCP", "延续参考", "单指开度"],
            data,
        )
    records = table(ROOT / "E0/historical.csv")
    add(
        "E0 · EXPERT",
        "原报告八条 Expert 记录    /    mm",
        "历史结果  ·  06-expert-f2 位移低于 80 mm。原始连续持物时长缺测。",
        "独立历史回合",
        ["方向位移", "物体抬升", "移动门槛"],
        [
            [i, float(r["directional_mm"]), float(r["lift_mm"]), 80.0, r["id"]]
            for i, r in enumerate(records, 1)
        ],
        80.0,
    )
    for arm in ("client-A", "client-B"):
        points = lifetime(arm)
        add(
            "L1 · " + arm,
            "订阅与关闭事件    /    相对主管退出请求的毫秒数",
            f"隔离诊断  ·  {points[0]['callbacks']} 次回调  ·  启动器、接收器、消息源均返回 0。仅列实测事件，处理器实际收信号时刻未知。",
            "事件序号",
            ["相对请求时间"],
            [[i, e["ms"], e["event"]] for i, e in enumerate(points, 1)],
        )
    return result


if __name__ == "__main__":
    archive = assemble()
    if sys.argv[1:] == ["review"]:
        save(ROOT / "tests/review.json", archive)
        rows(ROOT / "tests/exit_events.csv", lifetime("client-A") + lifetime("client-B"))
    else:
        require(archive == read(ROOT / "tests/review.json"), "replay")
    print(len(archive), sum(len(t["data"]) for t in archive.values()))
