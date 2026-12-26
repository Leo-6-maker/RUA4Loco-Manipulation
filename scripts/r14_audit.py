"""Reproduce the instrumented translation-unit hash in memory and inspect two sealed starts."""

import hashlib
import sys
from pathlib import Path

import numpy as np
from build_sys0 import adapt
from r7_common import R6, WS, lines, read, require, rows, sha, write
from r13_registry import BIN
from r14_ready import Startup, message
from review_sys0 import hand

from rua.evaluation.r2 import table

BASE = "fd5b89550ecb25e8bf6cae6ada0a6f015bbc0b90"
BRANCH = "research/sys0-r14-ready-handoff"
OLD = Path("../rua-sys0-r13").resolve()
ARCHIVE = OLD / "outputs/SYS0-R13/r02"
PREVIOUS = ARCHIVE.parent / "r01"
OUT = Path("outputs/SYS0-R14/c01")
PIN = "e83e458c448cfdef911aea60889dbde79b02f450d65546fd4f2d46ad969fc418"
PLAN = "80258d709353ad3b4025c7a7b34e603a93c443557515de0c3c559379d540e08f"
PROBE = "c70e197d2ad47d7293f52377daf1d3d8091d98996af28aa8209d0deaf42c616a"


def build_identity():
    info = read(R6 / "provider.json")["build"]
    receipt = read(BIN.parent / "build.json")
    script = Path.home() / ".cache/rua-e003-r3/build_local.py"
    require(
        receipt == info["link"] and sha(script) == receipt["probe"] and sha(BIN) == info["native"],
        "build",
    )
    require(all(sha(WS / k) == v for k, v in receipt["inputs"].items()), "unit inputs")
    require(sha(Path("scripts/native/mailbox.hpp")) == receipt["header"], "mailbox")
    # Pinned local source generation only, no file creation, compiler or installation.
    text = script.read_text().split("    obj=out/")[0]
    require(
        text.count("out.mkdir(exist_ok=False)") == 1 and "subprocess.run" not in text,
        "audit boundary",
    )
    text = text.replace("out.mkdir(exist_ok=False)", "").replace("('fixed','legacy')", "('fixed',)")
    env = {"__file__": str(script)}
    exec(compile(text, str(script), "exec"), env)
    result = hashlib.sha256(adapt(env["text"]).encode()).hexdigest()
    require(result == receipt["units"]["fixed"], "unit")
    src = WS / "src/ctrl/rl_sar/src/rl_sar"
    paths = [
        src / p
        for p in (
            "library/core/fsm/fsm.hpp",
            "library/core/logger/logger.hpp",
            "library/core/rl_sdk/rl_sdk.cpp",
            "library/core/rl_sdk/rl_sdk.hpp",
            "fsm_robot/fsm_go2_x5.hpp",
            "src/rl_sim_mujoco.cpp",
        )
    ]
    paths.append(WS / "src/ctrl/rl_sar/policy/go2_x5/base.yaml")
    return dict(
        translation_unit=result,
        exe=sha(BIN),
        generator=sha(script),
        local_sources={str(p.relative_to(WS)): sha(p) for p in paths},
        headers_unpinned_at_old_build=["logger.hpp", "fsm.hpp"],
    )


def review(folder):
    for k, h in read(folder / "hashes.json").items():
        require(sha(folder / k) == h, k)
    require(read(folder / "loaded.json")["fixed"]["sha"] == sha(BIN), "loaded")
    a = table(folder, "sim2")
    h = hand(folder)
    events = lines(folder / "ros.jsonl")
    t0, t1 = [t for t, k, v in events if k == "key" and v in ("0", "1")]
    read0, read1 = a[(a[:, 3] == 3) & (a[:, 4] > 0)][:2]
    seq = a[a[:, 3] == 3]
    c0, c1 = map(int, [read0[86], read1[86]])
    require(
        len(seq) == len(h) and (seq[:, 86] == np.arange(1, len(h) + 1)).all(), "control coverage"
    )
    require(
        not np.isin(a[:, 3], [15, 16]).any() and list(seq[seq[:, 4] > 0, 4][:2]) == [27, 28], "keys"
    )
    require(all(list(a[a[:, 3] == k, 5][:2]) == [1, 2] for k in (1, 2, 14)), "tickets")
    one = a[(a[:, 86] == c1) & (a[:, 3] == 7)]
    require(len(one) == 1 and one[0, 4] == 0 and sum(seq[:, 4] == 28) == 1, "clear")
    raw = (folder / "sim.log").read_bytes()
    m = [name for row in raw.split(b"\n") if (name := message(row))]
    require(m[:5] == ["PASSIVE", "TO_GETUP", "GETUP", "PRE_DONE", "DONE"], "actual events")
    head = raw.index(b"\r")
    g = Startup(folder.name)
    g.feed(
        g.generation, 0, raw[: raw.index(b"\x1b[0;34m[NOTE]", raw.index(b"Set initial state"))], t0
    )
    g.arm(t0, 15)
    redraws = [i for i, v in enumerate(raw) if v == 13]
    require(raw[head:].startswith(b"\r\x1b[K") and len(redraws) >= 602, "redraws")
    audit = []
    # Historical stdout is untimed. Associate redraws using the two audited loops, only offline.
    for c, num in [(234, 202), (616, 584), (633, 601), (634, 602)]:
        end = redraws[num] if num != 602 else raw.index(b"\n", redraws[601]) + 1
        g.feed(g.generation, g.offset, raw[g.offset : end], seq[c - 1, 1])
        audit.append(
            dict(
                run=folder.name,
                cycle=c,
                sim_s=h[c - 1, 1],
                grade="DERIVED_REDRAW_ALIGNMENT",
                state=g.state,
                formal_completion=g.done is not None,
                actual_replay_sends=0,
                decision="WAIT" if g.done is None else "EVENT_ONLY",
            )
        )
    require([x["formal_completion"] for x in audit] == [False, False, False, True], "prefix")
    observed = seq[seq[:, 7] == 1]
    summary = dict(
        run=folder.name,
        publisher=next(v["name"] for t, k, v in events if k == "publisher"),
        key0=c0,
        key1=c1,
        publish=t1,
        callback=a[a[:, 3] == 1, 1][1],
        accepted=a[a[:, 3] == 2, 1][1],
        taken=a[a[:, 3] == 14, 1][1],
        read=read1[1],
        clear=one[0, 4],
        reads=int(sum(seq[:, 4] == 28)),
        evaluated="DERIVED_NORMAL",
        rl_cycle=int(observed[0, 86]) if len(observed) else "NONE",
        rl_active="RL" in m,
        new_replay_sends=0,
    )
    gaps = []
    for i in np.flatnonzero(np.diff(h[:, 0]) > 0.1):
        gaps.append(
            dict(
                run=folder.name,
                start=int(i + 1),
                end=int(i + 2),
                hand_ms=1000 * (h[i + 1, 0] - h[i, 0]),
                control_read_ms=1000 * (seq[i + 1, 1] - seq[i, 1]),
                sim_s=h[i, 1],
                end_sim_s=h[i + 1, 1],
                sim_steps=round((h[i + 1, 1] - h[i, 1]) / 0.002),
                cycle_delta=seq[i + 1, 86] - seq[i, 86],
                max_q_delta=float(np.max(abs(h[i + 1, 16:43] - h[i, 16:43]))),
                root="UNKNOWN",
            )
        )
    return summary, audit, gaps


def main(plan, probe):
    require(sha(plan) == PLAN and sha(probe) == PROBE, "attachments")
    data = [
        review(p)
        for p in [next(ARCHIVE.glob("X1/runs/*7bf8a6e5")), next(R6.glob("runs/*83e643a0"))]
    ]
    target = OUT / "audit"
    ident = build_identity()
    write(target / "identity.json", dict(plan=PLAN, probe=PROBE, base=BASE, **ident))
    for i, name in enumerate(("inputs", "prefix", "gaps")):
        rows(
            target / (name + ".csv"),
            [r for group in data for r in ([group[i]] if i == 0 else group[i])],
        )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
