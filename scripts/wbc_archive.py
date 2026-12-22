"""Seal Studio projections from the original native hand-aware records; no writers."""

from pathlib import Path

import mujoco as mj
import numpy as np
from replay_sys0 import respond
from review_sys0 import hand
from wbc_ledger import BENCH, HISTORY, OLD, ROOT, WS, check, lines, log, need, read, sha, write_json

from rua.evaluation.record import run_dir
from rua.studio.archive import inspect_run
from rua.studio.native import SCENE, fingerprint


def arch():
    check()
    display = Path("outputs/SYS0")
    (display / "review").mkdir(exist_ok=True)
    out = run_dir(display, "archive")
    index = {}
    records = []
    for e in log():
        if e["kind"] != "finish" or not e["run"]:
            continue
        src = ROOT / "slots" / e["slot"]
        folder = ROOT / "runs" / e["run"]
        if e["slot"] == "R0-08":
            src = sorted((ROOT / "postmortem").glob("*/postmortem.json"))[-1].parent
        if not (src / "review/frames.jsonl").exists():
            print("No recorded frames", e["run"])
            continue
        role = read(ROOT / "slots" / e["slot"] / "intent.json")["role"]
        status = (
            "通过"
            if e["status"] == "PASS"
            else (
                "缓存核验异常"
                if e["status"] == "TECH_ERROR"
                else "退出异常"
                if e["status"] == "SAFETY_STOP"
                else "未取得状态"
            )
        )
        kind = "站立" if role["task"] == "stand" else "双指"
        if role["phase"] == "R0":
            kind = ("旧观测" if role["condition"] == "stale" else "正常") + role["arm"]
        records.append(
            (
                e["slot"] + " · " + kind + " · " + status,
                folder,
                src / "review",
                src / "api",
                e["status"] == "PASS",
            )
        )
    for p in HISTORY:
        rev = next(
            f.parent
            for f in (OLD / "review").glob("*/result.json")
            if read(f)["run"] == p.name and (f.parent / "frames.jsonl").exists()
        )
        records.append(("历史 · " + read(rev / "result.json")["stage"], p, rev, None, True))
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    data = mj.MjData(model)
    total = 0
    for label, folder, d, api, passed in records:
        key = folder.name
        for file, h in read(folder / "hashes.json").items():
            need(sha(folder / file) == h, file)
        frames = lines(d / "frames.jsonl")
        meta = read(folder / "manifest.json")["sys0"]
        samples = hand(folder)
        raw = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
        for frame in frames:
            i = np.searchsorted(raw[:, 0], frame["wall"])
            need(
                frame["wall"] == raw[i, 0]
                and frame["q"] == samples[i, 16:43].tolist()
                and frame["gap"] == samples[i, 7],
                "projection",
            )
            data.qpos[:] = frame["q"]
            mj.mj_fwdPosition(model, data)
            need(
                np.linalg.norm(data.site("x5_ee").xpos - frame["ee"]) < 1e-6 and data.time == 0,
                "FK",
            )
        doc = inspect_run(folder)
        marks = doc["events"]
        for t, k, v in lines(folder / "ros.jsonl"):
            if k == "hand_effect":
                marks[["张开", "闭合", "再次张开"][int(v[4]) - 1] + " · 到位"] = v[0]
            if k == "key" and v == "5":
                marks["切入 WBC"] = t
        if "退出异常" in label:
            marks["正常退出后报错 · 末帧"] = marks["end"]
        if api is not None:
            observation = read(api / "observation.json")
            result = observation["result"]
            marks["请求站立观测"] = observation["started"]
            marks["观测来源"] = result["evidence_refs"][0]["received"]
            marks["读取完成" if result["effect"] == "VERIFIED" else "发前拒绝"] = result["decided"]
            if result["rereads"]:
                marks["重新读取"] = result["evidence_refs"][-1]["received"]
            why = result["reason"]
            if (api / "refusal.json").exists():
                marks["触达发前拒绝"] = read(api / "refusal.json")["result"]["decided"]
                why += " / 未发触达，首点 %.2f mm" % (
                    1000 * read(api / "path.json")["offsets_m"][0]
                )
            doc["reason"] = label + " · " + why
        else:
            doc["reason"] = label + " · 旧记录，只读对照"
        marks["start"] = marks.get("闭合 · 到位", marks.get("请求站立观测", marks["R1_drift"]))
        path = out / (key + ".json")
        write_json(path, doc)
        link = display / "review" / key
        if not link.exists():
            link.symlink_to(d.resolve(), target_is_directory=True)
        need(link.resolve() == d.resolve(), "review identity")
        index[key] = dict(
            file=key,
            stage=meta["stage"],
            hand_model=meta["model"],
            bench=meta["bench"],
            label=label,
            valid=passed,
            frames=sha(d / "frames.jsonl"),
            events=sha(path),
        )
        for op in ("review", "load"):
            result, payload = respond(out, index, dict(op=op, key=key))
            need(payload[0] == key, "reply")
        total += len(frames)
    write_json(out / "index.json", index)
    info = dict(
        archive=out.name,
        index=sha(out / "index.json"),
        scene=sha(BENCH / "scene.xml"),
        source=fingerprint(WS / SCENE),
        runs=len(index),
        frames=total,
    )
    write_json(out / "proof.json", info)
    print(info)
    return out


if __name__ == "__main__":
    arch()
