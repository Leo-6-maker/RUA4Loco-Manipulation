"""Use the pinned local R3 transformer in a new cache. No lab code is distributed."""

import hashlib
import subprocess
import traceback
from pathlib import Path

import run_e003_r3 as r3
from check_e005 import need, read, sha
from sys0_bench import ROOT

from rua.evaluation.record import revision, run_dir, write_json

WS = Path("../wbc_mujoco_minimal").resolve()
CACHE = Path.home() / ".cache/rua-sys0"
HEADERS = [Path("scripts/native") / f"sys0_{name}.hpp" for name in ("receiver", "hand")]


def once(text, key, value):
    need(text.count(key) == 1, key)
    return text.replace(key, value)


def adapt(source):
    # Preserve the exact handoff translation unit before inserting the two-channel adapter.
    original = read(r3.BUILD / "build.json")["units"]["fixed"]
    need(hashlib.sha256(source.encode()).hexdigest() == original, "R3 source provenance")
    key = "rua_probe::capture(d->time,d->qpos,m->nq);"
    source = once(source, key, "sys0::capture(m,d); rua_probe::capture(d->time,d->qpos,25);")
    key = "std::thread physicsthreadhandle"
    source = once(source, key, 'filename = std::getenv("SYS0_SCENE");\n    ' + key)
    return '#include "sys0_hand.hpp"\n' + source


def compile_adapter(out):
    prior = r3.state(WS)
    original = r3.BUILD.parent / "build_local.py"
    need(sha(original) == prior["pair"]["probe"], "local transformer")
    src = original.read_text()
    src = once(src, "out=cache/'pair1'", "out=destination")
    src = once(src, "('fixed','legacy')", "('fixed',)")
    src = once(src, "    obj=out/", "    text=adapt(text)\n    obj=out/")
    target = CACHE / out.name
    target.parent.mkdir(exist_ok=True)
    exec(
        compile(src, str(original), "exec"),
        dict(__file__=str(original), destination=target, adapt=adapt),
    )
    test = r"""
#include "sys0_receiver.hpp"
#include <cassert>
int main() {
    sys0::Receiver x;
    assert(x.receive(1,1,1.005,.04)==1);
    assert(x.receive(1,1,1.010,.003)==-1);
    assert(x.receive(2,1,1.101,.003)==-2);
    assert(x.receive(3,1.1,1.110,.05)==-3);
    assert(x.last==1 && x.target==.04);
    x.step(0);
    assert(x.step(.5)==.02 && x.step(1)==.04);
}
"""
    binary = target / "receiver_test"
    subprocess.run(
        ["c++", "-std=c++17", "-I", "scripts/native", "-x", "c++", "-", "-o", str(binary)],
        input=test,
        text=True,
        check=True,
    )
    subprocess.run([binary], check=True)
    write_json(
        out / "build.json",
        dict(
            original=prior["pair"]["products"]["fixed"],
            native=sha(target / "fixed"),
            source=sha(Path(__file__)),
            headers={str(p): sha(p) for p in HEADERS},
            test=sha(binary),
            receiver=["normal", "duplicate", "expired", "out_of_range", "slew"],
            link=read(target / "build.json"),
        ),
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "build")
    print(out, flush=True)
    write_json(out / "registration.json", revision())
    try:
        compile_adapter(out)
    except Exception:
        (out / "failure.txt").write_text(traceback.format_exc())
        raise
