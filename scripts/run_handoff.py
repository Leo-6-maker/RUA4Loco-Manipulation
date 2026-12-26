"""One isolated H0 stand preflight only. Retain both the wrapper and native outcomes."""

import subprocess
import sys
import traceback
from functools import partial
from pathlib import Path

from build_handoff import OVERLAY, WBC, WS
from check_e005 import need, read, sha
from check_finger_fixture import asset_hashes
from handoff_data import BASE, BENCH, CFG, ROOT
from review_sys0 import review
from run_sys0 import execute, own, r3

from rua.evaluation.record import revision, run_dir, write_json

BUILD = "20261221T130725.735636Z_cd24ed6e"
PIN = Path("configs/experiments/SYS0_R1.freeze")


def clear():
    for f in Path("/proc").glob("[0-9]*/exe"):
        try:
            name = f.resolve(strict=True).name
        except OSError:
            continue
        need(
            name
            not in (
                "fixed",
                "legacy",
                "rl_sim_mujoco",
                "go2_x5_ocs2_node",
                "mobile_manipulator_mpc_node",
            ),
            "native instance",
        )
    for g in ("ttyUSB*", "ttyACM*", "input/js*"):
        need(not list(Path("/dev").glob(g)), "hardware")
    return r3.state(WS)


def launch(reg):
    overlay = OVERLAY / BUILD
    with own(WS, r3.r2.OUT):
        spec = clear()
        need(sha(ROOT / "plan.md") == CFG["plan_sha"], "plan")
        subprocess.run(["sha256sum", "-c", PIN], check=True)
        proof = read(ROOT / "build" / BUILD / "proof.json")
        for key, h in proof["products"].items():
            need(sha(overlay / key) == h, key)
        for key, h in proof["code"].items():
            need(sha(Path(key)) == h, key)
        orig = read(BASE / "build" / CFG["build"] / "build.json")
        results = read(BENCH / "result.json")
        need(
            orig["native"] == proof["products"]["same_sim"]
            and spec["trace_build"]["products"][WBC] == proof["products"]["same_wbc"],
            "relink",
        )
        need(
            sha(BENCH / "scene.xml") == sha(WS / r3.SCENE)
            and sha(BENCH / "go2_x5.xml") == results["model"]["xml"]
            and results["model"]["assets"] == asset_hashes(),
            "scene",
        )
        need(len(results["tests"]) == 9 and all(x["passed"] for x in results["tests"]), "fixture")
        need(not list((ROOT / "runs").glob("*")), "native slot already allocated")
        local = Path("outputs/SYS0/bench") / CFG["bench"]
        local.parent.mkdir(parents=True, exist_ok=True)
        if not local.exists():
            local.symlink_to(BENCH.resolve(), target_is_directory=True)
        need(local.resolve() == BENCH.resolve(), "bench path")
        spec["trace_build"]["products"][WBC] = proof["products"][WBC]
        spec.update(
            experiment_id="SYS0-R1",
            build_id=proof["products"]["fixed"][:12],
            sys0=dict(
                stage="stand",
                bench=CFG["bench"],
                build=BUILD,
                binary=proof["products"]["fixed"],
                model=results["model"]["xml"],
                config=read(Path("configs/experiments/SYS0.json")),
            ),
            handoff=dict(
                config=CFG, pins=sha(PIN), relink=proof["products"], runner=sha(Path(__file__))
            ),
        )
        result = r3.r2.run(
            WS,
            spec,
            overlay / "fixed",
            "H0",
            "preflight",
            1,
            "batch",
            group="stationary",
            executor=partial(execute, overlay=overlay),
            count=1,
        )
        write_json(reg / "run.json", dict(run=result["run"], status=result["status"]))
        need(result["status"] == "PASS", "stationary qualification failed")
    folder = ROOT / "runs" / result["run"]
    out = run_dir(ROOT, "review")
    print("review", out)
    report = review(folder, out)
    loaded = read(folder / "loaded.json")
    need(loaded["go2_x5_ocs2_node"]["sha"] == proof["products"][WBC], "active WBC")
    need(
        loaded["libmujoco"]
        == read(next((BASE / "runs").glob("*4ac2ca24/loaded.json")))["libmujoco"],
        "library",
    )
    item = dict(
        run=result["run"],
        review=out.name,
        frozen=sha(folder / "hashes.json"),
        pass_unloaded=report["unloaded_pass"],
    )
    write_json(reg / "verified.json", item)
    print(item, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        with own(WS, r3.r2.OUT):
            print("clean", clear()["git_commit"])
    elif sys.argv[1:] == ["stand"]:
        reg = run_dir(ROOT, "registration")
        print(reg, flush=True)
        write_json(reg / "slot.json", dict(**revision(), build=BUILD, settings=CFG))
        try:
            launch(reg)
        except Exception:
            (reg / "failure.txt").write_text(traceback.format_exc())
            raise
        finally:
            with own(WS, r3.r2.OUT):
                write_json(reg / "exit.json", dict(locks=True, inputs=len(clear()["inputs"])))
    else:
        raise SystemExit("Use check or stand")
