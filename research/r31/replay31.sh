set -euo pipefail
ulimit -c 0
lib=$(.venv/bin/python -c 'import mujoco,pathlib;print(pathlib.Path(mujoco.__file__).parent)')
scene=$(.venv/bin/python -c 'from r7_common import BENCH;print(BENCH.resolve()/"scene.xml")')
c++ -std=c++17 -O3 "$Y/replay31.cpp" -I"$lib/include" "$lib/libmujoco.so.3.2.7" -Wl,-rpath,"$lib" -o "$T/verify31"
cd "$O"
find "$@" -name states.bin -type f |sort | "$T/verify31" "$scene"
