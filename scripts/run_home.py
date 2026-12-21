"""One scheduled unloaded process at a time. Stop the cohort on any failed slot."""

import os
import shutil
import sys
import traceback
from functools import partial
from pathlib import Path

from build_home import CACHE
from check_e005 import need, read, sha
from check_finger_fixture import asset_hashes
from handoff_data import BENCH, CFG
from home_history import R1, ROOT
from home_score import score
from run_handoff import WBC, WS, clear, execute, own, r3, review

from rua.evaluation.record import revision, run_dir, write_json

BUILD = "20261221T134204.645815Z_e1bd9747"
PIN = Path("configs/experiments/SYS0_R2.json")
SPEC = read(PIN)
FIX = ROOT / "fixture/20261221T134321.464888Z_f6cce5f1"
OUT = ROOT / "slots"


def verify():
    need(__debug__ and not sys.flags.optimize, "assertions required")
    need(sha(ROOT / "plan.md") == SPEC["plan_sha"], "plan")
    need(shutil.disk_usage(".").free > 5 * 1024**3, "space")
    spec = clear()
    proof = read(ROOT / "build" / BUILD / "proof.json")
    need(
        read(FIX / "verified.json")["passed"]
        and sha(FIX / "check") == read(FIX / "verified.json")["test"],
        "fixture",
    )
    for file, h in proof["code"].items():
        need(sha(Path(file)) == h, file)
    for k, h in proof["products"].items():
        need(sha(CACHE / BUILD / k) == h, k)
    bench = read(BENCH / "result.json")
    need(
        sha(BENCH / "scene.xml") == sha(WS / r3.SCENE)
        and sha(BENCH / "go2_x5.xml") == bench["model"]["xml"]
        and asset_hashes() == bench["model"]["assets"],
        "assets",
    )
    need(len(bench["tests"]) == 9 and all(q["passed"] for q in bench["tests"]), "bench")
    old = read(next(R1.glob("runs/*/manifest.json")))
    for k in ("inputs", "config", "seed", "pair", "r3", "domain"):
        need(spec[k] == old[k], k)
    p = Path("outputs/SYS0/bench") / CFG["bench"]
    p.parent.mkdir(exist_ok=True, parents=True)
    if not p.exists():
        p.symlink_to(BENCH.resolve(), target_is_directory=True)
    need(p.resolve() == BENCH.resolve(), "bench")
    spec["experiment_id"] = "SYS0-R2"
    spec["trace_build"]["products"][WBC] = proof["products"][WBC]
    need(spec["trace_build"] == old["trace_build"], "bridge")
    spec["build_id"] = proof["products"]["fixed"][:12]
    spec["sys0"] = dict(old["sys0"], build=BUILD, binary=proof["products"]["fixed"], stage="stand")
    spec["home"] = dict(
        build=proof, plan=SPEC, fixture=sha(FIX / "verified.json"), settings=sha(PIN)
    )
    return spec


def run(stage):
    need(stage in ("preflight", "confirm"), "stage")
    OUT.mkdir(exist_ok=True)
    freeze = ROOT / (stage + ".json")
    need(not freeze.exists(), "already registered")
    order = SPEC[stage]
    before = 0 if stage == "preflight" else 2
    with own(WS, r3.r2.OUT):
        spec = verify()
        need(
            len(list((ROOT / "runs").glob("*"))) == len(list(OUT.glob("*"))) == before,
            "wrong count",
        )
        if before:
            need(read(ROOT / "preflight.json")["git_commit"] == spec["git_commit"], "changed code")
            for p in sorted(OUT.glob("*")):
                need(
                    read(p / "passed.json")["qualified"] and read(p / "exit.json")["clean"], "pilot"
                )
        write_json(
            freeze,
            dict(**revision(), order=order, home=spec["home"], inputs=spec["inputs"], mode="batch"),
        )
    for n, arm in enumerate(order, 1):
        reg = OUT / f"{n + before:02d}_{stage}_{arm}"
        with own(WS, r3.r2.OUT):
            spec = verify()
            need(
                read(freeze)["git_commit"] == spec["git_commit"]
                and spec["home"] == read(freeze)["home"],
                "freeze",
            )
            reg.mkdir()
            write_json(
                reg / "registered.json",
                dict(index=n, arm=arm, stage=stage, seal=sha(freeze), **revision()),
            )
            os.environ["RUA_HOME_TEST"] = arm
            spec["home"].update(arm=arm, stage=stage, slot=n, seal=sha(freeze), pair=(n + 1) // 2)
            try:
                result = r3.r2.run(
                    WS,
                    spec,
                    CACHE / BUILD / "fixed",
                    "H0",
                    stage,
                    n,
                    "batch",
                    group=arm,
                    executor=partial(execute, overlay=CACHE / BUILD),
                    count=len(order),
                )
                write_json(reg / "run.json", dict(run=result["run"], status=result["status"]))
                need(result["status"] == "PASS", "stationary or termination gate")
                folder = ROOT / "runs" / result["run"]
                out = run_dir(ROOT, "review")
                report = review(folder, out)
                loaded = read(folder / "loaded.json")
                old = read(next(R1.glob("runs/*/loaded.json")))
                for name in ("go2_x5_ocs2_node", "mobile_manipulator_mpc_node"):
                    need(loaded[name]["sha"] == old[name]["sha"], name)
                need(loaded["libmujoco"] == old["libmujoco"] and report["unloaded_pass"], "native")
                doc = dict(run=result["run"], review=out.name, frozen=sha(folder / "hashes.json"))
                write_json(reg / "record.json", doc)
                q = score(doc, reg, arm)
                need(stage == "confirm" or q["cycles"] > 0, "no preflight exposure")
                write_json(
                    reg / "passed.json", dict(qualified=True, metrics=sha(reg / "result.json"))
                )
                print(reg, q["cycles"], q["drop"], q["rms"], flush=True)
            except Exception:
                (reg / "failure.txt").write_text(traceback.format_exc())
                raise
            finally:
                os.environ.pop("RUA_HOME_TEST", None)
        with own(WS, r3.r2.OUT):
            verify()
            write_json(reg / "exit.json", dict(clean=True))


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        with own(WS, r3.r2.OUT):
            print(verify()["git_commit"])
    else:
        run(sys.argv[1])
