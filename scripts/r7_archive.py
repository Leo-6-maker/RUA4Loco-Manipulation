"""New immutable review catalogue. No action routes. Historical capture times only."""

import csv
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import (
    ARCHIVE,
    BENCH,
    CFG,
    R6,
    WS,
    finish,
    lines,
    read,
    require,
    rows,
    sha,
    source,
    stage_dir,
    write,
)
from replay_sys0 import respond
from review_sys0 import hand

from rua.evaluation.r1 import trace
from rua.harness.evidence import canonical
from rua.studio.native import SCENE, NativeModel, fingerprint

DISPLAY = Path("outputs/SYS0")


def pin(path, target):
    if not path.is_symlink():
        path.symlink_to(target.resolve(), target_is_directory=True)
    require(path.resolve(strict=True) == target.resolve(strict=True), "occupied link")


def readcsv(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def extra_marks(document, episode, events, geoms, registered, h):
    marks = document["events"]
    for k in list(marks):
        if "到位" in k or "正常退出后报错" in k:
            marks.pop(k)
    named = {}
    for ev in events:
        if ev["episode"] != episode or "command_sequence" not in ev:
            continue
        seq = ev["command_sequence"]
        name = ("张开", "闭合", "再开")[seq - 1]
        label = {
            "ACCEPTED_AND_CONSUMED": "已消费",
            "BOTH_MOVING": "双侧起动",
            "S_AT_TARGET": "S 首帧",
            "SERVICE_150": "P 完成 · T 等待",
            "T_STABLE": "T 满 200 ms",
        }.get(ev["event"])
        if label:
            named[name + " · " + label] = ev["row"]
    if episode in registered:
        named["B 末样本 · 相对工位"] = int(registered[episode]["registered_row"])
        for v in geoms:
            if v["run"] == episode and v["object"] == "desk" and int(v["site"]) in (1, 2):
                i = int(v["row"])
                named[f"工位 {v['site']} · 台面投影下界最小"] = i
    if episode.endswith("a995d665"):
        named["异常前末帧 · 报错在停机后"] = len(h) - 1
    return named


def stage_frames(folder, entry, model, d, selected, out):
    # Keep the full hand streams. Other runs keep the original review sampling plus audit events.
    spec, sim, _, frames = trace(folder, model)
    h = hand(folder)
    require(
        np.array_equal(sim[:, 7:], h[:, 16:41]) and np.array_equal(sim[:, 1], h[:, 1]), "mapping"
    )
    require(spec["sys0"]["model"] == entry["hand_model"], "hand")
    keep = set(selected.values())
    if entry["stage"] == "fingers":
        keep.update(range(len(h)))
    else:
        archived = R6.parents[1] / "SYS0/review" / folder.name / "frames.jsonl"
        require(sha(archived) == entry["frames"], "previous frames")
        keep.update(int(sim[:, 0].searchsorted(r["wall"])) for r in lines(archived))
    out.mkdir()
    path = out / "frames.jsonl"
    with path.open("x") as stream:
        for i in sorted(keep):
            x = h[i]
            f = frames[i]
            d.qpos[:] = x[16:43]
            mj.mj_fwdPosition(d.model, d)
            distance = np.linalg.norm(d.site("left_inner").xpos - d.site("right_inner").xpos)
            require(
                np.linalg.norm(d.site("x5_ee").xpos - f["ee"]) < 1e-6 and d.time == 0,
                "TCP projection",
            )
            f.update(
                q=x[16:43].tolist(),
                model=entry["hand_model"],
                gap=x[7],
                command=x[5],
                hand_seq=int(x[4]),
                support=int(x[10]),
                name="SYS0 " + entry["stage"],
                gap_fk_mm=1000 * float(distance),
                hand_row=i,
                hand_mono_s=x[0],
            )
            if i == len(h) - 1:
                f["state"] = "done" if entry["valid"] else "failed"
            stream.write(canonical(f) + "\n")
    return len(keep), sim, sha(path)


def main():
    require(sha(ARCHIVE / "index.json") == CFG["r6_index_sha256"], "R6 catalogue")
    original = read(ARCHIVE / "index.json")
    history = source("H01")
    events = lines(history / "event_chain.jsonl")
    projection = source("W2geometry")
    sites = readcsv(projection / "sweeps.csv")
    station = {r["run"]: r for r in readcsv(projection / "station_relative.csv")}
    out = stage_dir("Studio")
    meta = out / "catalogue"
    meta.mkdir()
    store = out / "reviews"
    store.mkdir()
    (DISPLAY / "archive").mkdir(parents=True, exist_ok=True)
    (DISPLAY / "review").mkdir(exist_ok=True)
    pin(DISPLAY / "archive" / out.name, meta)
    pin(DISPLAY / "review" / out.name, store)
    scene = NativeModel(WS / SCENE)
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    d = mj.MjData(model)
    index = {}
    checks = []
    markers = []
    for episode, entry in original.items():
        if entry["label"].startswith("历史"):
            continue
        slot = entry["label"].split()[0]
        folder = R6 / "runs" / episode
        for path, checksum in read(folder / "hashes.json").items():
            require(sha(folder / path) == checksum, path)
        origin = ARCHIVE / (episode + ".json")
        require(sha(origin) == entry["events"], episode)
        doc = read(origin)
        h = hand(folder)
        introduced = extra_marks(doc, episode, events, sites, station, h)
        target = store / episode
        count, samples, checksum = stage_frames(folder, entry, scene, d, introduced, target)
        for label, i in introduced.items():
            doc["events"][label] = samples[i, 0]
            markers.append(
                dict(
                    slot=slot,
                    episode=episode,
                    label=label,
                    hand_row=i,
                    hand_wall_s=h[i, 0],
                    display_wall_s=samples[i, 0],
                    sim_s=h[i, 1],
                    capture_skew_us=1e6 * (samples[i, 0] - h[i, 0]),
                    gap_mm=1000 * h[i, 7],
                )
            )
        if entry["stage"] == "fingers":
            doc["events"]["start"] = doc["events"]["闭合 · P 完成 · T 等待"]
            doc["reason"] = "R6 开闭再开 · P 为原 150 ms 回调，S 和 T 为离线判定。闭合被再开截断。"
        elif episode in station:
            doc["reason"] = "R6 站立 · 工位仅为几何投影，场景没有台面或方块。"
        elif episode.endswith("a995d665"):
            doc["reason"] = "R6 SAFETY_STOP · HOLD 已确认。停机时节点异常，最后物理帧早于报错。"
        result = meta / (episode + ".json")
        write(result, doc)
        label = entry["label"] if entry["stage"] != "fingers" else slot + " · 双指 · 旧合同通过"
        index[episode] = dict(
            entry, file=f"{out.name}/{episode}", label=label, frames=checksum, events=sha(result)
        )
        for op in ("load", "review"):
            _, reply = respond(meta, index, dict(op=op, key=episode))
            require(reply[0] == episode and (op != "load" or len(reply[1]) == count), "replay")
        checks.append(
            dict(
                slot=slot,
                episode=episode,
                frames=count,
                events=len(introduced),
                status=entry["label"],
                origin="R6_NATIVE_HISTORY",
            )
        )
        print(slot, count, len(introduced), flush=True)
    require(len(index) == 22, "exclude two older records")
    write(meta / "index.json", index)
    rows(out / "replay.csv", checks)
    rows(out / "markers.csv", markers)
    proof = dict(
        archive=out.name,
        index=sha(meta / "index.json"),
        source=fingerprint(WS / SCENE),
        scene=sha(BENCH / "scene.xml"),
        frames=sum(i["frames"] for i in checks),
        runs=len(index),
        new_events=len(markers),
        focus=next(k for k in index if k.endswith("9b4a5c2a")),
    )
    write(meta / "proof.json", proof)
    print(proof)
    finish(
        "Studio",
        out,
        "READ_ONLY",
        f"22 条 R6 历史记录，{proof['frames']} 帧。全部双指事件按原始行定位。",
    )


if __name__ == "__main__":
    main()
