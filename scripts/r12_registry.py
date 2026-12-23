"""Register SYS0-R12 h01 and recheck the four sealed analyzer inputs before acquisition."""

import platform
import sys
import time
from pathlib import Path

from r7_common import R6, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r8_trace import decode
from r10_campaign import FROZEN, index
from r11_life import ARMS, LIFE, LOG, NODE, assess, inputs
from r12_boundary import BASE, PREV, ROOT, verify_inputs

HOME = Path("outputs/SYS0-R12/h01")
PLAN = "08b9cffb6e8757be080cdb5655fb1cd9ce490645dc0ecbbf61bc10ad3fb7af6a"
PHASE = {"L1": 1300, "L2": 1300, "L3": 1800, "L4": 1327}
NATIVE = ["X1", "X2", "Q0-D", "Q0-A", "I", "B0", "AB1-A", "AB1-B", "AB2-B", "AB2-A", "M1", "M2"]


def stream():
    obs = inputs()
    (f,) = R6.glob("runs/*a995d665/ros.jsonl")
    events = lines(f)
    bounds = [t for t, k, v in events if k == "mode" and v in ("WBC", "HOLD")]
    a, b = bounds
    ee = [v for t, k, v in events if k == "ee" and a < t < b and v[2] == 1]
    require(len(ee) == 1899 and [v[0] for v in ee[-300:]] == [v[0] for v in obs], "unaligned")
    pairs = list(zip(ee[-300:], obs, strict=True))
    require(
        all(
            a < t < b and v[2] == 1
            for t, k, v in events
            if k == "ee" and ee[-300][0] <= v[0] <= ee[-1][0]
        ),
        "not enabled",
    )
    return pairs


def regression():
    results = []
    for slot, failure in zip(
        ARMS, ("unverified graph or output", "TypeError", "unregistered", None), strict=True
    ):
        d = PREV / slot
        require(
            read(PREV / (slot + ".seal")) == index(d) and decode(d) == read(d / "ctf.json"),
            "seal/CTF",
        )
        if failure:
            require(failure in read(d / "failure.json")["error"], "incident")
        result = assess(d)
        require(
            result == read(PREV / (slot + ".review.json") if failure else d / "result.json"),
            "analyzer",
        )
        results.append(
            dict(**result, original_failure=failure, source_seal=sha(PREV / (slot + ".seal")))
        )
    return results


def init(plan):
    provider = verify_inputs()
    require(
        sha(plan) == PLAN
        and not git("status", "--porcelain")
        and not git("diff", BASE, "--", *FROZEN),
        "freeze",
    )
    require(git("branch", "--show-current") == "research/sys0-r12-reference-handoff", "branch")
    locks = ownership()
    require(not locks["processes"], "busy")
    (folder,) = R6.glob("runs/*a995d665")
    m = read(folder / "manifest.json")
    rev = git("rev-parse", "HEAD")
    HOME.mkdir()
    write(
        HOME / "manifest.json",
        dict(
            plan=PLAN,
            base=BASE,
            revision=rev,
            dirty=False,
            created=time.time(),
            pilot={k: index(ROOT / k) for k in ("boundary", "interface", "review", "source")},
            host=platform.platform(),
            python=sys.version,
            ownership=locks,
            provider=provider["inputs"],
            model=m["sys0"]["model"],
            config=m["sys0"]["config"],
            node=NODE,
            life=LIFE,
            source=LOG,
            seed=None,
            r11=sha(PREV / "seal.json"),
        ),
    )
    write(
        HOME / "contract.json",
        dict(
            phase_ms=PHASE,
            interval_ms=5,
            domain=168,
            samples=300,
            active_ee=1,
            mode="marker",
            trajectory=None,
            goals=None,
            allow_reference_publication=False,
            source="a995d665 last 300 enabled WBC pairs",
            lifecycle={"L1": "original.main", "L2-L4": "history_life.run"},
            timeout_s=10,
            max_instances=4,
            max_cold=12,
            clock_step_s=0.002,
            window_m=0.010,
            source_age_s=0.025,
            historical_ttl_s=0.4,
            hold_atoms=128,
            renew_atoms=7,
            one_shot=True,
            objects=False,
            L4="Offset shutdown by 27 ms to observe missing B handler or pending take",
            X="R9 section 2 independent exit proof first",
            Q="Both X, independent of T",
            I="X plus T and qualified pause",
            B0="I",
            AB="B0",
            M="AB and existing motion qualification",
        ),
    )
    rows(
        HOME / "slots.csv",
        [
            dict(
                slot=k,
                group="isolated" if k in PHASE else "native",
                max_uses=1,
                phase_ms=PHASE.get(k),
                revision=rev,
                status="UNUSED",
            )
            for k in [*PHASE, *NATIVE]
        ],
    )
    (HOME / "plan.md").write_bytes(plan.read_bytes())
    rows(HOME / "parser_recheck.csv", regression())
    print(
        "Registered 4 isolated and 12 native ceilings. Verified R11 raw traces and",
        len(stream()),
        "pairs.",
    )


if __name__ == "__main__":
    init(Path(sys.argv[1]))
