"""External one-shot MACRO boundary. No changes to the provider's action loop."""

import json
import os
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "native"), str(HERE.parent / "src")]
from r9_macro import event, precheck, request_deadline  # noqa: E402


def private():
    if (
        os.environ.get("ROS_DOMAIN_ID") != "72"
        or os.environ.get("FASTDDS_BUILTIN_TRANSPORTS") != "SHM"
        or os.environ.get("RMW_IMPLEMENTATION") != "rmw_fastrtps_cpp"
        or os.getuid() != 0
        or Path("/proc/self/uid_map").read_text().split() != ["0", os.environ["MAPPED_USER"], "1"]
    ):
        raise RuntimeError("not simulation island")
    for k in ("net", "mnt", "pid", "ipc"):
        if os.readlink("/proc/self/ns/" + k) == os.environ["OUTER_" + k]:
            raise RuntimeError(k)
    for p in ("/tmp", "/run", "/dev", "/dev/shm"):
        if not any(
            r.split()[1:3] == [p, "tmpfs"] for r in Path("/proc/mounts").read_text().splitlines()
        ):
            raise RuntimeError(p)
    if [t.split(":")[0].strip() for t in Path("/proc/net/dev").read_text().splitlines()[2:]] != [
        "lo"
    ]:
        raise RuntimeError("network")


def read_scene(trial, width, validate):
    trial.guard()
    stamp = time.monotonic()
    age = trial.feedback()
    with (trial.out / "hand.map").open("rb", buffering=0) as bus:
        count, fault, pending = struct.unpack("<QQQ", bus.read(24))
        if not 1 <= count <= 65536 or fault or pending:
            raise RuntimeError("driver busy or incomplete")
        bus.seek(count * width)
        hand = list(struct.unpack("<16d", bus.read(128)))
    at = time.monotonic()
    sample = dict(
        stamp=stamp, age=age, hand=hand, exclusive=True, protected_clear=True, fault=fault
    )
    return sample, precheck(trial, sample, at, validate)


def once(folder, run_id):
    with (folder / "macro.intent").open("x") as file:
        file.write(run_id)
        file.flush()
        os.fsync(file.fileno())
    d = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


def final_gate(trial, provider, slot, run_id, call):
    if slot not in ("Q-D", "Q-A"):
        raise ValueError(slot)
    if call.__self__ is not trial or call.__func__ is not provider.Trial.exercise:
        raise RuntimeError("unexpected macro implementation")
    start = time.monotonic()
    log = trial.out / "caller.jsonl"
    once(trial.out, run_id)
    event(log, "INTENT", run=run_id)
    sample, proof = read_scene(trial, provider.WIDTH, provider.fresh)
    expiry = min(request_deadline(start, sample["hand"][0], 0.5), sample["stamp"] + 0.05)
    event(log, "OPPORTUNITY", proof=proof, deadline=expiry, reading=sample)
    revoked = slot == "Q-D"
    if revoked:
        event(log, "REVOKE", reason="registered veto")
    measured, key = read_scene(trial, provider.WIDTH, provider.fresh)
    event(log, "FINAL_CHECK", proof=key, reading=measured)
    if time.monotonic() >= expiry:
        raise RuntimeError("expired before decision")
    if revoked:
        event(log, "DENY")
        return
    event(log, "CONSUME", run=run_id)
    event(log, "SUBMIT_INTENT")
    now = time.monotonic()
    if now >= expiry or precheck(trial, measured, now, provider.fresh) != key:
        raise RuntimeError("consumed without release")
    call()
    event(log, "RETURN")


def build(provider, slot, run_id):
    class Trial(provider.Trial):
        def exercise(self):
            if self.spec["sys0"]["stage"] == "stand" and slot in ("X1", "X2"):
                return super().exercise()
            return final_gate(self, provider, slot, run_id, super().exercise)

    return Trial


def main():
    private()
    import ros_probe
    import sys0_probe as p

    out = Path(sys.argv[1])
    spec = json.loads((out / "manifest.json").read_bytes())
    grant = json.loads((out.parent.parent / "admission.json").read_bytes())
    if (
        spec["r13"] != grant
        or grant["gate"] != "READY"
        or spec["runner_mode"] != "batch"
        or spec["trial"] != "hold"
        or sys.argv[2] != grant["binary"]
        or grant["run_id"] != os.environ["R13_RUN"]
    ):
        raise RuntimeError("missing registered slot")
    ros_probe.Trial = build(p, grant["slot"], grant["run_id"])
    log = out / "receiver.jsonl"
    code = p.Trial.exercise.__code__

    def observer(frame, kind, arg):
        if kind in ("call", "return") and frame.f_code is code:
            obj = frame.f_locals["self"]
            event(
                log,
                kind,
                stage=obj.spec["sys0"]["stage"],
                phase=obj.phase,
                mode=obj.last["mode"],
                line=code.co_firstlineno,
            )

    event(log, "OPEN")
    sys.setprofile(observer)
    try:
        rc = ros_probe.main()
    finally:
        sys.setprofile(None)
        event(log, "CLOSE")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
