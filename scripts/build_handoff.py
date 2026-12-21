"""Relink verified objects in a new cache. Append passive measurements only."""

import shlex
import subprocess
import sys
import traceback
from pathlib import Path

from build_sys0 import CACHE, WS, r3
from check_e005 import need, read, sha
from handoff_data import BASE, CFG, ROOT

from rua.evaluation.record import revision, run_dir, write_json

TOOLS = Path("scripts/native").resolve()
sys.path.insert(0, str(TOOLS))
import build_r2 as r2  # noqa: E402

WBC = "lib/go2_x5_ocs2/go2_x5_ocs2_node"
OVERLAY = Path.home() / ".cache/rua-sys0-r1"


def compile_file(cwd, meta, source, out, includes):
    flags = []
    for line in (meta / "flags.make").read_text().splitlines():
        if line.startswith(("CXX_FLAGS =", "CXX_DEFINES =", "CXX_INCLUDES =")):
            flags.extend(shlex.split(line.split("=", 1)[1]))
    subprocess.run(
        [
            "/usr/bin/c++",
            *flags,
            "-I",
            str(TOOLS),
            "-I",
            str(includes),
            "-x",
            "c++",
            "-c",
            "-",
            "-o",
            out,
        ],
        input=source,
        text=True,
        cwd=cwd,
        check=True,
    )


def link(cwd, cmd, dest):
    args = cmd.copy()
    args[args.index("-o") + 1] = str(dest)
    dest.parent.mkdir(exist_ok=True, parents=True)
    subprocess.run(args, cwd=cwd, check=True)


def build(out):
    # Offline compilation consumes the sealed historical manifest. Live ownership
    # and all current input hashes are checked again before launching anything.
    item = read(Path("reports/SYS0/summary.json"))[0]
    run = BASE / "runs" / item["run"]
    need(sha(run / "hashes.json") == item["frozen"], "ledger")
    need(sha(run / "manifest.json") == read(run / "hashes.json")["manifest.json"], "original")
    prior = read(run / "manifest.json")
    for k, h in prior["trace_build"]["inputs"].items():
        need(sha(WS / k) == h, k)
    target = OVERLAY / out.name
    target.mkdir(parents=True)
    baseline = read(BASE / "build" / CFG["build"] / "build.json")
    old = CACHE / CFG["build"]
    proof = {}
    for path, (work, name, h, tag) in r2.PINS.items():
        if tag not in ("bridge", "sim2"):
            continue
        source = WS / path
        need(sha(source) == h, path)
        cwd = WS / "build" / work
        meta = cwd / "CMakeFiles" / (name + ".dir")
        cmd = shlex.split((meta / "link.txt").read_text())
        pos = cmd.index(f"CMakeFiles/{name}.dir/src/{source.name}.o")
        if tag == "sim2":
            cmd[pos] = str(old / "fixed.o")
            link(cwd, cmd, target / "same_sim")
            need(
                sha(target / "same_sim") == baseline["native"] == sha(old / "fixed"),
                "simulator relink",
            )
            obj = target / "step.o"
            compile_file(cwd, meta, (TOOLS / "handoff_step.cpp").read_text(), obj, source.parent)
            link(cwd, cmd + ["-Wl,--wrap=mj_step", str(obj)], target / "fixed")
        else:
            base = r3.r2.CACHE
            cmd[pos] = str(base / "bridge.o")
            cmd[1:1] = [str(base / "rx.o"), str(base / "update.o")]
            link(cwd, cmd, target / "same_wbc")
            need(sha(target / "same_wbc") == prior["trace_build"]["products"][WBC], "WBC relink")
            text = r2.instrument(source.read_text(), "bridge")
            text = r2.single(
                text,
                "row.p[84]=arm_clamp_count_;",
                after="captureSelected(mrt_,observation.time,eval_time,row.n+1);",
            )
            obj = target / "bridge.o"
            compile_file(cwd, meta, '#include "handoff_policy.hpp"\n' + text, obj, source.parent)
            cmd[cmd.index(str(base / "bridge.o"))] = str(obj)
            link(cwd, cmd, target / WBC)
    for f in ("share/ament_index/resource_index/packages/go2_x5_ocs2", "share/go2_x5_ocs2"):
        dst = target / f
        dst.parent.mkdir(exist_ok=True, parents=True)
        dst.symlink_to(WS / "install" / f)
    proof["products"] = {p: sha(target / p) for p in ("same_sim", "same_wbc", "fixed", WBC)}
    proof["code"] = {
        str(p): sha(p) for p in [Path(__file__), *Path("scripts/native").glob("handoff_*")]
    }
    write_json(out / "proof.json", proof)
    print(proof["products"])


if __name__ == "__main__":
    out = run_dir(ROOT, "build")
    print(out, flush=True)
    write_json(out / "registration.json", revision())
    try:
        build(out)
    except Exception:
        (out / "failure.txt").write_text(traceback.format_exc())
        raise
