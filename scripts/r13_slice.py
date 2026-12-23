"""Build the local sync/catchup block only, with a passive plant and no controller."""

import subprocess
from pathlib import Path

from r7_common import lines, read, require, sha, write
from r13_registry import ROOT, WS, reserve

TREE = WS / "src/ctrl/rl_sar"
UTIL = TREE / "src/rl_sar/library/thirdparty/mujoco_simulate"
MODEL = TREE / "library/mujoco"
PROBE = Path(__file__).parent / "runtime13/clock.cpp"
HEADER = UTIL / "mujoco_utils.hpp"
EXPECTED = "bf8b2252d234ab674172ee52f440d2237456c5fd22f6e80fdcb76802236267c4"


def slice_source():
    require(sha(HEADER) == EXPECTED, "unreviewed physics loop")
    raw = HEADER.read_text().splitlines(True)
    sample = "".join(raw[335:431])
    sample = sample[: sample.index("    }  // release")] + "    }\n"
    require(
        sample.count("mj_step(m, d);") == 2 and sample.count("if (sim.run)") == 1,
        "single and catchup",
    )
    sample = sample.replace("if (sim.run)", "if (!quota.available()) return;\n        if (sim.run)")
    sample = sample.replace("while (Seconds(", "while (quota.available() && Seconds(")
    sample = sample.replace("mj_step(m, d);", "quota.integrate(m,d,false);", 1)
    sample = sample.replace("mj_step(m, d);", "quota.integrate(m,d,true);", 1)
    return (
        "".join(raw[:14] + raw[51:53] + raw[201:211])
        + """
void cycle(PassiveView& sim, mjModel* m, mjData* d, Quota& quota, bool single) {
    auto syncCPU = single ? Clock::time_point{} : Clock::now()-std::chrono::milliseconds(70);
    mjtNum syncSim = d->time;
"""
        + sample
        + "}\n"
    )


def main():
    folder = reserve(
        "B1-slice",
        "passive local scheduling block",
        [
            "Compile the two integration sites from the pinned local MuJoCo simulation thread",
            "Distinguish a Python-only quota from real C++ single and lag branches, test at closed quota",
            "A mismatch stops the port. A match only enables scheduling review, never actuators.",
        ],
    )
    lib = MODEL / "lib/libmujoco.so.3.2.7"
    loaded = read(ROOT / "B1/loaded.json")
    require(sha(lib) == loaded["lib"], "library")
    (folder / "slice.inc").write_text(slice_source())
    (folder / "plant.xml").write_text(loaded["plant"])
    exe = folder / "slice"
    cmd = [
        "c++",
        "-std=c++17",
        "-O2",
        "-I",
        str(folder),
        "-I",
        str(UTIL),
        "-I",
        str(MODEL / "include"),
        str(PROBE),
        str(lib),
        "-Wl,-rpath," + str(lib.parent.resolve()),
        "-o",
        str(exe),
    ]
    write(
        folder / "build.json",
        dict(
            cmd=cmd,
            src=sha(PROBE),
            view=sha(HEADER),
            patched=sha(folder / "slice.inc"),
            lib=sha(lib),
        ),
    )
    with (folder / "compile.log").open("x") as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=30)
    with (folder / "observed.txt").open("x") as log:
        subprocess.run(
            [exe, folder / "plant.xml"], stdout=log, stderr=subprocess.STDOUT, check=True, timeout=5
        )
    rows = []
    expected = [
        x
        for x in lines(ROOT / "clock_trace.jsonl")
        if x["event"] == "readback" and x["step"] <= 278
    ]
    for row, ref in zip((folder / "observed.txt").read_text().splitlines(), expected, strict=True):
        step, t, q, v, s, c = row.split()
        require(
            int(step) == ref["step"]
            and [float(t), float(q), float(v)] == [ref["sim_s"], *ref["qpos"], *ref["qvel"]],
            "state divergence",
        )
        rows.append(
            dict(step=int(step), single=int(s), catchup=int(c), pause_probes=64, passive=True)
        )
    write(folder / "result.json", dict(frames=rows, binary=sha(exe), controller=False))
    print(rows)


if __name__ == "__main__":
    main()
