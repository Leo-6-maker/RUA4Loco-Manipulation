"""Separate plant authorization from XR. Only exercise the frozen C++ guard on CPU."""

import hashlib
import shutil
import subprocess
from pathlib import Path
from runpy import run_path

import pytest

ROOT = Path(__file__).resolve().parents[2]
agrees = run_path(str(ROOT / "research/r35b/payload.py"))["agrees"]


@pytest.mark.parametrize("op,field", [(1, "dy"), (3, "grip"), (5, "dur")])
def test_payload_guard(op, field):
    cmd = (op, 1234, 3, 0.12, 0.2, 0.06, 1.7, 0.01, 0, 0, 0, 0)
    event = dict(
        id="1234",
        event={1: "submit", 3: "grip", 5: "walk"}[op],
        dx=".12",
        dy=".200000000001",
        dz=".06",
        dur="1.7",
        grip=".01",
    )
    assert agrees(cmd, event)
    event[field] = "0"
    assert not agrees(cmd, event)


def test_plant_epoch_guard(tmp_path):
    cc = shutil.which("g++")
    if not cc:
        pytest.skip("requires C++ compiler")
    plant = (ROOT / "research/r34/testbed/plant34.cpp").read_bytes()
    assert (
        hashlib.sha256(plant).hexdigest()
        == "3547caaed83b9a923369532c35c6fa919f1f563570a0fd8ad4653064afb7a8ba"
    )
    check = (
        plant.decode()
        .split("auto handle_pkt = [&](const CmdPacket &pkt) {", 1)[1]
        .split("if (op == 4)", 1)[0]
    )
    source = (
        """
    #include <cmath>
    #include <sstream>
    #include <set>
    struct CmdPacket { double op,id,version,token; };
    int main() {
      std::ostringstream f_events;
      std::set<int> used_ids;
      const int expected_token=777, mode=2, tick=3,k=1,epoch=2;
      struct Data {double time;} val{1}, *data=&val;
      auto now_ns=[](){return 0;};
      auto handle=[&](const CmdPacket& pkt) {
    """
        + check
        + """
      };
      handle({5,11,1,777});
      if (!used_ids.empty() || f_events.str().find(",wrong_generation,11,1,")==std::string::npos) return 1;
      handle({5,12,2,777});
      if (used_ids!=std::set<int>{12}) return 2;
      handle({5,12,2,777});
      return f_events.str().find(",replayed,12,2,")==std::string::npos;
    }
    """
    )
    exe = tmp_path / "guard"
    subprocess.run(
        [cc, "-std=c++17", "-x", "c++", "-", "-o", str(exe)],
        text=True,
        input=source,
        check=True,
        timeout=30,
    )
    subprocess.run([str(exe)], check=True, timeout=5)
