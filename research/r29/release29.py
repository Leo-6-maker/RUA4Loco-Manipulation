"""B3. Repeat a recorded command prefix from cold through the frozen PD/leg actor.
One local HOLD in lieu of the next arm packet. No feedback or policy forgery.
"""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from paired import encode, load, norm, obj
from quant28 import markers
from sweep29 import o, prior, scan

root = o / "early"
base = prior / "line"


def setup():
    root.mkdir()
    for f, h in obj(base / "build/sha.json").items():
        assert hashlib.sha256(Path(f).read_bytes()).hexdigest() == h
    for f in ("build.py", "solver.cpp"):
        shutil.copyfile(base / f, root / f)
    for f in ("cal.json", "launch.py"):
        shutil.copyfile(o / "fork" / f, root / f)
    s = (
        (base / "plant.cpp")
        .read_text()
        .replace(
            'const int sock=std::stoi(std::getenv("PAIR_FD"));',
            'std::ifstream prefix("prefix.bin",std::ios::binary);',
        )
    )
    s = s.replace("double last=0,born=0,history", "double history")
    s = s.replace("last=born=now();", "")
    s = (
        s[: s.index("// Each tick sends")]
        + """if(drive>=begin-100){
"""
        + s[s.index("  if(drive==entry){") :]
    )
    s = (
        s[: s.index("  for(;;){")]
        + """  if(mode==2){
    double tick[46];
    check(bool(prefix.read((char*)tick,sizeof(tick))) && tick[0]==k && tick[1]==drive && tick[3]<1e8,"prefix");
    std::copy_n(tick+5,41,u);
    ++seq;
    check(tick[2]==seq,"drive order");
  }
}
double ns=0;
"""
        + s[s.index("dog.apply(mode==3?") :]
    )
    (root / "plant.cpp").write_text(s)
    (root / "agent.py").write_text("""import os,subprocess,json
s=json.load(open("scenario.json"))
e=os.environ
e.update(ROUNDS="2",EXTEND=str(s["hold"]-1002))
subprocess.run([e[k] for k in ("EXE","SCENE","TASK","OCS2_CODEGEN_DIR","URDF","PH","SHIFT","DURATION")],check=True)
""")
    (root / "build").mkdir()
    shutil.copyfile(base / "build/solver.o", root / "build/solver.o")
    subprocess.run(
        [sys.executable, root / "build.py", os.environ["W"], root / "build", "plant", "link"],
        check=True,
    )
    p = root / "launch.py"
    s = p.read_text().replace(
        "    ok = False",
        """    prefix=Path(spec["prefix"])
    assert sha(prefix)==spec["sha"]
    import shutil
    shutil.copyfile(prefix,d/"prefix.bin")
    ok = False""",
    )
    p.write_text(s)


def fork(name):
    sys.path.insert(0, str(root))
    import launch

    d = o / "line" / name
    spec = obj(d / "scenario.json")["env"]
    a, b = load(d)
    step = 6320
    start = [k for n, k, v in markers(d) if n == "reset_OCS2"][-1]
    k = start + step * 5 // 2
    i = b[:, 0].astype(int)
    keep = (a[i, 2] == 2) & (i < k)
    prefix = root / (name + ".bin")
    b[keep].tofile(prefix)
    launch.run(
        root,
        name,
        dict(
            prefix=str(prefix),
            sha=launch.sha(prefix),
            hold=step,
            phase=int(spec["PH"]),
            shift=int(spec["SHIFT"]),
            duration=750,
            method="same",
            brake=step,
            paced=False,
        ),
    )
    f = root / name
    x, y = load(f)
    np.testing.assert_array_equal(x[:k], a[:k])
    assert np.all(x[k:, 2] == 3) and np.all(x[k:, 4:6] == [15, 0])
    np.testing.assert_array_equal(x[k, 6:59], a[k, 6:59])
    ref = np.array(obj(d / "policies.json")[0][5][:3])

    def score(v):
        tcp = v[k : k + 1501, 91:94]
        delta = norm(tcp - ref) * 1e3
        ids = np.flatnonzero(delta > 10 + 1e-9)
        return dict(
            n=len(delta),
            first_ms=int(ids[0] * 2) if len(ids) else None,
            initial=delta[0],
            sec=max(delta[:501]),
            end=delta[-1],
            sweep=max(norm(tcp - tcp[0])) * 1e3,
        )

    result = dict(name=name, k=k, n=len(x), hold=score(x), active=score(a), same_ticks=k)
    (f / "comparison.json").write_text(encode(result))
    scan(f, "early-" + name)
    print(result, flush=True)


if __name__ == "__main__":
    for n in sys.argv[1:]:
        if n == "build":
            setup()
        else:
            fork(n)
