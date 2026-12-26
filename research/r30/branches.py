"""Reproduce every distinct HOLD switch index on archived arm histories."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from paired import load, obj
from quant28 import markers

here = Path(__file__).resolve().parent
o = Path(os.environ["O"])
source = Path(os.environ["P29"])
spec = obj(here / "design.json")
lab = o / "lab"


def digest(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check():
    for p, h in (
        obj(source / "identity.json")["frozen"] | obj(source / "early/build/sha.json")
    ).items():
        assert digest(p) == h, p
    assert obj(source / "identity.json")["final"] == spec["base"]


def prepare():
    check()
    lab.mkdir()
    old = source / "early"
    for f in ["cal.json", "launch.py", "build.py", "solver.cpp"]:
        shutil.copyfile(old / f, lab / f)
    shutil.copyfile(here / "runner.py", lab / "agent.py")
    s = (old / "plant.cpp").read_text()

    def patch(a, b):
        nonlocal s
        assert s.count(a) == 1, a
        s = s.replace(a, b)

    patch(
        'std::ifstream prefix("prefix.bin",std::ios::binary);',
        """std::ifstream prefix("../prefix.bin",std::ios::binary);
  std::ifstream expected("../expected.bin",std::ios::binary);
  const int brake=std::stoi(std::getenv("BRAKE"));
  check(brake>=0 && brake<=1002,"design");""",
    )
    patch('const int extra=std::stoi(std::getenv("EXTEND"));', "const int extra=0;")
    patch("if(n==1002+epoch*extra){", "if(n==brake){")
    patch(
        '    check(high-low<=.03&&mju_dist3(b0,xyz)<=.03,"B bounds");',
        """    if(high-low>.03||mju_dist3(b0,xyz)>.03){
      std::ofstream fault("veto.csv");
      fault<<std::setprecision(17)<<k<<","<<n<<","<<high-low<<","<<mju_dist3(b0,xyz)<<std::endl;
      check(false,"B bounds");
    }""",
    )
    patch(
        "      ticks.write((char *)rec, sizeof(rec));",
        "      if(mode==3)ticks.write((char *)rec, sizeof(double)*17);",
    )
    patch(
        "    f.write((char *)row, sizeof(row));",
        """    if(mode<3){
      double truth[134];
      check(bool(expected.read((char*)truth,sizeof(truth))),"predecessor absent");
      for(int i=0;i<134;++i)check(truth[i]==row[i],"prefix mismatch");
    }else{
      check(row[4]==15 && row[5]==0,"support");
      for(int i=0;i<6;++i)check(row[71+i]==row[118+i],"actuator limit");
      // All plant states through end of each integrated step, plus actual control.
      f.write((char*)(data->qpos),27*sizeof(double));
      f.write((char*)(data->qvel),26*sizeof(double));
      f.write((char*)(data->ctrl),20*sizeof(double));
      f.write((char*)(row+91),3*sizeof(double));
    }""",
    )
    (lab / "plant.cpp").write_text(s)
    p = lab / "launch.py"
    s = p.read_text()
    s = s.replace(
        "    ok = False",
        """    assert sha(Path(spec["expected"]))==spec["history_hash"]
    shutil.copyfile(spec["expected"],d/"expected.bin")
    ok = False""",
    )
    p.write_text(s)
    (lab / "build").mkdir()
    shutil.copyfile(old / "build/solver.o", lab / "build/solver.o")
    subprocess.run(
        [sys.executable, lab / "build.py", os.environ["W"], lab / "build", "plant", "link"],
        check=True,
    )


def original(name):
    return source / ("line" if name.startswith("B") else "fork") / name


def run(key, ids, tag):
    import launch

    d = original(key)
    a, b = load(d)
    k, j = next((t, v) for n, t, v in markers(d) if n == "reset_OCS2")
    assert k == j * 5 // 2
    record = obj(d / "scenario.json")
    phase = int(record["env"]["PH"]) if "env" in record else record["phase"]
    prefix = lab / (key + ".bin")
    if not prefix.exists():
        b[j : j + 1002].tofile(prefix)
    np.testing.assert_array_equal(np.fromfile(prefix).reshape(-1, 46), b[j : j + 1002])
    stamp = dict(
        parent=key,
        prefix=str(prefix),
        expected=str(d / "states.bin"),
        sha=digest(prefix),
        history_hash=digest(d / "states.bin"),
        hold=1002,
        phase=phase,
        shift=j - 1300,
        duration=750,
        method="same",
        brake=1002,
        paced=False,
        ids=ids,
        revision=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    )
    launch.run(lab, tag, stamp)


if __name__ == "__main__":
    sys.path.insert(0, str(lab))
    for arg in sys.argv[1:]:
        if arg == "build":
            prepare()
        elif arg == "pilot":
            run("P0", [0, 14, 15, 55, 160, 300, 600, 980, 1002], "pilot")
        elif arg == "full":
            check()
            for j in range(0, 1003, 32):
                for key in spec["primary"][:: 1 if j % 128 == 0 else -1]:
                    tag = f"{key}-{j:04d}"
                    # Preserve the original 64-case batch, including its eight vetoes.
                    if (
                        key == "P0"
                        and j == 32
                        and obj(lab / "P0-0000/scenario.json")["ids"] == list(range(64))
                    ):
                        continue
                    if key == "P0" and not j and not (lab / tag).exists():
                        run(key, list(range(64)), tag)
                        continue
                    if not (lab / tag).exists():
                        run(key, list(range(j, min(1003, j + 32))), tag)
        elif arg == "check":
            check()
            for key in spec["check"]:
                if not (lab / (key + "-validation")).exists():
                    run(key, spec["validation"], key + "-validation")
