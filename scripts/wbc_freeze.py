"""Select the highest admitted endpoint. No startup or simulated state access."""

import subprocess
import sys
from pathlib import Path

from run_wbc_harness import cmd, results
from wbc_ledger import (
    APP,
    AUTH,
    CFG,
    KEY,
    ROOT,
    WS,
    check,
    digest,
    native,
    need,
    provider,
    read,
    record,
    revision,
    schedule,
    sha,
    write_json,
)
from wbc_sweep import sweep

from rua.evaluation.record import run_dir


def freeze():
    with native.own(WS, native.r3.r2.OUT):
        s = check()
        need(s["gates"]["W0"] in ("OBSERVATION_ONLY", "PASS") and "H2" not in s["gates"], "phase")
        frozen, _ = provider()
        out = run_dir(ROOT, "screen")
        tests = out / "acceptance.log"
        with tests.open("x") as stream:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-v",
                    "tests/unit/test_harness_v2.py",
                    "tests/unit/test_guarded.py",
                    "tests/unit/test_runtime.py",
                ],
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=True,
            )
        cases = read(AUTH / "SYS0_R6_CASES.json")["cases"]
        need(
            len(cases) == 34
            and all("[" + x["id"] + "] PASSED" in tests.read_text() for x in cases),
            "cases",
        )
        paths = []
        for event in results("W0"):
            folder = ROOT / "slots" / event["slot"] / "api"
            pre = read(folder / "path.json")
            status = read(folder / "refusal.json")["result"]
            need(
                status["reason"] == "REFERENCE_OUT_OF_BOUNDS"
                and status["dispatch"] == "NONE"
                and pre["offsets_m"][0] > 0.010
                and pre["offsets_m"][2] > 0.010,
                "C envelope changed",
            )
            paths.append(
                dict(
                    run=event["run"],
                    motion=False,
                    pose_rad=pre["rotation_rad"],
                    errors_m=pre["offsets_m"],
                )
            )
        write_json(out / "gates.json", paths)
        data = sweep()
        need(
            len(data) == 4 and all(not d["continuous_coverage"] for d in data), "no online station"
        )
        write_json(out / "workspace.json", data)
        protocol = ROOT / "confirm.json"
        need(not protocol.exists(), "overwrite")
        write_json(
            protocol,
            dict(
                **KEY,
                commit=revision()["git_commit"],
                dirty=revision()["git_dirty"],
                provider=digest(frozen),
                task="current_supported_stance",
                endpoint="fresh observation received before deadline",
                max_wall=0.50,
                age=0.10,
                policy_age=0.25,
                clock="monotonic",
                scene="empty",
                seed=CFG["seed"],
                sim_seed=None,
                budget="fixed, at most one pre-read, no post-dispatch retry",
                stop="original guards, latched fault or two same failures",
                order=schedule()[4:],
                scorer=sha(Path("scripts/wbc_truth.py")),
                verification=sha(Path("src/rua/harness/evidence.py")),
                method=sha(Path("docs/protocols/SYS0_R6_CONFIRM.md")),
                coverage="explicit reports only",
                startup="HOME 0135",
                direct="explicit provider status only, else UNKNOWN",
                restart_gate="E003 F",
            ),
        )
        record(
            "gate", [tests, protocol], stage="H2", status="PASS", folder=str(out.relative_to(ROOT))
        )
        record("gate", stage="H3", status="PASS", scope="1 reread before dispatch only")
        record(
            "gate",
            [out / "gates.json"],
            stage="W1",
            status="BLOCKED",
            reason="R-M and effective 50 ms > 10 mm, no angular permit, no reverse probe",
        )
        record(
            "gate",
            [out / "workspace.json"],
            stage="G0",
            status="BLOCKED",
            reason="sparse WBC sweep and no admitted motion, station or load support",
        )
        record("gate", stage="D0", status="BLOCKED", reason="W1 G0")
        record(
            "gate",
            stage="K0",
            status="BLOCKED",
            reason="D0, no supported load and place interface",
            next=cmd("F0-01"),
        )
        print(paths, out, APP, flush=True)


if __name__ == "__main__":
    freeze()
