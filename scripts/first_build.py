"""Instrument the verified simulator only in memory. Keep all linked products local."""

import hashlib
import shlex
import subprocess
from pathlib import Path

from build_home import (
    TOOLS,
    adapt,
    compile_file,
    instrument_steps,
    link,
    once,
    r3,
)
from check_e005 import need, read, sha
from handoff_data import BASE, CFG

from rua.evaluation.record import revision, run_dir, write_json

ROOT = Path("outputs/SYS0-R5")
PIN = Path("configs/experiments/SYS0_R5.json")
SPEC = read(PIN)
CACHE = Path.home() / ".cache/rua-sys0-r5"


def register(label):
    reg = revision()
    need(not reg["git_dirty"] and sha(ROOT / "plan.md") == SPEC["plan_digest"], "clean plan")
    out = run_dir(ROOT, label)
    print(out, flush=True)
    write_json(out / "registered.json", dict(**reg, plan=SPEC))
    return out


def adapt_b(text):
    for kind, typ in [
        ("ArmCommand", "trajectory_msgs::msg::JointTrajectory"),
        ("BaseCommand", "std_msgs::msg::Float32MultiArray"),
        ("ArmMode", "std_msgs::msg::String"),
    ]:
        name = "Ros" + kind + "Callback"
        binding = "std::bind(&RL_Sim::" + name + ", this, std::placeholders::_1)"
        body = "first::conflict.store(true);"
        if kind == "ArmMode":
            body += 'if(m->data=="HOLD"||m->data=="DAMPING")this->RosArmModeCallback(m);'
        text = once(text, binding, "[this](const " + typ + "::SharedPtr m){(void)m;" + body + "}")
    key = "this->CheckRosArmCommandWatchdog();"
    additions = """
    {
        auto& port=first::bus();
        bool stop=false;
        {
            std::lock_guard<std::mutex> guard(ros_arm_mutex_);
            const bool running=this->fsm.current_state_ &&
                this->fsm.current_state_->GetStateName()=="RLFSMStateRLLocomotion";
            int r=port.update(ros_arm_mode_=="OCS2",!running||this->HasExternalArmTarget(),d->time);
            if(ros_arm_mode_=="WBC"){port.fault(11);r=-1;}
            if(r<0){ros_arm_target_valid_=false;stop=true;}
            else if(r>0){
                for(int j=0;j<6;++j){
                    ros_arm_target_q_[j]=port.gate.current.q[j];
                    ros_arm_target_dq_[j]=0;
                }
                ros_arm_target_time_=std::chrono::steady_clock::now();
                ros_arm_target_valid_=true;
                ++rua_probe::received;
                ++log2r::received;
            } else if(!port.gate.active) ros_arm_target_valid_=false;
        }
        if(stop){
            auto safe=std::make_shared<std_msgs::msg::String>();
            safe->data="HOLD";
            this->RosArmModeCallback(safe);
        }
    }
    """
    text = once(text, key, key + additions)
    key = "sys0::capture(m,d);"
    text = once(text, key, key + " first::bus().record(m,d,r3cycle,rua_probe::inference.load());")
    return '#include "first_bus.hpp"\n' + text


def build(out):
    target = CACHE / out.name
    target.parent.mkdir(exist_ok=True, parents=True)
    source = r3.BUILD.parent / "build_local.py"
    need(sha(source) == read(r3.BUILD / "build.json")["probe"], "probe")
    code = once(source.read_text(), "out=cache/'pair1'", "out=destination")
    code = once(code, "('fixed','legacy')", "('fixed',)")
    env = dict(__file__=str(source), destination=target)
    exec(compile(code.split("    obj=out/")[0], str(source), "exec"), env)
    unit = adapt(env["text"])
    prior = read(BASE / "build" / CFG["build"] / "build.json")

    def digest(s):
        return hashlib.sha256(s.encode()).hexdigest()

    need(digest(unit) == prior["link"]["units"]["fixed"], "SYS0")
    cwd, meta, src, name = [env[k] for k in ("cwd", "meta", "src", "target")]
    need("USE_OCS2_BRIDGE" not in (meta / "flags.make").read_text(), "second internal controller")
    cmd = shlex.split((meta / "link.txt").read_text())
    i = cmd.index(f"CMakeFiles/{name}.dir/src/{src.name}.o")
    text = adapt_b(unit)
    step = instrument_steps()
    test = target / "fixture"
    subprocess.run(["c++", "-std=c++17", TOOLS / "first_fixture.cpp", "-o", test], check=True)
    with (out / "fixture.txt").open("x") as log:
        subprocess.run([test], stdout=log, check=True)
    for key, body in (("step", step), ("fixed", text)):
        compile_file(cwd, meta, body, target / (key + ".o"), src.parent)
    cmd[i] = str(target / "fixed.o")
    link(cwd, cmd + ["-Wl,--wrap=mj_step", str(target / "step.o")], target / "fixed")
    files = [
        Path(__file__),
        *TOOLS.glob("first*.hpp"),
        TOOLS / "first_fixture.cpp",
        TOOLS / "sys0_hand.hpp",
        TOOLS / "sys0_receiver.hpp",
        TOOLS / "mailbox.hpp",
        TOOLS / "handoff_trace.hpp",
    ]
    write_json(
        out / "proof.json",
        dict(
            unit=digest(text),
            prior=digest(unit),
            step=digest(step),
            compiler=env["spec"]["compiler"],
            products={k: sha(target / k) for k in ("fixed", "fixture")},
            code={str(f.resolve().relative_to(Path.cwd())): sha(f) for f in files},
        ),
    )


if __name__ == "__main__":
    build(register("build"))
