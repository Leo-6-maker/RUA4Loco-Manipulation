"""R25 natural hold only, including the independently qualified deferred-preview variant. Each stand uses a fresh lease. No trajectory entry."""

import json
import os
import struct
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
    deferred = tag in ("S1", "S2", "T1", "T2", "U1", "U2", "V1", "V2", "W1", "W2")
    if tag.startswith("W"):
        fifth = Path(os.environ["FIFTH"])
        assert (
            fifth != O
            and (fifth / "STOP").exists()
            and sha(fifth / "SHA256SUMS") == obj(O / "revision.json")["c05"]
        )
        assert obj(fifth / "V1/score.json")["qualified"]
        prev = obj(fifth / "V2/score.json")
        assert not prev["qualified"] and prev["chain_ok"] and not prev["clock_ok"]
        assert obj(fifth / "V2_after.json") == clean
        assert obj(fifth / "leases/V2/close.json")["joined"] == [True, True]
        ck = obj(O / "causes.json")
        assert ck["rows"] == 96 and ck["lease"] == sha(O / "observer/lease22.py")
        assert ck["identity"] == sha(O / "observer/sync22.py") == sha(fifth / "observer/sync22.py")
        assert len(list(O.parent.glob("c*/??/runs/*/manifest.json"))) == (6 if tag == "W1" else 7)
    if tag.startswith(("V", "W")):
        fourth = Path(os.environ["FOURTH"])
        assert fourth != O and (fourth / "STOP").exists() and not (fourth / "U2").exists()
        assert sha(fourth / "SHA256SUMS") == obj(O / "revision.json")["c04"]
        case = obj(fourth / "U1/score.json")
        assert (
            case["chain_ok"]
            and case["clean"]
            and case["cursor_ok"]
            and case["task_writes"] == 0
            and not case["qualified"]
        )
        trace = obj(O / "source_check.json")
        assert trace["widths_ns"]["ac"] > 1000000 and trace["n"] == 20000 and trace["over_1ms"] == 0
    if tag.startswith(("U", "V", "W")):
        third = Path(os.environ["THIRD"])
        assert O != third and (third / "STOP").exists() and not (third / "T2").exists()
        assert sha(third / "SHA256SUMS") == obj(O / "revision.json")["c03"]
        failed = obj(third / "T1/score.json")
        assert failed["clean"] and failed["fault"] == "width" and not failed["keys"]
        stamp = obj(O / "stamps.json")
        assert stamp["n"] == 20000 and stamp["replay"] == "width" and stamp["over_1ms"] == 0
        assert "stamps.so" in obj(O / "observer/pin.json")
    if tag.startswith(("T", "U", "V", "W")):
        second = Path(os.environ["SECOND"])
        assert O != second and (second / "STOP").exists() and not (second / "S2").exists()
        assert sha(second / "SHA256SUMS") == obj(O / "revision.json")["c02"]
        startup = obj(second / "S1/score.json")
        assert (
            startup["clean"] and startup["keys"] == ["0"] and startup["fault"] == "foreground lag"
        )
        a, b = obj(O / "stress/result.json")["measured_ms"]
        assert 0 < b < a and obj(O / "revision.json")["scope"] == "stand only"
    else:
        assert not (O / "stress").exists()
    if deferred:
        first = Path(os.environ["FIRST"])
        assert first != O and (first / "STOP").exists() and not (first / "N2").exists()
        closed = obj(first / "N1/score.json")
        assert closed["revision"] == git("rev-parse", "d03abaf") and not closed["qualified"]
        assert (
            closed["cursor_ok"]
            and closed["chain_ok"]
            and closed["B"]
            and closed["clean"]
            and closed["guard"]
        )
        assert closed["fault"][1].startswith("Stale feedback:") and closed["task_writes"] == 0
        assert sha(first / "SHA256SUMS") == obj(O / "revision.json")["c01"]
        assert (
            sha(O / "observer" / "sys0_probe.py") == obj(O / "observer/pin.json")["sys0_probe.py"]
        )
        assert "input" in (O / "observer/sys0_probe.py").read_text()
        latency = obj(O / "latency/measured.json")
        assert (
            latency["same"] and latency["snapshot"] < latency["old"] and len(latency["rows"]) == 16
        )
    else:
        assert tag in ("N1", "N2") and not (O / "revision.json").exists()
    assert ownership() == clean
    assert not any((O / x).exists() for x in (tag, "STOP", "leases/" + tag))
    assert (
        Path(os.environ["Q"], "STOP").exists()
        and obj(Path(os.environ["Q"]) / "identity.json")["final"] == base
    )
    assert (O / "cursor_validation.json").is_file() and obj(O / "cursor_validation.json")["ok"]
    if tag.endswith("2"):
        n = obj(O / (tag[0] + "1/score.json"))
        assert n["qualified"] and n["revision"] == head() and n["chain"]["class"] == "PASS"
    else:
        assert not (O / (tag[0] + "2")).exists()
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
    assert (
        "guards OK" in (O / ("dry1" if tag.startswith("W") else "dry0") / "island.log").read_text()
    )
    preflight = O / "leases" / ("dry1" if tag.startswith("V") else "dry")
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
                version={
                    "W": "SYS0-R25.5",
                    "V": "SYS0-R25.4",
                    "U": "SYS0-R25.3",
                    "T": "SYS0-R25.2",
                    "S": "SYS0-R25.1",
                    "N": "SYS0-R25",
                }[tag[0]],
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


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    if sys.argv[1] in ("N1", "N2", "S1", "S2", "T1", "T2", "U1", "U2", "V1", "V2", "W1", "W2"):
        launch(sys.argv[1])
    else:
        ready(
            "W1"
            if (O / "causes.json").exists()
            else "V1"
            if (O / "source_check.json").exists()
            else "U1"
            if (O / "stamps.json").exists()
            else "T1"
            if (O / "stress").exists()
            else "S1"
            if (O / "revision.json").exists()
            else "N1"
        )
        print("ready")
