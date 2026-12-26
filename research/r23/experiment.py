"""One serialized numerical intervention per unshared, device-free namespace."""

import json
import sys
import time
import traceback
from pathlib import Path

from build import sha
from r7_common import BENCH, WS
from r7_exit import ownership
from r12_life import PRIVATE
from r13_environment import island
from r17_batch import legacy, own
from r17_island import TASK, URDF

PROGRAM = (
    PRIVATE.split("lttng-sessiond")[0]
    + """
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
export OCS2_CODEGEN_DIR="$1/cache" R23_NUMERIC_ONLY=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
test -z "$(ip route show)"
ls -a /dev
mkdir "$1/cache"
ulimit -c 0
"$EXE" "$SCENE" "$TASK" "$1/cache" "$URDF" "$PH" "$AX" "$MM" "$SHIFT" "$WARM" "$DX" "$DY" "$DZ" "$CHAIN"
"""
)
FREE = {"released_after_check": 3, "processes": []}


def run(o, case, ph, ax, mm, shift, warm=0, dx=0, dy=0, dz=0, chain=0):
    if not __debug__:
        raise RuntimeError("assertions required")
    if ownership() != FREE:
        raise RuntimeError("exclusive use unavailable")
    d = o / case
    d.mkdir()
    files = dict(
        EXE=o / "build/testbed",
        SCENE=(BENCH / "scene.xml").resolve(),
        TASK=Path(TASK),
        URDF=Path(URDF),
    )
    args = dict(PH=ph, AX=ax, MM=mm, SHIFT=shift, WARM=warm, DX=dx, DY=dy, DZ=dz, CHAIN=chain)
    stamp = dict(
        case=case,
        start=time.time_ns(),
        args=args,
        inputs={
            str(p): sha(p)
            for p in [*files.values(), files["SCENE"].with_name("go2_x5.xml"), Path(__file__)]
        },
    )
    (d / "inputs.json").write_text(json.dumps(stamp, indent=2))
    ok = False
    try:
        with own(WS, legacy.native.r3.r2.OUT):
            island(
                d, Path("scripts"), case, PROGRAM, {k: str(v) for k, v in (files | args).items()}
            )
        ok = True
    except BaseException:
        (d / "exception.log").write_text(traceback.format_exc())
    finally:
        stamp.update(completed=ok, post=ownership(), end=time.time_ns())
        with (o / "islands.jsonl").open("a") as f:
            print(json.dumps(stamp), file=f)
        print(case, ok, stamp["post"], flush=True)
    if not ok or stamp["post"] != FREE:
        print((d / "island.log").read_text(errors="replace")[-780:])
        raise RuntimeError("STOP")


if __name__ == "__main__":
    o = Path(sys.argv[1]).resolve()
    for name in sys.argv[2:]:
        run(o, *json.loads(name))
