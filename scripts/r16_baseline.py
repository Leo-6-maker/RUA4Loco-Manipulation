"""Read-only audit of frozen R15 groups and chronological callback coverage."""

import csv
import json
from pathlib import Path

from r7_common import WS, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r13_registry import BIN
from r14_score import runpath, startup

from rua.evaluation.r2 import table

ROOT = Path("outputs/SYS0-R16/c01")
OLD = Path("../rua-sys0-r15/outputs/SYS0-R15")
C03 = Path("../rua-sys0-r14/outputs/SYS0-R14.2/c03")
BASE = "3b0422786fbcabd0e41fc9af3cedd64fcd91db55"
PLAN = "75fb48e4e93b2c080e553e748310387d2a777018"
SEALS = [
    "e7ccc2b371666bcfa3967447c4144df4da3962c21582e8ced96a36ca3c92303e",
    "df6c50249b570f522ca76992b1d751f9aed1e1b566df60abdcddb3eae80e4ab4",
]
CHANNELS = ("ac", "bc", "arm", "odom", "ee", "obs", "policy")


def records(file):
    with file.open() as f:
        return list(csv.DictReader(f))


def context(run, slot, events, history):
    calls = lines(run / "receiver.jsonl")
    intent = lines(run / "caller.jsonl")
    upper = lines(run / "refresh.jsonl")
    entry = next(e["mono_ns"] / 1e9 for e in calls if e.get("method") == "exercise")
    cause = next((t for t, k, v in events if k == "abort_cause"), None)
    center = cause or entry
    start = center - 0.25
    end = center + 0.25

    def put(t, kind, event, detail, source="UNKNOWN", seq="UNKNOWN", sim="UNKNOWN"):
        history.append(
            dict(
                slot=slot,
                run=run.name,
                mono_s=t,
                relative_ms=1000 * (t - center),
                layer=kind,
                event=event,
                source_stamp=source,
                source_seq=seq,
                sim_s=sim,
                value=json.dumps(detail, ensure_ascii=False, separators=(",", ":")),
            )
        )

    for t, k, v in events:
        if start <= t <= end or k in (
            "mode",
            "phase",
            "abort_cause",
            "key",
            "exit",
            "precheck",
            "error",
        ):
            put(t, "probe.log_event", k, v)
    for channel, seq in [("caller", intent), ("receiver", calls), ("business", upper)]:
        for e in seq:
            obs = e.get("observation", {})
            put(
                e.get("mono", e.get("mono_ns", 0) / 1e9),
                channel,
                e.get("kind", e.get("event")),
                e,
                obs.get("source", "UNKNOWN"),
                obs.get("sequence", "UNKNOWN"),
                obs.get("simulation", "UNKNOWN"),
            )
    sim = table(run, "sim2")
    span = sim[(sim[:, 1] >= start) & (sim[:, 1] <= end)]
    for row in span:
        kind = int(row[3])
        if kind in (3, 5, 8, 9):
            put(
                row[1],
                "sim2",
                {3: "cycle", 5: "mode", 8: "arm_rx", 9: "arm_use"}[kind],
                row[4:7].tolist(),
                seq=int(row[4]) if kind == 8 else int(row[5]) if kind == 9 else "UNKNOWN",
                sim=row[6] if kind == 3 else "UNKNOWN",
            )
    gaps = []
    for k in CHANNELS:
        times = [t for t, tag, v in events if tag == k]
        before = max(t for t in times if t < entry)
        after = min(t for t in times if t >= entry)
        a = sim[(sim[:, 1] > before) & (sim[:, 1] < after)]
        gaps.append(
            dict(
                slot=slot,
                key=k,
                last_log=before,
                next_log=after,
                gap_ms=(after - before) * 1000,
                pre_scope_ms=min(0.25, center - times[0]) * 1000,
                post_scope_ms=min(0.25, times[-1] - center) * 1000,
                next_after_macro_ms=(after - entry) * 1000,
                arm_rx=int(sum(a[:, 3] == 8)),
                arm_use=int(sum((a[:, 3] == 9) & (a[:, 4] == 1))),
                max_checked_age_ms=max(v["age"][k] for t, tag, v in events if tag == "precheck")
                * 1000,
                source="UNKNOWN",
                middleware_take="UNKNOWN",
                callback_end="UNKNOWN",
            )
        )
    return gaps, dict(
        entry=entry,
        abort_log=cause,
        first_intent=intent[0]["mono_ns"] * 1e-9,
        context_center=center,
        observation_cutoff=upper[1]["boundary"],
        latest_source=upper[1]["observation"]["source"],
        latest_visible_by=upper[1]["boundary"],
        read=upper[2],
        sim_end=sim[-1, 1],
        probe_end=events[-1][0],
    )


def audit():
    require(git("-C", str(OLD.parents[1]), "rev-parse", "HEAD") == BASE, "R15")
    files = {}
    for category in ["plans", "research", "protocols"]:
        for rel in git("ls-tree", "-r", "--name-only", PLAN, "docs/" + category).splitlines():
            if "/SYS0_R16_" not in rel:
                continue
            path = ROOT / "plan" / Path(rel).name
            require(
                git("hash-object", str(path)) == git("rev-parse", PLAN + ":" + rel), "plan changed"
            )
            files[rel] = sha(path)
    require(len(files) == 5, "five documents")
    bench = read(OLD / "g01/manifest.json")
    require(sha(BIN) == bench["binary"], "runtime")
    data = []
    gaps = []
    timeline = []
    paths = {}
    for i, g in enumerate(["g01", "g02"]):
        root = OLD / g
        require(sha(root / "seal.json") == SEALS[i], "group")
        for trial in records(root / "trials.csv"):
            if trial["attempts"] == "0":
                continue
            key = trial["slot"]
            p = runpath(root / key)
            events = lines(p / "ros.jsonl")
            m = read(p / "manifest.json")
            identity = read(p / "loaded.json")
            require(
                identity["fixed"]["sha"] == bench["binary"]
                and m["runner_mode"] == "batch"
                and all(sha(WS / n) == h for n, h in m["protocol"]["planner"].items()),
                "loaded",
            )
            epoch = lines(p / "startup.jsonl")[0]["source"]
            require(epoch.startswith(m["r13"]["run_id"] + ":"), "epoch")
            modes = [(t, v) for t, k, v in events if k == "mode"]
            init = startup(p, events)
            data.append(
                dict(
                    group=g,
                    slot=key,
                    run=p.name,
                    epoch=epoch,
                    verdict=trial["status"],
                    startup=init,
                    modes=modes,
                    identity=identity,
                    probe=read(p / "exit.json"),
                    exit=read(root / "results" / key / "exit.json"),
                    score=trial["primary_endpoint"],
                    modes_ok=[v for t, v in modes] == ["DAMPING", "HOME", "WBC", "HOLD"],
                )
            )
            if key in {"P2-B", "P3-B"}:
                r, paths[key] = context(p, key, events, timeline)
                gaps += r
    require([x["slot"] for x in data if not x["modes_ok"]] == ["P2-A"], "modes")
    p2a = next(r for r in records(OLD / "g01/startup_modes.csv") if r["slot"] == "P2-A")
    rows(ROOT / "feedback_timeline.csv", sorted(timeline, key=lambda r: (r["slot"], r["mono_s"])))
    rows(ROOT / "feedback_coverage.csv", gaps)
    state = ownership()
    print("baseline", len(data), len(timeline), state)
    write(
        ROOT / "baseline.json",
        dict(
            plan=PLAN,
            files=files,
            base=BASE,
            seals=SEALS,
            groups=data,
            P2A=p2a,
            paths=paths,
            ownership=state,
            binary=str(BIN),
            startup=bench["startup"],
            live_contract=m["protocol"],
            limits=m["config"],
            domain=m["domain"],
            backend=m["mujoco"],
            frame="world",
            step=m["timestep"],
            clock="monotonic (separate boots), d.time and MPC time separate",
            missing=[
                "source seq/time ac/bc",
                "publish,take and callback boundaries",
                "I/O breakdown",
                "executor backlog and scheduling",
            ],
            qualification="R15 closed. R16 shared supervision not qualified",
        ),
    )


if __name__ == "__main__":
    audit()
