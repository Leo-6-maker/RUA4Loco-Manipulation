"""Build a separate simulator, reuse the exact R1 bridge and frozen native dependencies."""

import hashlib
import shlex
import traceback
from pathlib import Path

from build_handoff import OVERLAY, TOOLS, WBC, WS, compile_file, link, r3
from build_sys0 import adapt, once
from handoff_data import BASE, CFG, read, sha
from home_history import R1, ROOT
from run_handoff import BUILD

from rua.evaluation.record import revision, run_dir, write_json

CACHE = Path.home() / ".cache/rua-sys0-r2"


def overlay(text):
    text = once(text, "++r3cycle;", "++r3cycle; home_window::reset_cycle();")
    text = once(text, "ros_arm_mode_ = mode;", "++home_window::serial; ros_arm_mode_ = mode;")
    text = once(
        text,
        "if(use_target) ++rua_probe::arm_applied;",
        """
        home_window::select(ros_arm_mode_=="HOME",ros_arm_mode_=="WBC",use_target,
          r3cycle,inbox.generation(),begin==12 && dofs==6);
        if(use_target) ++rua_probe::arm_applied;""",
    )
    # The only data-path replacement is the existing no-target position operand.
    expr = "robot_state.motor_state.q[begin + i]"
    prefix = "use_target ? ros_arm_target_q_[i] : "
    text = once(
        text,
        prefix + expr,
        prefix
        + "home_window::fallback(home_window::enabled,home_window::chosen,home_window::latch.saved[i],"
        + expr
        + ")",
    )
    key = "log2r::Row r(10,d->time,rua_probe::arm_applied,rua_probe::base_applied,d->ncon);"
    text = once(
        text,
        key,
        key
        + """
        home_window::capture(r.p,m,d,robot_command.motor_command.q,r3cycle,inbox.generation());""",
    )
    key = "if (msg->points.empty() || msg->points.back().positions.size() < 6) return;"
    text = once(
        text,
        key,
        "log2r::Row(18,msg->points.size(),msg->points.empty()?0:msg->points.back().positions.size());\n"
        + key,
    )
    return '#include "home_observer.hpp"\n' + text


def instrument_steps():
    text = (TOOLS / "handoff_step.cpp").read_text()
    extra = """
    static handoff_trace::Buffer<32> foot("foot.map");
    static int floor_id=mj_name2id(m,mjOBJ_GEOM,"floor");
    static int ids[4]={mj_name2id(m,mjOBJ_GEOM,"FL"),mj_name2id(m,mjOBJ_GEOM,"FR"),
                        mj_name2id(m,mjOBJ_GEOM,"RL"),mj_name2id(m,mjOBJ_GEOM,"RR")};
    auto f=foot.begin();
    f[1]=p[1]; f[2]=p[2];
    unsigned mask=0;
    for(int k=0;k<d->ncon;++k){
        auto& c=d->contact[k];
        int other=c.geom1==floor_id?c.geom2:(c.geom2==floor_id?c.geom1:-1);
        for(int j=0;j<4;++j) if(other==ids[j]){
            double force[6]={};
            mj_contactForce(m,d,k,force);
            mask|=1u<<j; f[4+j]+=force[0];
        }
    }
    f[3]=mask;
    mju_copy(f+8,d->qfrc_passive+18,6);
    mju_copy(f+14,d->qfrc_smooth+18,6);
    mju_copy(f+20,d->qfrc_applied+18,6);
    foot.end(f);
    """
    return once(text, "p[175]=handoff_trace::now();", extra + "p[175]=handoff_trace::now();")


def build(out):
    spec = r3.state(WS)
    previous = read(R1 / "build" / BUILD / "proof.json")
    for p, h in previous["products"].items():
        assert sha(OVERLAY / BUILD / p) == h
    target = CACHE / out.name
    target.parent.mkdir(exist_ok=True, parents=True)
    original = r3.BUILD.parent / "build_local.py"
    assert sha(original) == spec["pair"]["probe"]
    src = once(original.read_text(), "out=cache/'pair1'", "out=destination")
    src = once(src, "('fixed','legacy')", "('fixed',)")
    env = dict(__file__=str(original), destination=target)
    exec(compile(src.split("    obj=out/")[0], str(original), "exec"), env)
    unit = adapt(env["text"])
    baseline = read(BASE / "build" / CFG["build"] / "build.json")

    def digest(s):
        return hashlib.sha256(s.encode()).hexdigest()

    assert digest(unit) == baseline["link"]["units"]["fixed"]
    cwd, meta, source, name = [env[k] for k in ("cwd", "meta", "src", "target")]
    cmd = shlex.split((meta / "link.txt").read_text())
    pos = cmd.index(f"CMakeFiles/{name}.dir/src/{source.name}.o")
    changed = overlay(unit)
    for key, text in [("step", instrument_steps()), ("fixed", changed)]:
        obj = target / (key + ".o")
        compile_file(cwd, meta, text, obj, source.parent)
    cmd[pos] = str(target / "fixed.o")
    link(cwd, cmd + ["-Wl,--wrap=mj_step", str(target / "step.o")], target / "fixed")
    for sub in ("lib", "share"):
        (target / sub).symlink_to(OVERLAY / BUILD / sub, target_is_directory=True)
    proof = dict(
        baseline=digest(unit),
        candidate=digest(changed),
        prior=previous["products"],
        compiler=env["spec"]["compiler"],
        products={k: sha(target / k) for k in ("fixed", WBC)},
        code={
            str(p): sha(p)
            for p in [Path("scripts/build_home.py"), *Path("scripts/native").glob("home_*.hpp")]
        },
    )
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
