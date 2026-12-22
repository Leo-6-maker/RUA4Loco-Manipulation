"""SYS0-R5 v2. Preflight by default, one immutable physical slot under explicit opt-in."""

import argparse
import os
import secrets
import subprocess
import traceback
from pathlib import Path

import run_home as rh
from first_build import CACHE, PIN, ROOT, SPEC, need, read, sha, write_json
from first_pre import BENCH, BUILD, R2

from rua.evaluation.record import revision, run_dir

PRE = ROOT / "B0/20261222T070205.672574Z_1907c917/pass.json"
PROOF = ROOT / "build" / BUILD / "proof.json"
EXE = CACHE / BUILD / "fixed"
SLOTS = ROOT / "v2-slots"
PROBE = Path("scripts/native/first_probe.py")


def identity():
    need(sha(PROOF) == "3cc6e45bce44d532d00e02ff68a8a198ea76f5d7d3406528fa76e190f1998fd1", "proof")
    need(sha(PRE) == "146e3cf7e3cb2c99e229b429ab00a28e2cf05c9c6dedba7b256d7833187136f8", "B0")
    need(sha(ROOT / "plan.md") == SPEC["plan_digest"], "plan")
    proof = read(PROOF)
    for f, h in proof["code"].items():
        need(sha(Path(f)) == h, f)
    for f, h in proof["products"].items():
        need(sha(CACHE / BUILD / f) == h, f)
    files = [
        PROBE,
        PROBE.with_name("ros_probe.py"),
        PROBE.with_name("first_math.py"),
        PIN,
        Path("configs/experiments/SYS0_R4_D.json"),
        Path("docs/protocols/SYS0_R5.md"),
    ]
    return dict(
        backend="B",
        model=sha(BENCH / "go2_x5.xml"),
        binary=sha(EXE),
        scene=sha(BENCH / "scene.xml"),
        proof=sha(PROOF),
        B0=sha(PRE),
        files={str(f): sha(f) for f in files},
    )


def setup():
    rh.ROOT = R2
    rh.FIX = R2 / "fixture" / rh.FIX.name
    spec = rh.verify()
    frozen = identity()
    need(frozen["model"] == SPEC["model"] == spec["sys0"]["model"], "bench")
    reg = revision()
    need(not reg["git_dirty"], "dirty")
    branch = subprocess.check_output(["git", "branch", "--show-current"], text=True).strip()
    need(branch == SPEC["branch"], "branch")
    return dict(
        **reg,
        branch=branch,
        config=spec["config"],
        binary=frozen["binary"],
        domain=72,
        experiment_id="SYS0-R5",
        seed=None,
        scene="unloaded",
        owner=secrets.randbelow(2**31) + 1,
        identity=frozen,
        legacy_provenance=spec,
        launcher=sha(Path(__file__)),
        plan=SPEC,
    )


def verify_run(slot, identity):
    record = read(SLOTS / slot / "capture.json")
    p = ROOT / "runs" / record["run"]
    need(record["status"] == "CAPTURED" and sha(p / "hashes.json") == record["seal"], slot)
    for f, h in read(p / "hashes.json").items():
        need(sha(p / f) == h, f)
    doc = read(p / "manifest.json")
    need(doc["identity"] == identity and doc["stage"] == slot and doc["plan"] == SPEC, "identity")
    return p


def eligible(stage, identity):
    need(stage in SPEC["cohort"][:7], "no admission for station/load")
    previous = SPEC["cohort"][: SPEC["cohort"].index(stage)]
    actual = sorted(f.name for f in SLOTS.glob("*"))
    need(actual == sorted(previous), "immutable order")
    if previous:
        from first_score import qualify

        qualify([verify_run(s, identity) for s in previous], stage)


def run(spec):
    slot = SLOTS / spec["stage"]
    slot.mkdir(exist_ok=False, parents=True)
    p = run_dir(ROOT, "runs").resolve()
    print(p, flush=True)
    write_json(p / "manifest.json", spec)
    write_json(slot / "start.json", dict(run=p.name, identity=spec["identity"]))
    env = dict(
        os.environ,
        WBC_ROS_DOMAIN_ID="72",
        SYS0_SCENE=str((BENCH / "scene.xml").resolve()),
        GO2_FAST_VIEW="1",
        LIBGL_ALWAYS_SOFTWARE="1",
        LP_NUM_THREADS="2",
        ROS_LOG_DIR=str(p / "logs"),
        RUA_TRACE=str(p),
        RUA_STATE_FILE=str(p / "sim.bin"),
        R5_OWNER=str(spec["owner"]),
    )
    cmd = [
        "xvfb-run",
        "-a",
        "-s",
        "-screen 0 800x600x24",
        "bash",
        "-ec",
        'source local_mujoco/env-local.sh; exec /usr/bin/python3 -u "$@"',
        "r5",
        str(PROBE.resolve()),
        str(p),
        str(EXE),
    ]
    status = "INTERRUPTED"
    try:
        with (p / "probe.log").open("x") as log:
            result = subprocess.run(
                cmd,
                env=env,
                cwd=rh.WS,
                timeout=110,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        print((p / "probe.log").read_text()[-1600:])
        need(result.returncode == 0, "probe")
        rh.clear()
        status = "CAPTURED"
    except Exception:
        (p / "failure.txt").write_text(traceback.format_exc())
        raise
    finally:
        write_json(p / "hashes.json", {f.name: sha(f) for f in p.iterdir() if f.is_file()})
        write_json(
            slot / "capture.json", dict(run=p.name, status=status, seal=sha(p / "hashes.json"))
        )
        rh.clear()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=["A", "B"], required=True)
    parser.add_argument("--scene", choices=["unloaded", "dry", "loaded"], required=True)
    parser.add_argument("--stage", choices=SPEC["cohort"], required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    need(args.backend == "B" and args.scene == "unloaded", "unqualified backend/scene")
    with rh.own(rh.WS, rh.r3.r2.OUT):
        spec = setup()
        eligible(args.stage, spec["identity"])
        print("READY", args.stage, spec["binary"])
        if args.execute:
            run(dict(spec, stage=args.stage))


if __name__ == "__main__":
    main()
