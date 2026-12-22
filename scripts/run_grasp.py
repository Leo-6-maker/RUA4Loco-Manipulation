"""R4 single-flight batch. No endpoint for simultaneous base or motion commands."""

import argparse
import os
import shutil
import traceback
from functools import partial
from pathlib import Path

import home_score
import run_home as rh
from check_e005 import need, read, sha
from grasp_screen import CFG, ROOT, TASK, modified

from rua.evaluation.record import revision, run_dir, write_json

R2 = Path("../rua-sys0-r2/outputs/SYS0-R2")
SLOT = ROOT / "pilot"
SELECT = ROOT / "select/20261222T060154.398884Z_59161d3f"
REL = Path("share/go2_x5_ocs2/config/task_floating.info")
BASE = rh.CACHE / rh.BUILD


def controls():
    for p, suffix in zip(sorted(R2.glob("slots/*confirm_A")), CFG["confirm"], strict=True):
        doc = read(p / "record.json")
        need(doc["run"].endswith(suffix) and read(p / "passed.json")["qualified"], "control")
        folder = R2 / "runs" / doc["run"]
        need(sha(folder / "hashes.json") == doc["frozen"], "control seal")
        yield p, folder


def verify():
    need(sha(ROOT / "plan.md") == CFG["plan_sha256"], "scope")
    rh.ROOT = R2
    rh.FIX = R2 / "fixture" / rh.FIX.name
    spec = rh.verify()
    for _, folder in controls():
        prev = read(folder / "manifest.json")
        for name in (
            "inputs",
            "trace_build",
            "sys0",
            "domain",
            "pair",
            "seed",
            "config",
            "r3",
            "build_id",
        ):
            need(spec[name] == prev[name], name)
        for k, h in prev["code"].items():
            if k.startswith("scripts/native/"):
                need(sha(Path(k)) == h, k)
        need(prev["home"]["arm"] == "A" and prev["condition"] == "H0", "control")
    choice = read(SELECT / "choice.json")
    need(
        choice["factor"] == 2
        and sha(SELECT / "screen.csv")
        == choice["evidence"]
        == "f9ec5baea39883b832ee06782255d8774b0d898b379539970916243e8a8b4e56",
        "evidence",
    )
    task = ROOT / "cold" / choice["cold"] / "stable_2/task.info"
    need(
        sha(TASK) == sha(BASE / REL) == CFG["task_sha"]
        and sha(task) == choice["config"]
        and task.read_bytes() == modified(TASK.read_text(), 2).encode(),
        "one change",
    )
    spec["experiment_id"] = "SYS0-R4"
    spec["r4"] = dict(
        settings=CFG,
        selection=choice,
        overlay_task=str(REL),
        original=sha(TASK),
        stage="stationary",
        pilot=True,
    )
    return spec, task


def post(folder):
    log = (folder / "wbc.log").read_text()
    need(
        log.count(str((SLOT / "overlay" / REL).resolve())) >= 2
        and str((SLOT / "codegen").resolve()) in log,
        "launch paths",
    )
    loaded = read(folder / "loaded.json")
    for _, prior in controls():
        for k, v in read(prior / "loaded.json").items():
            need(loaded[k] == v if isinstance(v, str) else loaded[k]["sha"] == v["sha"], k)
    out = run_dir(ROOT, "review")
    report = rh.review(folder, out)
    doc = dict(run=folder.name, review=out.name, frozen=sha(folder / "hashes.json"))
    write_json(SLOT / "record.json", doc)
    need(report["unloaded_pass"], "unloaded")
    home_score.ROOT = ROOT
    q = home_score.score(doc, SLOT, "A")
    need(q["cycles"] > 0, "exposure")
    print(q["cycles"], q["drop"], q["rms"])


def pilot(execute=False):
    with rh.own(rh.WS, rh.r3.r2.OUT):
        spec, task = verify()
        need(not SLOT.exists() and not list((ROOT / "runs").glob("*")), "slot already used")
        print(spec["git_commit"], spec["r4"]["selection"], flush=True)
        if not execute:
            return
        SLOT.mkdir()
        write_json(
            SLOT / "registered.json",
            dict(**revision(), **spec["r4"], mode="batch", condition="H0", count=1),
        )
        spec["home"].update(
            arm="A", stage="preflight", slot=1, seal=sha(SLOT / "registered.json"), pair=1
        )
        overlay = (SLOT / "overlay").resolve()
        overlay.mkdir()
        for d in ("lib", "share"):
            shutil.copytree(BASE / d, overlay / d, symlinks=False)
        shutil.copy2(BASE / "fixed", overlay / "fixed")
        path = overlay / REL
        need(
            path.resolve() == path and sha(path) == sha(TASK) and not path.samefile(BASE / REL),
            "copy",
        )
        path.write_bytes(task.read_bytes())
        need(sha(path) == sha(task) and sha(overlay / "fixed") == spec["sys0"]["binary"], "overlay")
        os.environ["RUA_HOME_TEST"] = "A"
        try:
            result = rh.r3.r2.run(
                rh.WS,
                spec,
                overlay / "fixed",
                "H0",
                "preflight",
                1,
                "batch",
                group="A",
                executor=partial(
                    rh.execute, overlay=overlay, private_cache=(SLOT / "codegen").resolve()
                ),
                count=1,
            )
            write_json(SLOT / "run.json", dict(run=result["run"], status=result["status"]))
            print(result["run"], result["status"], flush=True)
            need(result["status"] == "PASS" and sha(path) == sha(task), "acquisition")
            post(ROOT / "runs" / result["run"])
        except Exception:
            (SLOT / "failure.txt").write_text(traceback.format_exc())
            raise
        finally:
            os.environ.pop("RUA_HOME_TEST", None)
            verify()
            write_json(SLOT / "exit.json", dict(clean=True))


STAGES = {
    "F": "Exploratory 2x failed motion admission. A pairs 1/3.",
    "C": "Continuous path beyond 10 mm. F and angular limits missing.",
    "E": "No C. Reverse path and B safety excursion unresolved.",
    "D": "Pilot closed. Detached test cannot qualify native fingers.",
    "reach": "A-F incomplete. No certified angular limits or route budget.",
    "pick": "No native feedback confirmations or loaded stop.",
    "place": "No supported lift and controlled return.",
}


def status(stage):
    if stage == "pilot":
        if SLOT.exists() or list((ROOT / "runs").glob("*")):
            return "CLOSED", "pilot slot consumed"
        return "CHECK", "one offline-selected H0 under exclusive simulation lock"
    return "BLOCKED", STAGES[stage]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["all", "pilot", *STAGES], default="all", nargs="?")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    if args.stage == "all" and args.execute:
        parser.error("No automatic chaining")
    for stage in ["pilot", *STAGES] if args.stage == "all" else [args.stage]:
        state, reason = status(stage)
        print(stage, state, reason)
        if args.execute:
            if state != "CHECK" or stage != "pilot":
                raise SystemExit(2)
            pilot(True)


if __name__ == "__main__":
    main()
