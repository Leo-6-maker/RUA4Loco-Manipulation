"""Reconcile immutable R6 slots, replay identities, causality and registration."""

import csv
from collections import Counter
from itertools import combinations
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import (
    ARCHIVE,
    BASE,
    BENCH,
    CFG,
    R6,
    SPEC,
    WS,
    digest,
    finish,
    lines,
    read,
    require,
    rows,
    sha,
    slots,
    stage_dir,
    write,
)
from review_sys0 import hand
from wbc_cache import cache_check, stable
from wbc_truth import evaluate

from rua.evaluation.r1 import restarts
from rua.studio.native import SCENE, fingerprint, pose


def sealed():
    sums = {}
    for line in (R6 / "SHA256SUMS.txt").read_text().splitlines():
        key, name = line.split("  ", 1)
        p = R6 / name
        require(
            p.resolve().is_relative_to(R6.resolve()) and not p.is_symlink() and name not in sums,
            name,
        )
        require(sha(p) == key, name)
        sums[name] = key
    entries = lines(R6 / "events.jsonl")
    state = read(R6 / "state.json")
    require(
        state["ledger_digest"] == digest(entries)
        and state["pending"] == []
        and state["gates"]["Z0"] == "PASS",
        "R6 seal",
    )
    before = None
    for i, e in enumerate(entries):
        require(
            e["index"] == i and before == e["previous"] and e["campaign_id"] == "c02", "R6 chain"
        )
        require(all(sums[name] == v for name, v in e["proof"].items()), "proof")
        before = digest(e)
    return sums, entries


def identity(folder):
    pins = read(R6 / "provider.json")
    repair = read(R6 / "cache-review.json")
    spec = read(folder / "manifest.json")
    build = pins["build"]
    inputs = {
        **pins["inputs"],
        **build["link"]["inputs"],
        **spec["trace_build"]["inputs"],
        **spec["pair"]["inputs"],
    }
    require(
        len(pins["inputs"]) == 17 and all(sha(WS / k) == h for k, h in inputs.items()),
        "install and build",
    )
    require(
        all(sha(Path(k)) == h for k, h in (build["headers"] | pins["probe"]).items()),
        "unmodified probes",
    )
    require(sha(Path("scripts/run_sys0.py")) == pins["interface"], "service")
    require(
        sha(Path("/usr/bin/c++")) == build["link"]["compiler"] == spec["trace_build"]["compiler"],
        "compiler",
    )
    require(
        sha(BENCH / "go2_x5.xml") == pins["model"]["xml"]
        and sha(BENCH / "scene.xml") == pins["scene"]
        and fingerprint(WS / SCENE) == pins["model"]["assets"]["scene"],
        "model",
    )
    require(sha(R6 / "provider.json") == repair["original"], "cache pin")
    require(all(sha(WS / k) == h for k, h in repair["cache"].items()), "regenerated cache")
    first = stable(read(R6 / "slots/W0-01/active.json"))
    static = {k: v for item in first.values() for k, v in item["libraries"].items()}
    require(all(sha(Path(k)) == v for k, v in static.items()), "current dependencies")
    binaries = {name: sha(Path(x["exe"])) for name, x in first.items()}
    require(
        binaries["fixed"] == build["native"] == SPEC["binary"]
        and binaries["go2_x5_ocs2_node"] == pins["trace"]["lib/go2_x5_ocs2/go2_x5_ocs2_node"]
        and binaries["mobile_manipulator_mpc_node"]
        == pins["inputs"]["install/lib/ocs2_mobile_manipulator_ros/mobile_manipulator_mpc_node"],
        "loaded executable",
    )
    return dict(
        installed=pins["inputs"],
        build_inputs=inputs,
        planner_interface=pins["interface"],
        trace=spec["trace_build"],
        fixed_build=build,
        config=pins["settings"],
        scene=pins["scene"],
        model=pins["model"]["xml"],
        probes=pins["probe"],
        static=first,
        dependencies=len(static),
        binary=binaries,
        cache_before=pins["cache"],
        cache_after=repair["cache"],
        normalized=repair["output"],
        limitation="Inode contents before overwrite cannot be reconstructed. The first cache group is separate.",
        groups={},
        runs={},
    )


def verify_load(folder, slot, info):
    sd = R6 / "slots" / slot
    m = read(folder / "manifest.json")
    loaded = read(folder / "loaded.json")
    active = read(sd / "libraries.json")
    require(
        stable(active) == info["static"]
        and m["inputs"] == info["installed"]
        and m["trace_build"] == info["trace"],
        "actual stack",
    )
    require(
        all(
            loaded[k]["sha"] == v and active[k]["pid"] == loaded[k]["pid"]
            for k, v in info["binary"].items()
        ),
        "processes",
    )
    require(loaded["libmujoco"] in active["fixed"]["libraries"].values(), "library")
    src = WS / ".cache/ocs2" if slot == "W0-01" else sd / "codegen"
    require(cache_check(active, folder, src) == info["normalized"], "generated code")
    pid = loaded["fixed"]["pid"]
    token = m["harness"]["provider"]
    role = read(sd / "intent.json")
    require(
        token == role["provider"]
        and m["harness"]["stage"] == slot
        and m["sys0"]["model"] == info["model"],
        "registration",
    )
    require(
        m["domain"] == 72
        and m["policy"] == "native DDP"
        and m["runner_mode"] == "batch"
        and m["timestep"] == 0.002,
        "operating context",
    )
    info["groups"].setdefault(token, []).append(slot)
    maps = {k: x["mapped_inodes"] for k, x in active.items() if "mapped_inodes" in x}
    info["runs"][slot] = dict(
        run=folder.name,
        loaded=loaded,
        source=sha(sd / "libraries.json"),
        generated={str(p.relative_to(src)): sha(p) for p in sorted(src.rglob("*.so"))},
        maps=maps,
        cache_dir=str(src.resolve()),
        git=m["git_commit"],
    )
    return pid, token


def position(folder, ev, model):
    m = read(folder / "metrics.json")["v1"]["B_hold"]
    ph = {v: t for t, k, v in ev if k == "phase"}
    h = hand(folder)
    native = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    require(
        len(native) == len(h)
        and np.array_equal(native[:, 1], h[:, 1])
        and np.array_equal(native[:, 7:], h[:, 16:41]),
        "mapping",
    )
    start = ph["B_hold"]
    stop = ph["R1_drift"]
    active = h[(native[:, 0] >= start) & (native[:, 0] < stop)]
    sample = active[-1]
    data = mj.MjData(model)
    data.qpos[:] = sample[16:43]
    mj.mj_fwdPosition(model, data)
    state = dict(
        base=pose(data.body("base_link")),
        tcp=pose(data.site("x5_ee")),
        mount=pose(data.body("x5_base_link")),
        imu=pose(data.site("imu")),
        arm=sample[35:41].tolist(),
    )
    residual = max(np.max(np.abs(np.subtract(m["final"][k], v))) for k, v in state.items())
    require(
        residual < 1e-8 and m["qualified"] and np.all(active[:, 10] == 15) and stop - start >= 4,
        "registered B end",
    )
    mount = data.body("x5_base_link")
    base = data.body("base_link")
    r = base.xmat.reshape(3, 3)
    extrinsic = r.T @ (mount.xpos - base.xpos)
    return dict(
        run=folder.name,
        start=start,
        stop=stop,
        duration_s=stop - start,
        n=len(active),
        wall=sample[0],
        sim=sample[1],
        gap_ms=1000 * np.max(np.diff(active[:, 1])),
        sensor_to_frame_us=(native[np.searchsorted(native[:, 0], stop) - 1, 0] - sample[0]) * 1e6,
        mount_in_base=extrinsic.tolist(),
        mount_R_base=(r.T @ mount.xmat.reshape(3, 3)).tolist(),
        final=state,
        residual=float(residual),
    )


def prefix(slot, folder, ev):
    bank = R6 / "decisions/20261222T124645.769925Z_a66b67c9"
    a, b = (read(bank / (slot + arm) / "observation.json") for arm in "AB")
    ra, rb = (read(bank / (slot + arm) / "receipts.json") for arm in "AB")
    cut = ra["source_event"]
    t, kind, _ = ev[cut - 1]
    first = [(i, w) for i, (w, k, _) in enumerate(ev[:cut], 1) if k == "ee" and w <= t - 0.35][-1]
    next_seq, available = next(
        (i, w) for i, (w, k, _) in enumerate(ev[cut:], cut + 1) if k == "ee" and w > t
    )
    require(
        kind == "precheck" and ra["opened"] == rb["opened"] == t and cut == rb["source_event"],
        "cut",
    )
    require(
        a["request"] == b["request"]
        and first[0] == ra["initial"] == rb["initial"]
        and not ra["reads"],
        "matching input",
    )
    require(
        a["result"]["evidence_refs"][0] == b["result"]["evidence_refs"][0], "identical evidence"
    )
    require(
        a["result"]["reason"] == "STALE_OBSERVATION"
        and all(not x["publishers"] and not x["steps"] and not x["live"] for x in (a, b)),
        "replay only",
    )
    readback = rb["reads"][0]
    require(
        len(rb["reads"]) == 1
        and next_seq == readback["seq"]
        and available == readback["delivered"] == b["result"]["decided"],
        "next visible sample",
    )
    require(
        b["result"]["rereads"] == 1
        and b["result"]["effect"] == "VERIFIED"
        and a["result"]["decided"] == t
        and available <= t + 0.5,
        "policy",
    )
    with (folder / "ros.jsonl").open("rb") as stream:
        import hashlib

        prefix_sha = hashlib.sha256(b"".join(stream.readline() for _ in range(cut))).hexdigest()
    return dict(
        slot=slot,
        run=folder.name,
        prefix_sha=prefix_sha,
        cut=cut,
        first=first[0],
        source=first[1],
        trigger=t,
        age_ms=1000 * (t - first[1]),
        next_seq=next_seq,
        available=available,
        wait_ms=1000 * (available - t),
        A=a["result"]["reason"],
        B=b["result"]["effect"],
        cost="trace time only",
    )


def compare_endpoints(reg):
    def projected(q):
        m = q["mount"]
        rot = np.empty(9)
        mj.mju_quat2Mat(rot, np.array([m[6], *m[3:6]]))
        p = np.array(q["tcp"][:3])
        t = np.array(m[:3])
        r = rot.reshape(3, 3)
        return t, r, r.T @ (p - t), p

    for (a, x), (b, y) in combinations(reg.items(), 2):
        f, g = x["final"], y["final"]
        p, r, u, w = projected(f)
        q, s, v, z = projected(g)
        vec = [1000 * (q - p), 1000 * (s - r) @ u, 1000 * s @ (v - u)]
        diff = 1000 * (z - w)
        residual = np.linalg.norm(sum(vec) - diff)
        require(residual < 1e-8, "world decomposition")
        gate = restarts([dict(run=t["run"], v1={"B_hold": t}) for t in (x, y)])[0]
        yield dict(
            first=a,
            second=b,
            run_a=x["run"],
            run_b=y["run"],
            gate=gate["status"],
            arm_rad=gate["arm_rad"],
            **{k + "_mm": d for k, d in gate["xyz_mm"].items()},
            **{k + "_deg": d for k, d in gate["angles_deg"].items()},
            tcp_delta_mm=diff.tolist(),
            translation_mm=vec[0].tolist(),
            rotation_mm=vec[1].tolist(),
            local_mm=vec[2].tolist(),
            local_norm_mm=np.linalg.norm(vec[2]),
            residual_mm=residual,
        )


def replay_index():
    require(sha(ARCHIVE / "index.json") == CFG["r6_index_sha256"], "index")
    index = read(ARCHIVE / "index.json")
    out = {}
    for name, x in index.items():
        path = BASE / "outputs/SYS0/review" / x["file"] / "frames.jsonl"
        require(
            x["file"] == name
            and sha(path) == x["frames"]
            and sha(ARCHIVE / (name + ".json")) == x["events"],
            "frames",
        )
        n = len(path.read_bytes().splitlines())
        out[name] = dict(replay_frames=n, replay_digest=x["frames"])
    return out


def audit():
    out = stage_dir("A0")
    sums, events = sealed()
    bank = replay_index()
    census = []
    registered = {}
    anti = []
    roles = [e for e in events if e["kind"] == "reserve"]
    done = [e for e in events if e["kind"] == "finish"]
    require(len({x["run"] for x in done}) == len(done) == len(roles) == 22, "starts")
    info = identity(R6 / "runs" / done[0]["run"])
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    occupied = set()
    metrics = {}
    trials = list(csv.DictReader((BASE / "reports/SYS0_R6_WBC/trials.csv").open()))
    for start, finish_row in zip(roles, done, strict=True):
        slot = start["slot"]
        require(finish_row["slot"] == slot and start["index"] < finish_row["index"], slot)
        name = finish_row["run"]
        folder = R6 / "runs" / name
        sd = R6 / "slots" / slot
        api = sd / "api"
        for file, h in read(folder / "hashes.json").items():
            require(sums["runs/" + name + "/" + file] == h, file)
        pid, token = verify_load(folder, slot, info)
        spec = read(folder / "manifest.json")
        require(
            spec["git_commit"] == finish_row["git_commit"] == start["git_commit"]
            and not spec["git_dirty"],
            "revision",
        )
        ev = lines(folder / "ros.jsonl")
        sim = next(v for _, k, v in ev if k == "child" and v["role"] == "sim")
        instance = str(pid) + "@" + str(sim["wall"])
        require(str(sim["pid"]) == pid and instance not in occupied, "one process per start")
        occupied.add(instance)
        confirmed = read(folder / "metrics.json")
        metrics[slot] = confirmed
        ref = next(row for row in trials if row["slot"] == slot)
        truth = evaluate(folder, api / "receipts.json")
        obs = read(api / "observation.json")
        require(obs["live"] and not obs["publishers"] and not obs["steps"], "observer")
        require(
            ref["run"] == name
            and ref["truth"] == truth["status"]
            and ref["status"] == finish_row["status"],
            name,
        )
        require(
            int(ref["success"]) == int(truth["status"] == "PASS")
            and int(ref["qualified_success"])
            == int(finish_row["status"] == "PASS" and truth["status"] == "PASS"),
            "endpoint",
        )
        pre = int((api / "path.json").exists())
        require(pre == slot.startswith("W0") and not any(k == "send" for _, k, _ in ev), "no W1")
        if pre:
            decision = read(api / "refusal.json")["result"]
            require(
                decision["dispatch"] == "NONE" and decision["reason"] == "REFERENCE_OUT_OF_BOUNDS",
                "refusal",
            )
        anti.append(prefix(slot, folder, ev))
        if slot.startswith(("F0", "R0")):
            registered[slot] = position(folder, ev, model)
        census.append(
            dict(
                campaign="c02",
                slot=slot,
                run=name,
                process=instance,
                source="R6_NATIVE",
                sha256=sha(folder / "hashes.json"),
                git=spec["git_commit"],
                provider=token,
                **bank.pop(name),
                preflight=pre,
                trajectories=0,
                hand_actions=sum(k == "hand_sent" for _, k, _ in ev),
                standing=confirmed["v1"]["B_hold"]["qualified"],
                information=truth["status"],
                initial_valid=truth["initial"]["valid"],
                initial_fresh=truth["initial"]["fresh"],
                decision=obs["result"]["reason"],
                native=confirmed["status"],
                status=finish_row["status"],
                intervention=len(confirmed["v1"]["interventions"]),
                exit_codes=confirmed["exits"],
                cleanup=(sd / "cleanup.json").exists(),
            )
        )

    require(len(trials) == 44 and set(bank) == set(SPEC["history"]), "R6 archive")
    for row in trials:
        if not row["run"]:
            census.append(
                dict(
                    campaign="c02",
                    slot=row["slot"],
                    source="NO_START",
                    status=row["status"],
                    decision=row["reason"],
                )
            )
    for name, proof in bank.items():
        folder = BENCH.parents[1] / "runs" / name
        require(
            all(sha(folder / f) == v for f, v in read(folder / "hashes.json").items()), "history"
        )
        census.append(
            dict(
                campaign="SYS0",
                source="OLDER_REPLAY",
                run=name,
                sha256=sha(folder / "hashes.json"),
                **proof,
            )
        )
    require(
        len(info["groups"]) == 2 and sorted(map(len, info["groups"].values())) == [1, 21],
        "identities",
    )
    f0 = {k: v for k, v in registered.items() if k.startswith("F0")}
    pairs = list(compare_endpoints(f0))
    old_pairs = list(csv.DictReader((BASE / "reports/SYS0_R6_WBC/components.csv").open()))
    for x, y in zip(pairs, old_pairs[:45], strict=True):
        require(
            x["first"] == y["first"]
            and x["second"] == y["second"]
            and x["gate"] == y["status"]
            and abs(x["tcp_mm"] - float(y["tcp_mm"])) < 1e-7,
            "old F",
        )
    arms = []
    for j in range(6):
        keys = [f"R0-{2 * j + i:02}" for i in [1, 2]]
        part = [read(R6 / "slots" / k / "intent.json")["role"] for k in keys if k in metrics]
        row = dict(pair=j + 1, starts=len(part), order="".join(v["arm"] for v in part))
        if len(part) == 2:
            require(
                all(v["pair"] == j + 1 for v in part) and set(row["order"]) == {"A", "B"}, "R0 pair"
            )
            x, y = [next(r for r in census if r["slot"] == k) for k in keys]
            g = restarts([metrics[k] for k in keys])[0]
            match = all(x[k] == y[k] for k in ("git", "provider")) and all(
                a["initial_valid"] and a["initial_fresh"] == (b["condition"] == "nominal")
                for a, b in zip((x, y), part, strict=True)
            )
            match = (
                match
                and metrics[keys[0]]["startup"] == metrics[keys[1]]["startup"]
                and part[0]["deadline"] == part[1]["deadline"]
            )
            row.update(
                condition=part[0]["condition"],
                F=g["status"],
                tcp_mm=g["xyz_mm"]["tcp"],
                eligible=match and x["native"] == y["native"] == "PASS" and g["status"] == "PASS",
            )
            for role, rec in zip(part, (x, y), strict=True):
                row[role["arm"] + "_info"] = rec["information"]
                row[role["arm"] + "_episode"] = rec["status"]
        arms.append(row)
    require([a["pair"] for a in arms if a.get("eligible")] == [1, 3], "pairs")
    report = dict(
        sealed_files=len(sums),
        ledger_events=len(events),
        slots=len(trials),
        starts=len(occupied),
        replay=len(census) - 22,
        frames=sum(r.get("replay_frames", 0) for r in census),
        counts=Counter(e["slot"][:2] for e in roles),
        F=Counter(p["gate"] for p in pairs),
        hands=sum(r.get("hand_actions", 0) for r in census),
        prefix_wait_ms=[min(v["wait_ms"] for v in anti), max(v["wait_ms"] for v in anti)],
    )
    write(out / "summary.json", report)
    write(out / "identity.json", info)
    write(out / "registration.json", registered)
    rows(out / "reconciliation.csv", census)
    rows(out / "paired_history.csv", arms)
    rows(out / "decisions.csv", anti)
    rows(out / "endpoint_vectors.csv", pairs)
    rows(out / "budget.csv", slots())
    print(report)
    finish("A0", out, "RECONCILED", "R6 only. Two historical replays excluded. No inherited slots.")


if __name__ == "__main__":
    audit()
