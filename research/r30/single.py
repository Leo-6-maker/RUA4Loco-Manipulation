"""R30 standing observation. Each stand uses a fresh lease. No trajectory entry."""

import json
import os
import struct
import subprocess
import sys
import time
import traceback
import uuid
from pathlib import Path

from r7_common import BENCH, write
from r17_batch import (
    BIN,
    PREVIOUS,
    R13,
    WS,
    build_identity,
    frozen_installation,
    legacy,
    own,
    ownership,
)
from r22_clock_guard import Credential, discipline, generation, healthy, timer, unbroken
from r22_journal import _write_once

E = Path(os.environ["E"])
O = Path(os.environ["O"])  # noqa: E741
sys.path.append(str(O / "observer"))
from common22 import git, head, lines, obj, pack, sha  # noqa: E402
from lease22 import lease, past, validate, verify  # noqa: E402

clean = dict(processes=[], released_after_check=3)


def ready(tag):
    if not __debug__:
        raise RuntimeError("optimized python")
    base = os.environ["BASE"]
    assert (
        git("branch", "--show-current") == os.environ["BRANCH"]
        and git("merge-base", base, "HEAD") == base
    )
    assert not git("status", "--porcelain") and not git(
        "diff", base, "--", "scripts", "configs", "src"
    )
    assert tag in ("A1",)
    g = Path(os.environ["G"])
    prior = g / "c06"
    r27 = Path(os.environ["B"])
    r26 = Path(os.environ["F"])
    from prepare30 import lineage

    assert lineage() == O
    r28 = Path(os.environ["P28"])
    r29 = Path(os.environ["P29"])
    assert obj(r29 / "identity.json")["final"] == base
    assert obj(r29 / "identity.json")["base"] == obj(r28 / "identity.json")["final"]
    assert obj(r27 / "identity.json")["final"] == obj(r28 / "identity.json")["base"]
    assert obj(r27 / "identity.json")["base"] == obj(r26 / "identity.json")["final"]
    assert obj(r26 / "identity.json")["base"] == obj(prior / "identity.json")["final"]
    assert obj(r26 / "identity.json")["previous_seal"] == sha(g / "SHA256SUMS")
    assert (r26 / "STOP").exists() and (O / "r27_check.log").read_text().startswith("3978 ")
    assert sha(g / "SHA256SUMS") == (O / "previous.log").read_text().split()[0]
    assert "Identical" in (O / "prior_replay.log").read_text()
    assert all((g / f"c{i:02d}" / "STOP").exists() for i in range(1, 7))
    assert obj(prior / "cleanup.json")["processes"] == []
    assert (
        obj(prior / "stamps.json")["over_1ms"] == obj(prior / "source_check.json")["over_1ms"] == 0
    )
    assert obj(prior / "latency/measured.json")["same"]
    x, y = obj(prior / "stress/result.json")["measured_ms"]
    assert 0 < y < x
    reasons = obj(O / "causes.json")
    assert reasons["rows"] == 96 and reasons["lease"] == sha(O / "observer/lease22.py") == sha(
        prior / "observer/lease22.py"
    )
    assert reasons["identity"] == sha(O / "observer/sync22.py") == sha(prior / "observer/sync22.py")
    assert obj(O / "cursor_validation.json")["ok"]
    assert ownership() == clean
    assert not any((O / x).exists() for x in (tag, "STOP", "leases/" + tag))
    n = int(tag[1])
    assert len(list(O.glob("A*/admission.json"))) == n - 1
    for j in range(1, n):
        score = obj(O / f"A{j}/score.json")
        assert score["revision"] == head() and score["chain_ok"] and score["qualified"]
    ctx = obj(E / "lock.json")
    for files in [
        ctx["sources"],
        obj(E / "base.json")["frozen"],
        obj(E / "owner_result.json")["source"],
    ]:
        assert all(sha(p) == v for p, v in files.items())
    assert (
        obj(E / "clear_result.json")["N"] is True and obj(E / "iso_check/verified.json")["closed"]
    )
    assert (
        sha(BIN) == obj(E / "clear_result.json")["model"]["binary"]
        and sha(BENCH / "scene.xml") == obj(E / "clear_result.json")["model"]["sha"]
    )
    assert (
        sha(WS / "src/ctrl/go2_x5_ocs2/src/go2_x5_ocs2_node.cpp")
        == obj(E / "clock_contract.json")["source"]
    )
    assert json.loads(pack(build_identity())) == obj(E / "inputs/native_build.json")
    assert all(sha(O / "observer" / k) == v for k, v in obj(O / "observer/pin.json").items())
    assert "guards OK" in (O / "dry0" / "island.log").read_text()
    preflight = O / "leases" / "dry"
    assert not obj(preflight / "close.json")["fault"]
    m = lines(preflight / "meter.jsonl")
    assert len(m) > 2500 and all(not x["fault"] for x in m)
    spec = legacy.inherited(frozen_installation(), PREVIOUS, R13 / "scripts")
    old = obj(E / "inputs/native_spec.json")
    a = json.loads(pack(spec))
    diff = [k for k in set(old) | set(a) if old.get(k) != a.get(k)]
    assert set(diff) <= {"host", "code", "git_commit"}, diff
    assert (
        a["git_commit"] == head()
        and a["trial"] == "hold"
        and all(sha(WS / p) == v for p, v in spec["inputs"].items())
    )
    assert WS == Path(os.environ["W"]) and legacy.native.r3.r2.OUT == Path.cwd() / "outputs"
    assert not any((O / x).exists() for x in ("motion", "reopen"))
    past()
    validate(verify())
    return spec, ctx


def live(auth, fd):
    with Path(auth["path"]).open("rb") as f:
        (value,) = struct.unpack("<Q", f.read(8))
    assert 0 < time.monotonic_ns() - value <= 100000000 and healthy(discipline()) and unbroken(fd)
    assert generation(auth["identity"]["service"], auth["identity"]["run"]) == Credential(
        **auth["identity"]
    )
    assert not (O / "STOP").exists()


def launch(tag):
    spec, ctx = ready(tag)
    slot = O / tag
    rid = uuid.uuid4().hex
    fd, _ = timer()
    try:
        with own(WS, legacy.native.r3.r2.OUT), lease(tag, rid) as auth:
            live(auth, fd)
            slot.mkdir()
            intent = dict(
                version="SYS0-R30",
                entry="online25.py",
                startup=dict(version="SYS0-R14.2", entry="r14_online.py"),
                stage25=tag,
                slot="D0",
                gate="READY",
                run_id=rid,
                revision=head(),
                binary=str(BIN),
                stamp=time.monotonic(),
                identity=sha(O / "observer/pin.json"),
                loaded_node=ctx["loaded_node"],
                clock=auth,
            )
            _write_once(slot / "admission.json", (pack(intent) + "\n").encode())
            spec.update(
                experiment_id=str(slot.relative_to(Path.cwd() / "outputs")),
                r13=intent,
                condition="H0",
                block="confirm",
                group=tag,
                runner_mode="batch",
                index=1,
                count=1,
                started=time.time(),
                mono=time.monotonic(),
            )
            spec["sys0"]["stage"] = "stand"
            d = slot / "runs" / rid
            d.mkdir(parents=True)
            write(d / "manifest.json", spec)
            live(auth, fd)
            print("one native hold", rid, flush=True)
            rc = legacy.execute(
                d, WS, BIN, False, root=PREVIOUS, entry=str(O / "observer/online25.py")
            )
            write(d / "exit.json", dict(returncode=rc, mono=time.monotonic(), unix=time.time()))
            assert unbroken(fd)
            print("exit", rc)
            if rc:
                raise RuntimeError("no further native operations")
    except BaseException:
        (O / "native_error.log").write_text(traceback.format_exc())
        if not (O / "STOP").exists():
            _write_once(O / "STOP", b"No further native operations\n")
        raise
    finally:
        os.close(fd)
        write(O / (tag + "_after.json"), ownership())
        assert ownership() == clean


def observe(tag):
    assert tag in ("A1",)
    out = O / ("read_" + tag)
    if out.exists() or (O / tag).exists():
        raise RuntimeError("occupied")
    out.mkdir()
    reader = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).parents[1] / "r26/forecast.py"),
            str(out),
            str(O / tag),
        ],
        env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"),
    )
    try:
        launch(tag)
    finally:
        (out / "finished").touch()
        (out / "reader_rc").write_text(str(reader.wait(timeout=10)))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    if sys.argv[1] == "check":
        ready(sys.argv[2])
        print("ready")
    else:
        observe(sys.argv[1])
