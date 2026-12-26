"""Pinned R14.2 evidence, protocol, and replay of real decision prefixes only."""

import sys
from pathlib import Path

import numpy as np
from r7_common import git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r10_campaign import index
from r13_stage import CONTRACT
from r14_audit import build_identity
from r14_score import runpath
from r15_online import SLOTS, condition, decode, index_at
from review_sys0 import hand

from rua.harness.refresh import decide

BASE = "eb7cdfbcb2ff021355c957037d218110b895ee22"
OLD = Path("../rua-sys0-r14").resolve()
OK = OLD / "outputs/SYS0-R14.2"
PREV = OK / "c03"
OUT = Path("outputs/SYS0-R15/g01")
PLAN = "2766dea0e0ac9260d1349ac9222bbfcb8b3d773a46faa2c748626c2a9fff3544"
PIN = "85dacf521a6a7807015f4069b3b87c84e9e9adbe6f640210b1c5130e067d177b"
BRANCH = "research/sys0-r15-preflight-refresh"


def existing():
    require(
        git("-C", str(OLD), "rev-parse", "HEAD") == BASE
        and not git("-C", str(OLD), "status", "--porcelain"),
        "R14",
    )
    require(
        sha(OK / "seal.json") == PIN
        and {k: v for k, v in index(OK).items() if k != "seal.json"} == read(OK / "seal.json"),
        "c03",
    )
    meta = read(PREV / "registration.json")
    require(all(read(PREV / k / "verdict.json")["qualified"] for k in meta["slots"]), "eligibility")
    return meta


def replay(folder):
    p = runpath(folder)
    h = hand(p)
    events = lines(p / "ros.jsonl")
    where = {v: t for t, k, v in events if k == "phase"}
    opposite = lines(p / "caller.jsonl")
    receipt = lines(p / "receiver.jsonl")
    t = opposite[1]["mono_ns"] * 1e-9
    require(
        where["B_hold"] < t < where["E_cancel"] and opposite[1]["kind"] == "OPPORTUNITY", "instant"
    )
    require(
        [x["mode"] for x in receipt if x["kind"] == "call"]
        == (["WBC"] * 4 if folder.name == "Q-A" else []),
        "mode",
    )
    require([v for when, k, v in events if k == "mode" and when < t][-1] == "WBC", "WBC")
    end = int(h[:, 0].searchsorted(t, side="right"))

    def sample(i):
        row = h[i - 1, :16]

        def valid(v, when):
            require(
                v[10] == 15
                and not v[11]
                and v[14] == 27
                and abs(v[8] - v[9]) < 0.001
                and abs(v[7] - 0.001048 - v[8] - v[9]) <= 0.0002,
                "projection",
            )

        return decode(row, i, p.name, where["B_hold"], valid)

    for challenge in (False, True):
        k = index_at(lambda i: h[i - 1, 0], end, t - 0.150, where["B_hold"]) if challenge else end
        for extra in (0, 1):
            trace = []
            initial = sample(k)
            selected, issues = decide(
                initial,
                scope=p.name,
                extra=extra,
                read=lambda: sample(end),
                now=lambda: t,
                deadline=initial.source + 0.5,
                clear=lambda: True,
                trace=lambda name, *v, log=trace: log.append(name),
            )
            require(issues == (["STALE"] if challenge and not extra else []), "prefix")
            yield dict(
                source=p.name,
                t=t,
                challenge=challenge,
                extra=extra,
                initial=k,
                age_ms=(t - initial.source) * 1000,
                final=selected.sequence,
                reads=trace.count("REFRESH"),
                decision=issues or "ADMISSIBLE_ONLY",
                actual_replay_calls=0,
            )


def main(file):
    require(sha(file) == PLAN and git("rev-parse", "HEAD") == BASE, "plan")
    original = existing()
    root = OUT / "S0"
    card = read(CONTRACT)
    require(all(sha(Path(f)) == h for f, h in card["scoring_files"].items()), "R9 scoring")
    require(
        card["decision_s"] == 0.5 and card["permit_s"] == 0.05 and card["total_wall_s"] == 210,
        "contract",
    )
    source = Path("src/rua/harness/handoff.py").read_text()
    require(
        "now - obs.received > 0.100" in source
        and 'reason == "STALE" and refresh is not None' in source,
        "R8 bound",
    )
    require(sha(OK.parent / "SYS0-R14/seal.json") == original["previous_group"], "old failures")
    fix = build_identity()
    require(fix["exe"] == original["binary"], "build")
    v = {}
    for k in ("Q-D", "Q-A", "X2"):
        run = runpath(PREV / k)
        val = read(PREV / k / "verdict.json")
        ev = lines(run / "ros.jsonl")
        h = hand(run)
        v[k] = dict(
            run=run.name,
            verdict=val,
            loaded=read(run / "loaded.json"),
            buffer=read(run / "buffer.json"),
            modes=[(t, r) for t, key, r in ev if key == "mode"],
            frames=len(h),
        )
        require(len(h) == v[k]["buffer"]["rows"] and not v[k]["buffer"]["overflow"], "frames")
        if k == "X2":
            v[k]["journal"] = lines(run / "startup.jsonl")
            require(val["startup"]["cycle"] == 622 and val["startup"]["active_cycle"] == 623, "X2")
            continue
        v[k]["trace"] = lines(run / "receiver.jsonl")
        v[k]["decision"] = lines(run / "caller.jsonl")
        v[k]["real_acks"] = int((h[:, 3] == 1).sum())
        require(v[k]["real_acks"] == (3 if k == "Q-A" else 0), "driver")
        if k == "Q-A":
            edges = [r["issued"] for t, key, r in ev if key == "hand_sent"]
            for i, e in enumerate(val["effects"]):
                with np.load(PREV / k / f"review/physical-{i + 1}/out.npz") as data:
                    s = data["sim"]
                    start = h[:, 0].searchsorted(edges[i]) - 1
                    require(
                        np.array_equal(s, h[start : start + len(s), 1])
                        and np.diff(s).max() <= 0.020000001,
                        "sampling",
                    )
                    if i < 2:
                        require(
                            h[start + len(s) - 1, 0] < edges[i + 1] <= h[start + len(s), 0]
                            and e["shadow200"] == "CENSORED_NEXT",
                            "cutoff",
                        )
                    e.update(
                        max_gap_ms=np.diff(s).max() * 1000,
                        first_row=int(start + 1),
                        last_row=int(start + len(s)),
                    )
    write(root / "prior.json", v)
    rows(root / "prefix.csv", [r for k in ("Q-D", "Q-A") for r in replay(PREV / k)])
    write(
        root / "identity.json",
        dict(base=BASE, plan=PLAN, seal=PIN, build=fix, prior=original, locks=ownership()),
    )
    write(
        OUT / "contract.json",
        dict(
            plan=PLAN,
            upper="handoff.check >0.100 / prepare STALE once",
            upper_max_s=0.1,
            deadline_s=0.5,
            permit_s=0.05,
            outer_s=210,
            feedback_s=0.1,
            policy_s=0.25,
            challenge_age_s=0.150,
            source="hand.map: committed row index, steady_clock, d.time",
            clock="monotonic",
            wait_s=0,
            order=list(SLOTS),
            assignments={k: condition(k) for k in SLOTS},
            seed=original["seed"],
            initial=card["limits"],
            inherited=sha(CONTRACT),
            provider=card["provider"],
            score=card["scoring_files"],
        ),
    )
    print(
        "S0 verified",
        v["Q-D"]["real_acks"],
        v["Q-A"]["real_acks"],
        v["X2"]["verdict"]["startup"]["cycle"],
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
