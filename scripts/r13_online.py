"""Private domain-72 simulation only. Keep the H0 observation after a real denial."""

import json
import mmap
import os
import struct
import sys
from pathlib import Path

from r13_trial import build, event, private


def after_denial(cls, provider):
    class ObservedDenial(cls):
        def exercise(self):
            super().exercise()
            observe_denial(self, provider)

    return ObservedDenial


def observe_denial(self, provider):
    last = json.loads((self.out / "caller.jsonl").read_text().splitlines()[-1])
    if last["kind"] != "DENY":
        raise RuntimeError("unconfirmed denial")
    with (self.out / "hand.map").open("rb") as f:
        self.bus = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    for i in range(1, struct.unpack_from("<Q", self.bus)[0] + 1):
        row = struct.unpack_from("<16d", self.bus, i * provider.WIDTH)
        if row[0] >= self.b_start:
            provider.fresh(row, row[0])
    self.readback()
    self.mark("R1_drift")
    self.spin(3.9, wbc=True)
    self.feedback()


def main(startup=None, listener=None, *, external=None):
    private()
    import ros_probe
    import sys0_probe as p

    out = Path(sys.argv[1])
    spec = json.loads((out / "manifest.json").read_bytes())
    grant = json.loads((out.parent.parent / "admission.json").read_bytes())
    slot = grant["slot"]
    if (
        spec["r13"] != grant
        or grant["gate"] != "READY"
        or spec["runner_mode"] != "batch"
        or spec["trial"] != "hold"
        or spec["condition"] != "H0"
        or sys.argv[2] != grant["binary"]
        or grant["run_id"] != os.environ["R13_RUN"]
        or (
            external is None
            and slot
            not in (("D0", "X1", "X2", "Q-D", "Q-A") if startup else ("X1", "X2", "Q-D", "Q-A"))
        )
        or (
            external is not None
            and (
                slot not in external
                or spec["sys0"]["stage"] != "fingers"
                or startup is None
                or listener is None
            )
        )
        or spec["sys0"]["stage"] != ("stand" if slot in ("D0", "X1", "X2") else "fingers")
    ):
        raise RuntimeError("registration")
    with (out.parent.parent / "claimed").open("x") as lock:
        lock.write(grant["run_id"])
        lock.flush()
        os.fsync(lock.fileno())
    if external is not None:
        ros_probe.Trial = p.Trial
    else:
        cls = p.Trial if slot == "D0" else build(p, slot, grant["run_id"])
        ros_probe.Trial = after_denial(cls, p) if slot == "Q-D" else cls
    if startup:
        ros_probe.Trial = startup(ros_probe.Trial, ros_probe, p, grant)
    log = out / "receiver.jsonl"
    code = p.Trial.exercise.__code__
    action = p.Trial.action.__code__

    def observer(frame, kind, arg):
        if kind in ("call", "return") and frame.f_code in (code, action):
            obj = frame.f_locals["self"]
            event(
                log,
                kind,
                stage=obj.spec["sys0"]["stage"],
                phase=obj.phase,
                mode=obj.last["mode"],
                line=frame.f_code.co_firstlineno,
                method=frame.f_code.co_name,
                seq=frame.f_locals.get("seq") if frame.f_code is action else None,
            )

    event(log, "OPEN")
    try:
        if listener is not None:
            with listener(observer, code, action):
                rc = ros_probe.main()
        else:
            sys.setprofile(observer)
            try:
                rc = ros_probe.main()
            finally:
                sys.setprofile(None)
    finally:
        event(log, "CLOSE")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
