"""No graph, driver or simulator. Check only the newly bound exercise boundary."""


from r7_common import lines, read, require, sha, write
from r12_life import PRIVATE
from r13_environment import island
from r13_registry import reserve
from r13_stage import CONTRACT, SCRIPT, validate

PROGRAM = (
    PRIVATE.split("lttng-sessiond")[0]
    + """
/usr/bin/python3 -B - "$2" <<'PY'
import sys,json,struct
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,sys.argv[1])
import r13_trial as boundary
from r8_life import isolated
import sys0_probe as provider
import rclpy

isolated()
assert not rclpy.ok()
p=json.loads(Path('prefix.json').read_bytes())
# Separate recording endpoint, never patch the installed macro or its command loop.
class Recording(provider.Trial):
    def guard(self):
        assert p['reading']['exclusive'] and p['reading']['protected_clear']
    def feedback(self):
        return p['reading']['age']
    def exercise(self):
        with (self.out/'recorder.json').open("x") as f:
            json.dump({"received":1,"endpoint":"RECORDER_ONLY","driver":False},f)

boundary.time=SimpleNamespace(monotonic=lambda:p['reading']['stamp'])
proxy=SimpleNamespace(Trial=Recording,WIDTH=provider.WIDTH,fresh=provider.fresh)
for name in ("Q-D","Q-A"):
    cls=boundary.build(proxy,name,p['episode'])
    t=object.__new__(cls)
    t.out=Path("inert-"+name)
    t.out.mkdir()
    t.phase='B_hold'
    t.b_start=p["start"]
    t.last=p['last']
    t.count=p["counts"]
    t.spec=p['spec']
    t.cfg=t.spec['config']
    t.condition=t.spec['condition']
    t.sent=None
    t.released=False
    # An isolated file with one pre-dispatch row only. Not a live mailbox.
    with (t.out/"hand.map").open("xb") as f:
        f.write(struct.pack("<QQQ",1,p['reading']['fault'],0))
        f.seek(provider.WIDTH)
        f.write(struct.pack("<16d",*p['reading']['hand']))
    with (t.out/'phase.jsonl').open("x") as t.stream:
        t.mark("E_cancel")
    assert t.released and t.phase=='E_cancel' and not rclpy.ok()
PY
"""
)


def main():
    out = reserve(
        "boundary",
        "inert control-flow only",
        [
            "Run the new R13 one-shot gate via inherited mark using the saved prefix and recording endpoint",
            "Exclude an unreachable override or an automatic submission on veto, without starting a provider",
            "Failure blocks new adapter. This does not count as X, Q or real ownership.",
        ],
    )
    validate()
    path = CONTRACT.parent / "prefix.json"
    require(sha(path) == read(path.parent.parent / "seal.json")["M1-f1/prefix.json"], "prefix")
    (out / "prefix.json").write_bytes(path.read_bytes())
    island(out, SCRIPT, "boundary", PROGRAM)
    data = []
    for slot in ("Q-D", "Q-A"):
        run = out / ("inert-" + slot)
        received = (run / "recorder.json").exists()
        actions = [m["kind"] for m in lines(run / "caller.jsonl")]
        require(
            received == (slot == "Q-A")
            and actions[-1] == ("RETURN" if received else "DENY")
            and actions.count("CONSUME") == int(received)
            and lines(run / "phase.jsonl")[0][2] == "E_cancel",
            "control flow",
        )
        data.append(
            dict(
                slot=slot,
                scope="INERT_PREFIX_ONLY",
                native=None,
                received=int(received),
                events=actions,
            )
        )
    write(out / "result.json", data)
    print(data)


if __name__ == "__main__":
    main()
